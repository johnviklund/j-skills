"""jflow.py recall --decide and --status: what each step did with a recalled lesson.

Records hold an opaque ID per shown revision. The key and what each ID stands for stay in
<git-common-dir>/jflow-recall/. Only the newest check can verify a maker's claim, judged from
records and receipts, never from today's HEAD. Standard library, Python 3.9+.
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
from jflow_gh import Hub, git

DECISIONS = ("used", "rejected_outdated", "superseded", "retrieved_only", "confirmed")
NOTE = "retrieved_only and unknown mean that no use was reported, never that a lesson went unused"
RULE = ("unverified: the newest check must look up this revision itself, then find its effect in the checked output and in"
        " the evidence. A matching ID, a maker's claim and a PROVED row are not enough, alone or together")


def map_path(repo, hub, slug):
    common = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    return common / "jflow-recall" / (f"issue-{hub.issue}.json" if hub else f"slug-{slug}.json")


def load_map(path):
    """The run's key and revisions; None when the map is missing, unreadable or malformed."""
    try:
        m = json.loads(path.read_text("utf-8"))
        return m if len(bytes.fromhex(m["key"])) == 32 and all(isinstance(v, dict) for v in m["revs"].values()) else None
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def mint(path, shown):
    """Give each shown entry its revision ID. Without a saved map the ID later reads as unknown."""
    m = path and load_map(path) or {"key": os.urandom(32).hex(), "revs": {}}
    for e in shown:
        raw = json.dumps([e[k] for k in ("ref", "kind", "layer", "title", "text", "cut")]).encode()
        e["rev"] = "lrev-" + hmac.new(bytes.fromhex(m["key"]), raw, hashlib.sha256).hexdigest()[:16]
        m["revs"][e["rev"]] = {k: e[k] for k in ("ref", "kind", "layer", "cut")}
    if not path or not shown:
        return
    try:
        path.parent.mkdir(mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent)  # mode 0600
        with open(fd, "w", encoding="utf-8") as f:
            json.dump(m, f)
        os.replace(tmp, path)
    except OSError as error:
        print(f"jflow: lesson map not saved ({error.strerror}): these lessons will read as unknown", file=sys.stderr)


def save(hub, run, record):  # on the pull request, or on the issue before one exists
    if hub:
        return hub.learn(record)
    run.mkdir(parents=True, exist_ok=True)
    log = run / "run.jsonl"
    cut = log.is_file() and log.read_bytes()[-1:] not in (b"", b"\n")  # keep the last record whole
    with log.open("a", encoding="utf-8") as f:
        f.write("\n" * cut + json.dumps(record) + "\n")


def load(hub, run):
    """The run's records, spec and receipts by number, from trusted comments or from .jflow/."""
    if hub:
        events = hub.current_events()
        return (Hub.records(events), ([e[4] for e in events if e[2] == "spec"] or [""])[-1],
                {e[3].get("n"): e[4] for e in events if e[2] == "receipt"})
    log, spec = run / "run.jsonl", run / "spec.md"
    return ([json.loads(l) for l in log.read_text("utf-8").splitlines() if l.strip()] if log.is_file() else [],
            spec.read_text("utf-8") if spec.is_file() else "",
            {p.stem[6:]: p.read_text("utf-8") for p in run.glob("receipts/check-*.md")})


def places(records, step):
    return [i for i, r in enumerate(records) if r.get("step") == step] or [-1]


def lookups(records, step=None):
    """(place, entry) for each lesson that an ok lookup showed."""
    return [(i, e) for i, r in enumerate(records) if r.get("step") == "retrieval" and r.get("status") == "ok"
            and step in (None, r.get("for_step")) for e in r.get("entries", ())]


def decisions(records):
    """{(attempt, rev): (place, record)}, latest per key, since the newest spec and, for check, the newest check."""
    spec, check = places(records, "spec")[-1], places(records, "check")[-1]
    return {(r["attempt"], r["rev"]): (i, r) for i, r in enumerate(records)
            if r.get("step") == "retrieval" and r.get("status") == "feedback"
            and i > (max(spec, check) if r["for_step"] == "check" else spec)}


def claim(made, rev):
    """The place and record of the makers' latest decision on rev when it is used, else (-1, None)."""
    i, r = max((x for (_, v), x in made.items() if v == rev and x[1]["for_step"] != "check"),
               key=lambda x: x[0], default=(-1, None))
    return (i, r) if r and r["decision"] == "used" else (-1, None)


