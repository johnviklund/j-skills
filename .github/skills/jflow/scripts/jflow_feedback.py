"""jflow.py recall --decide and --status: what each step did with a recalled lesson.

Records hold opaque IDs; the key and what each ID stands for stay in <git-common-dir>/jflow-recall/. Only the
newest check can verify a claim, judged from records and receipts, never from HEAD. Standard library, Python 3.9+.
"""
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import sys
import tempfile
from pathlib import Path

import jflow_safety as safety
from jflow_gh import Hub, git, text_sha

DECISIONS = ("used", "rejected_outdated", "superseded", "retrieved_only", "confirmed")
NOTE = "retrieved_only and unknown mean that no use was reported, never that a lesson went unused"
RULE = ("unverified: the newest check must look up this revision itself, then find its effect in the checked output and in"
        " the evidence. A matching ID, a maker's claim and a PROVED row are not enough, alone or together")
KEPT = {"ref": str, "kind": str, "layer": str, "cut": bool}  # what the local map holds for each revision
WORK = ("spec", "build", "fix")  # a check recorded before the newest of these judged older work


def map_path(repo, hub, slug):
    return Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir"), "jflow-recall",
                f"issue-{hub.issue}.json" if hub else f"slug-{slug}.json")


def load_map(path):
    """The run's key and revisions: None when the map is missing, unreadable or malformed."""
    try:
        m = json.loads(path.read_text("utf-8"))
        whole = all({k: type(x) for k, x in v.items()} == KEPT for v in m["revs"].values())
        return m if whole and len(bytes.fromhex(m["key"])) == 32 else None
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def mint(path, shown):
    """Give each shown entry its revision ID. Without a saved map the ID later reads as unknown."""
    kept = path and load_map(path)
    m = kept or {"key": os.urandom(32).hex(), "revs": {}}
    for e in shown:
        raw = json.dumps([e[k] for k in ("ref", "kind", "layer", "title", "text", "cut")]).encode()
        e["rev"] = "lrev-" + hmac.new(bytes.fromhex(m["key"]), raw, hashlib.sha256).hexdigest()[:16]
        m["revs"][e["rev"]] = {k: e[k] for k in KEPT}
    if path and shown:
        try:
            if not kept and path.exists():  # only a missing file starts a new map
                raise OSError(0, "the file is unreadable or malformed")
            path.parent.mkdir(mode=0o700, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as f:  # mode 0600
                json.dump(m, f)
            os.replace(f.name, path)
        except OSError as error:
            print(f"jflow: lesson map not saved ({error.strerror}): these lessons will read as unknown", file=sys.stderr)


def save(hub, run, record):  # on the pull request, or on the issue before one exists
    if hub:
        return hub.learn(record)
    run.mkdir(parents=True, exist_ok=True)
    with (run / "run.jsonl").open("a+", encoding="utf-8") as f:
        f.seek(0)
        f.write("\n" * (f.read()[-1:] not in ("", "\n")) + json.dumps(record) + "\n")  # keep the last record whole


def load(hub, run):
    """The run's records, spec, receipts by number and whether they are still in flux: a receipt
    without its check record yet, or a sync that has not finished."""
    if hub:
        events = hub.current_events()
        last = max((i for i, e in enumerate(events) if e[2] == "receipt"), default=0)
        return (Hub.records(events), ([e[4] for e in events if e[2] == "spec"] or [""])[-1],
                {e[3].get("n"): e[4] for e in events if e[2] == "receipt"},
                newest(Hub.records(events[last:]), "check") < 0 or hub.box.syncing.exists())
    log, spec = run / "run.jsonl", run / "spec.md"
    return ([json.loads(l) for l in log.read_text("utf-8").splitlines() if l.strip()] if log.is_file() else [],
            spec.read_text("utf-8") if spec.is_file() else "",
            {p.stem[6:]: p.read_text("utf-8") for p in run.glob("receipts/check-*.md")}, False)


def newest(records, *steps):
    """The place of the newest record of these steps, or -1."""
    return max((i for i, r in enumerate(records) if r.get("step") in steps), default=-1)


def lookups(records, *steps):
    """Each lesson that an ok lookup showed, in these steps or in any."""
    return [e for r in records if r.get("step") == "retrieval" and r.get("status") == "ok"
            and (not steps or r.get("for_step") in steps) for e in r.get("entries", ())]


def decisions(records):
    """{(attempt, rev): (place, record)}, latest per key, since the newest spec and, for check, the newest check."""
    spec, check = newest(records, "spec"), newest(records, "check")
    return {(r["attempt"], r["rev"]): (i, r) for i, r in enumerate(records)
            if r.get("step") == "retrieval" and r.get("status") == "feedback"
            and i > (max(spec, check) if r["for_step"] == "check" else spec)}


def claim(made, rev):
    """The place and record of the makers' latest decision on rev when it is used, else (-1, None)."""
    i, r = max((x for (_, v), x in made.items() if v == rev and x[1]["for_step"] != "check"), default=(-1, {}))
    return (i, r) if r.get("decision") == "used" else (-1, None)


def reread(records, rev, claimed):
    """True when this check's own lookup showed rev: after the claim, any earlier check and the work it judges."""
    start = max(claimed, newest(records[:newest(records, "check")], "check", *WORK))
    return any(e.get("rev") == rev for e in lookups(records[start + 1:], "check"))


def passed(evidence, n, receipt, spec):
    """True when the evidence passed in this receipt, check n's."""
    table = [[c.strip() for c in f"{l}||".split("|")[1:3]] for l in receipt.split("\n## ", 1)[0].splitlines() if l[:1] == "|"]
    rows = {n: v if [r[0] for r in table].count(n) == 1 else "repeated" for n, v in table if n.isdigit()}
    found = safety._section_bullets(receipt, "Defects")
    if evidence.startswith("row:"):
        return rows.get(evidence[4:]) == "PROVED"
    source = re.match(r"check-(\d+)#", evidence) or (0, 0)  # a commit counts as older than any check
    whole = set(rows) >= {str(r) for r in safety._spec_proof_rows(spec)} and set(rows.values()) == {"PROVED"}
    return whole and int(source[1]) < n and not found


def verified_at(records, spec, receipts, made, rev, at):
    """The checked commit when the newest check confirmed the makers' claim on rev, made at this place."""
    (claimed, used), check = claim(made, rev), newest(records, "check")
    if not used or at != claimed or check <= newest(records, *WORK):
        return None
    n = records[check]["n"]
    if str(n + 1) in receipts or text_sha(receipts.get(str(n), "")) != records[check].get("receipt_sha256"):
        return None  # changed since and not recorded again, or recorded without a fingerprint
    place, ok = made.get((f"check-{n}", rev), (-1, {}))
    head = re.match(rf"# check-{n} @ ([0-9a-f]{{7,40}})\b", receipt := receipts.get(str(n), ""))
    return ok["sha"] if (ok.get("decision") == "confirmed" and ok["evidence"] == used["evidence"]
                         and head and ok["sha"].startswith(head[1]) and ok["sha"].startswith(records[check].get("sha") or "-")
                         and reread(records[:place], rev, claimed) and passed(ok["evidence"], n, receipt, spec)) else None


def pointer(value, repo, spec, receipts):
    """The evidence as stored, or None when it names nothing in this run."""
    if m := re.fullmatch(r"row:([1-9][0-9]*)", value):
        return value if int(m[1]) in safety._spec_proof_rows(spec) else None
    if m := re.fullmatch(r"check-([1-9][0-9]*)#([1-9][0-9]*)", value):
        return value if any(d.startswith(f"- {m[2]}.") for d in safety._section_bullets(receipts.get(m[1]), "Defects")) else None
    found = re.fullmatch(r"commit:([0-9a-fA-F]{7,40})", value), re.search(r"^Base:\s*([0-9a-f]{7,40})\b", spec, re.M)
    sha, base = (m and safety.resolve_commit(Hub._git_raw, repo, m[1]) for m in found)
    return f"commit:{sha}" if sha and base and sha in git(repo, "rev-list", f"{base}..HEAD").split() else None


def decide(a, repo, hub, run):
    records, spec, receipts, _ = load(hub, run)
    made, check = decisions(records), newest(records, "check")
    if a.rev not in {e["rev"] for e in lookups(records) if "rev" in e}:  # never echo a refused value
        raise SystemExit("recall: --rev names no lesson that a lookup in this run showed")
    if a.step == "check" and check <= newest(records, *WORK):
        raise SystemExit("recall: a check decision needs a check record first: run record check")
    evidence = a.evidence and pointer(a.evidence, repo, spec, receipts)
    if not evidence and (a.evidence is not None or a.decide in ("used", "confirmed")):
        raise SystemExit("recall: --evidence must name this run's row:N, check-N#D or commit:SHA after Base")
    claimed, used = claim(made, a.rev)
    if a.decide == "confirmed" and not (a.step == "check" and used and reread(records, a.rev, claimed)):
        raise SystemExit("recall: confirmed needs --step check, a maker's used claim, then this check's lookup of --rev")
    specs = sum(r.get("step") == "spec" for r in records)  # a rerun of spec starts new attempts
    n = specs if a.step in ("spec", "build") else records[check]["n"] if check >= 0 else 0
    record = {"v": 1, "step": "retrieval", "status": "feedback", "for_step": a.step, "attempt": f"{a.step}-{n}",
              "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "sha": git(repo, "rev-parse", "HEAD"),
              "rev": a.rev, "decision": a.decide, "evidence": evidence, "entries": []}
    _, old = made.get((record["attempt"], a.rev), (-1, {}))
    if (old.get("decision"), old.get("evidence")) != (a.decide, evidence):  # else a retry: already on record
        save(hub, run, record)
    print(json.dumps(record))


def status(a, repo, hub, run):
    records, spec, receipts, pending = load(hub, run)
    made, known = decisions(records), (load_map(map_path(repo, hub, a.slug)) or {"revs": {}})["revs"]
    out = []
    for rev, ref in dict.fromkeys((e.get("rev"), e.get("ref")) for e in lookups(records)):
        for i, r in [x for (_, v), x in made.items() if v == rev] or [(-1, {})]:
            sha = verified_at(records, spec, receipts, made, rev, i) if rev in known and not pending else None
            out.append({"rev": rev, **known.get(rev, dict(dict.fromkeys(KEPT), ref=ref)), "attempt": r.get("attempt"),
                        "decision": r.get("decision"), "evidence": r.get("evidence"), "credit": int(bool(sha)),
                        "state": r.get("decision", "retrieved_only") if rev in known else "unknown", "verified_at": sha,
                        **({"rule": RULE} if r.get("decision") == "used" and not sha else {})})
    if a.json:
        return print(json.dumps({"slug": a.slug, "note": NOTE, "lessons": out}))
    print(f"Lesson feedback for {a.slug}: {NOTE}.")
    for x in out:
        end = f"verified at {x['verified_at']}" if x["credit"] else x.get("rule")
        print(" · ".join(filter(None, dict.fromkeys((x["rev"], x["ref"], x["attempt"], x["state"], x["evidence"], end)))))
