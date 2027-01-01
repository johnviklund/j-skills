"""jflow.py recall --decide and --status: what each step did with each recalled lesson or memory page.

Records hold opaque IDs; the key and what each ID stands for stay in <git-common-dir>/jflow-recall/.
Decisions are recorded evidence for a later evaluation: nothing here evaluates or awards credit. Python 3.9+.
"""
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import shlex
import sys
import tempfile
from pathlib import Path

import jflow_safety as safety
from jflow_gh import Hub, git
from jflow_seats import STEPS, seats

DECISIONS = ("no_change", "used", "rejected_outdated", "superseded", "confirmed")  # no_change: considered, work unchanged
NOTE = "no_change is an answer, unknown a missing one: both mean that no use was reported, never that a lesson went unused"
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
        hub.learn(record)
        return hub.box.local and local_events(hub, save=True)
    run.mkdir(parents=True, exist_ok=True)
    with (run / "run.jsonl").open("a+", encoding="utf-8") as f:
        f.seek(0)
        f.write("\n" * (f.read()[-1:] not in ("", "\n")) + json.dumps(record) + "\n")  # keep the last record whole


def local_events(hub, save=False):
    """The staged and queued events. A sync that stops part way has dropped what it sent from the outbox, and the
    snapshot does not show it yet: this stage's queued file keeps those bodies, so a retry sees them."""
    path = hub.box.dir / f"queued-{(hub.box.dir / 'snapshot.json').stat().st_mtime_ns}.json"
    now = [c["body"] for c in hub.box.comments([])]
    old = json.loads(path.read_text("utf-8")) if path.is_file() and hub.box.items() else []  # an empty outbox was discarded
    sent = next(k for k in range(len(old) + 1) if old[k:] == now[:len(old) - k])  # sync drops from the front
    bodies = old[:sent] + now
    if save:
        path.write_text(json.dumps(bodies), "utf-8")
    return hub.parse_raw_events(hub.snap["comments"] + [{"created_at": "9", "id": i, "body": b} for i, b in enumerate(bodies)])


def load(hub, run):
    """The run's records, spec and receipts by number."""
    if hub:
        events = local_events(hub) if hub.box.local else hub.current_events(hub.box.items())
        return (Hub.records(events), ([e[4] for e in events if e[2] == "spec"] or [""])[-1],
                {e[3].get("n"): e[4] for e in events if e[2] == "receipt"})
    log, spec = run / "run.jsonl", run / "spec.md"
    return ([json.loads(l) for l in log.read_text("utf-8").splitlines() if l.strip()] if log.is_file() else [],
            spec.read_text("utf-8") if spec.is_file() else "",
            {p.stem[6:]: p.read_text("utf-8") for p in run.glob("receipts/check-*.md")})


def newest(records, *steps):
    """The place of the newest record of these steps, or -1."""
    return max((i for i, r in enumerate(records) if r.get("step") in steps), default=-1)


def lookups(records, *steps):
    """Each lesson that an ok lookup showed, in these steps or in any."""
    return [e for r in records if r.get("step") == "retrieval" and r.get("status") == "ok"
            and (not steps or r.get("for_step") in steps) for e in r.get("entries", ())]


def attempt(records, step):
    """The attempt that a decision for step belongs to now, and the place it follows: a new spec or check starts afresh."""
    spec, check = newest(records, "spec"), newest(records, "check")
    n = sum(r.get("step") == "spec" for r in records) if step in ("spec", "build") else records[check]["n"] if check >= 0 else 0
    return f"{step}-{n}", max(spec, check) if step == "check" else spec


def decisions(records):
    """{(attempt, rev): (place, record)}, latest per key, since the newest spec and, for check, the newest check."""
    return {(r["attempt"], r["rev"]): (i, r) for i, r in enumerate(records) if r.get("step") == "retrieval"
            and r.get("status") == "feedback" and i > attempt(records, r["for_step"])[1]}


def claim(made, rev):
    """The place of the makers' latest decision on rev when it is used, else -1. no_change leaves an earlier claim."""
    i, r = max((x for (_, v), x in made.items() if v == rev and x[1]["for_step"] != "check"
                and x[1]["decision"] != "no_change"), default=(-1, {}))
    return i if r.get("decision") == "used" else -1


def unanswered(records):
    """Each (attempt, rev) that an ok lookup showed since the newest spec and that its own attempt has not decided on."""
    told, out = {(r["attempt"], r["rev"]): i for i, r in enumerate(records) if r.get("status") == "feedback"}, []
    for i, r in enumerate(records):
        step, end = r.get("for_step"), next((j for j in range(i, len(records)) if records[j].get("step") in ("check", *WORK)), i)
        past = records[:end + 1 if records[end].get("step") == step else i]  # spec and check look up before their record
        name, since = attempt(past, step)
        if newest(records, "spec") < len(past) and (step != "check" or newest(past, "check") > newest(past, *WORK)):
            out += [(name, e["rev"]) for e in lookups([r]) if "rev" in e and told.get((name, e["rev"]), -1) <= since]
    return list(dict.fromkeys(out))


def reread(records, rev, claimed):
    """True when this check's own lookup showed rev: after the claim, any earlier check and the work it judges."""
    start = max(claimed, newest(records[:newest(records, "check")], "check", *WORK))
    return any(e.get("rev") == rev for e in lookups(records[start + 1:], "check"))