def reread(records, rev, claimed):
    """True when this check's own lookup showed rev, after the claim and after any earlier check."""
    return any(i > max(claimed, *places(records, "check")[:-1], -1) and e.get("rev") == rev
               for i, e in lookups(records, "check"))


def defects(receipt):
    return re.findall(r"^- (\d+)\.", "\n".join(safety._section_bullets(receipt, "Defects")), re.M)


def passed(evidence, n, receipt):
    rows = dict(re.findall(r"^\|\s*(\d+)\s*\|\s*([A-Z]+)\s*\|", receipt, re.M))
    if evidence.startswith("row:"):
        return rows.get(evidence[4:]) == "PROVED"
    earlier = re.match(r"check-(\d+)#", evidence)
    return not (earlier and int(earlier[1]) >= n) and set(rows.values()) == {"PROVED"} and not defects(receipt)


def verified_at(records, receipts, made, rev):
    """The checked commit when the newest check confirmed the makers' claim on rev, from records alone."""
    (claimed, used), check = claim(made, rev), places(records, "check")[-1]
    if not used or check <= places(records, "spec")[-1]:  # a receipt for an older spec proves nothing now
        return None
    n = records[check]["n"]
    place, ok = made.get((f"check-{n}", rev), (-1, {}))
    receipt, sha = receipts.get(str(n), ""), ok.get("sha", "")
    head = re.match(r"# check-\d+ @ ([0-9a-f]{7,40})\b", receipt)
    return sha if (ok.get("decision") == "confirmed" and ok["evidence"] == used["evidence"] and claimed < place
                   and reread(records[:place], rev, claimed)
                   and head and sha.startswith(head[1]) and sha.startswith(records[check].get("sha") or "-")
                   and max(places(records, "build")[-1], places(records, "fix")[-1]) < check
                   and passed(used["evidence"], n, receipt)) else None


def pointer(value, repo, spec, receipts):
    """The evidence as stored, or None when it names nothing in this run."""
    if m := re.fullmatch(r"row:([1-9][0-9]*)", value):
        return value if int(m[1]) in safety._spec_proof_rows(spec) else None
    if m := re.fullmatch(r"check-([1-9][0-9]*)#([1-9][0-9]*)", value):
        return value if m[2] in defects(receipts.get(m[1], "")) else None
    found = re.fullmatch(r"commit:([0-9a-fA-F]{7,40})", value), re.search(r"^Base:\s*([0-9a-f]{7,40})\b", spec, re.M)
    sha, base = (m and safety.resolve_commit(Hub._git_raw, repo, m[1]) for m in found)
    return f"commit:{sha}" if sha and base and sha in git(repo, "rev-list", f"{base}..HEAD").split() else None


def decide(a, repo, hub, run):
    records, spec, receipts = load(hub, run)
    made, check = decisions(records), places(records, "check")[-1]
    if a.rev not in {e["rev"] for _, e in lookups(records) if "rev" in e}:  # never echo a refused value
        raise SystemExit("recall: --rev names no lesson that a lookup in this run showed")
    if a.step == "check" and check < 0:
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
    records, _, receipts = load(hub, run)
    made, known = decisions(records), (load_map(map_path(repo, hub, a.slug)) or {"revs": {}})["revs"]
    out = []
    for rev, ref in dict.fromkeys((e.get("rev"), e.get("ref")) for _, e in lookups(records)):
        about = dict({"ref": ref, "kind": None, "layer": None, "cut": None}, **known.get(rev, {}))
        for i, r in [x for (_, v), x in made.items() if v == rev] or [(-1, {})]:
            sha = verified_at(records, receipts, made, rev) if rev in known and i == claim(made, rev)[0] >= 0 else None
            out.append({"rev": rev, **about, "attempt": r.get("attempt"), "decision": r.get("decision"),
                        "state": r.get("decision", "retrieved_only") if rev in known else "unknown",
                        "evidence": r.get("evidence"), "credit": int(bool(sha)), "verified_at": sha,
                        **({"rule": RULE} if r.get("decision") == "used" and not sha else {})})
    if a.json:
        return print(json.dumps({"slug": a.slug, "note": NOTE, "lessons": out}))
    print(f"Lesson feedback for {a.slug}: {NOTE}.")
    for x in out:
        end = f"verified at {x['verified_at']}" if x["credit"] else x.get("rule")
        print(" · ".join(filter(None, dict.fromkeys((x["rev"], x["ref"], x["attempt"], x["state"], x["evidence"], end)))))