def pointer(value, repo, spec, receipts):
    """The evidence as stored, or None when it names nothing in this run."""
    if m := re.fullmatch(r"row:([1-9][0-9]*)", value):
        return value if int(m[1]) in safety._spec_proof_rows(spec) else None
    if m := re.fullmatch(r"check-([1-9][0-9]*)#([1-9][0-9]*)", value):
        return value if any(d.startswith(f"- {m[2]}.") for d in safety._section_bullets(receipts.get(m[1]), "Defects")) else None
    found = re.fullmatch(r"commit:([0-9a-fA-F]{7,40})", value), re.search(r"^Base:\s*([0-9a-f]{7,40})\b", spec, re.M)
    sha, base = (m and safety.resolve_commit(Hub._git_raw, repo, m[1]) for m in found)
    return f"commit:{sha}" if sha and base and sha in git(repo, "rev-list", f"{base}..HEAD").split() else None


def parse(a):
    """[(rev, decision, evidence)] from --decide in either form. A refusal never echoes a value."""
    one = (a.rev, a.evidence) != (None, None)  # with --rev a second --decide names the same revision: refused below
    items = [(a.rev, d, a.evidence) if one else (*d.split(":", 2), None)[:3] for d in a.decide]
    if any(len(x) != 3 or not x[0] or x[1] not in DECISIONS for x in items) or len({x[0] for x in items}) < len(items):
        raise SystemExit("recall: give --decide REV:DECISION[:EVIDENCE] once per revision, or one --decide DECISION with"
                         f" --rev and --evidence. DECISION is {', '.join(DECISIONS)}")
    return items


def decide(a, repo, hub, run):
    items, (records, spec, receipts) = parse(a), load(hub, run)
    made, shown = decisions(records), {e["rev"] for e in lookups(records) if "rev" in e}
    if a.step == "check" and newest(records, "check") <= newest(records, *WORK):
        raise SystemExit("recall: a check decision needs a check record first: run record check")
    out = []
    for i, (rev, decision, evidence) in enumerate(items, 1):  # every item passes before any is saved
        if rev not in shown:
            raise SystemExit(f"recall: item {i}: --rev names no entry that a lookup in this run showed")
        pointed = evidence and pointer(evidence, repo, spec, receipts)
        if not pointed and (evidence is not None or decision in ("used", "confirmed")):
            raise SystemExit(f"recall: item {i}: --evidence must name this run's row:N, check-N#D or commit:SHA after Base")
        claimed = claim(made, rev)
        if decision == "confirmed" and not (a.step == "check" and claimed >= 0 and reread(records, rev, claimed)):
            raise SystemExit(f"recall: item {i}: confirmed needs --step check, a maker's used claim, then this check's lookup")
        record = {"v": 1, "step": "retrieval", "status": "feedback", "for_step": a.step, "attempt": attempt(records, a.step)[0],
                  "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "sha": git(repo, "rev-parse", "HEAD"),
                  "rev": rev, "decision": decision, "evidence": pointed, "entries": []}
        _, old = made.get((record["attempt"], rev), (-1, {}))
        out.append((record, (old.get("decision"), old.get("evidence")) != (decision, pointed)))  # else a retry: on record
    if hub and not hub.box.local and hub.box.items() and any(new for _, new in out):  # sync would post the older ones later
        raise SystemExit("recall: unsynced jflow writes: run jflow.py sync first")
    for record, new in out:
        new and save(hub, run, record)
        print(json.dumps(record))


def remind(a, repo, hub, run):
    """One stderr line at record build or fix, and at a plain next after a check, while an entry that the step's lookups
    showed has no decision. It never fails the command."""
    try:
        records = Hub.records(local_events(hub) if hub.box.local else hub.events) if hub else load(None, run)[0]
        step, check = a.step if a.cmd == "record" else "check", newest(records, "check")
        due = step in ("build", "fix") if a.cmd == "record" else not (a.json or a.ask) and newest(records, *STEPS) == check >= 0
        n = [name for name, _ in unanswered(records)].count(attempt(records, step)[0])
        if due and n and seats(hub.real if hub else repo, a.config).get("knowledge"):
            print(f"jflow: {n} recalled entr{'y has' if n == 1 else 'ies have'} no decision for {step}. Answer in one call, with"
                  f" --decide once per entry: jflow.py recall {shlex.quote(hub.slug if hub else a.slug)} --step {step} --decide"
                  f" 'REV:no_change|rejected_outdated|superseded|{'confirmed' if step == 'check' else 'used'}:E'", file=sys.stderr)
    except (Exception, SystemExit):
        pass


def status(a, repo, hub, run):
    records = load(hub, run)[0]
    made, known = decisions(records), (load_map(map_path(repo, hub, a.slug)) or {"revs": {}})["revs"]
    out = []
    for rev, ref in dict.fromkeys((e.get("rev"), e.get("ref")) for e in lookups(records)):
        silent = [{"attempt": name} for name, v in unanswered(records) if v == rev]  # one row per missing answer
        for r in [r for (_, v), (_, r) in made.items() if v == rev] + silent or [{}]:
            out.append({"rev": rev, **known.get(rev, dict(dict.fromkeys(KEPT), ref=ref)), "attempt": r.get("attempt"),
                        "decision": r.get("decision"), "evidence": r.get("evidence"), "credit": 0,
                        "state": r.get("decision", "unknown") if rev in known else "unknown"})
    if a.json:
        return print(json.dumps({"slug": a.slug, "credit": 0, "credit_status": "not_evaluated", "note": NOTE, "lessons": out}))
    print(f"Lesson feedback for {a.slug}: no credit is evaluated or awarded. {NOTE}.")
    for x in out:
        end = "recorded evidence, no credit awarded" if x["decision"] == "confirmed" else None
        print(" · ".join(filter(None, dict.fromkeys((x["rev"], x["layer"], x["ref"], x["attempt"], x["state"], x["evidence"], end)))))
