#!/usr/bin/env python3
"""Record, validate and summarize jflow runs. Usage: jflow.py COMMAND -h.

Standard library, Python 3.9+. Readers ignore unknown keys and steps.
"""
import argparse
import datetime as dt
import difflib
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SKILL / "scripts")]
from jflow_views import question
from jflow_seats import FLOW, RULES, STEPS, done_policy, record_value, seat_for, secret
import jflow_safety as safety
BUILDER_STEPS = ("fix", "live", "accept", "done")
SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
DOC_EXT = re.compile(r"\.(md|mdx|txt|rst|adoc)$", re.I)
CODE_EXT = re.compile(r"\.(py|js|mjs|cjs|ts|tsx|jsx|go|rs|java|kt|swift|rb|php|cs|c|h|cc|cpp|hpp|sh|bash|zsh|sql|"
                      r"css|scss|html|vue|svelte|lua|dart|scala|ex|exs|clj|pl|r|m)$", re.I)
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*$|_test\.[^/]+$|\.(test|spec)\.[^/]+$")


def git(repo, *args, check=True):
    p = subprocess.run(["git", "-C", str(repo), *args], check=check, capture_output=True, text=True)
    return p.stdout.strip() if check else p


def born(repo, path):
    return git(repo, "log", "-1", "--diff-filter=A", "--format=%H", "--", str(path))


def section(text, heading):
    m = re.search(rf"^## {heading}\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    return [l for l in (m[1].splitlines() if m else [])
            if l.startswith("- ") and not re.match(r"- (none\.?|<none\b[^>]*>)\s*$", l, re.I)]


def diff_files(repo, a, b):
    try:
        return [f for f in git(repo, "diff", "--name-only", "--no-renames", f"{a}..{b}").splitlines()
                if f and (not f.startswith(".jflow/") or f == ".jflow/config.json")]
    except subprocess.CalledProcessError:
        return None


def changed(repo, a, b):
    fs = diff_files(repo, a, b)
    return None if fs is None else bool(fs)


def receipts_of(run):
    return sorted(run.glob("receipts/check-*.md"), key=lambda p: int(re.sub(r"\D", "", p.stem) or 0))


def receipt_fields(path):
    text, rows = path.read_text("utf-8"), {}
    for v in re.findall(r"^\|\s*\d+\s*\|\s*([A-Z]+)\s*\|", text, re.M):
        rows[v] = rows.get(v, 0) + 1
    sha = re.search(r"^# check-\d+ @ ([0-9a-f]{7,40})\b", text, re.M)
    return {"n": int(re.sub(r"\D", "", path.stem)), "sha": sha and sha[1], "rows": rows,
            "defects": len([d for d in section(text, "Defects") if "carried from" not in d.lower()]),
            "maybes": len(section(text, "Maybes"))}


def read_records(run):
    p = run / "run.jsonl"
    return [json.loads(l) for l in p.read_text("utf-8").splitlines() if l.strip()] if p.exists() else []


def validate(repo, run, step, exact_head=False, real_head=None):
    return safety.validate_run(repo, run, step, git_fn=git, born_fn=born,
                               receipts_of_fn=receipts_of, receipt_fields_fn=receipt_fields,
                               exact_head=exact_head, real_head=real_head)


def parse_iso(value):
    if value.endswith("Z") and len(value) > 11:
        try:
            parsed = dt.datetime.fromisoformat(value[:-1])
            if parsed.tzinfo is None:
                return parsed.replace(tzinfo=dt.timezone.utc)
        except ValueError:
            pass
        raise ValueError(f"Invalid isoformat string: {value!r}")
    return dt.datetime.fromisoformat(value)


def summary(repo, run):
    recs, spec = read_records(run), (run / "spec.md").read_text("utf-8")
    base = re.search(r"^Base:\s*(\S+)", spec, re.M)
    if not base:
        raise SystemExit("summary: spec.md has no Base line")
    sp = str(run / "spec.md")
    dones = git(repo, "log", "--format=%H", "-G", "^Status: done", "--", sp).splitlines()
    end = dones[-1] + "^" if dones else "HEAD"
    ls = dict.fromkeys(("net_code", "tests", "docs", "other"), 0)
    for l in git(repo, "diff", "--numstat", f"{base[1]}..{end}", "--", ".", ":(exclude).jflow").splitlines():
        add, dele, p = l.split("\t", 2)
        if add != "-":
            ls["tests" if TEST_PATH.search(p) else "net_code" if CODE_EXT.search(p) else "docs" if DOC_EXT.search(p) else "other"] += int(add) - int(dele)
    proof = re.search(r"^## Proof\s*$(.*?)(?=^## |\Z)", spec, re.M | re.S)
    started = git(repo, "log", "--reverse", "--format=%cI", "--", sp).splitlines()
    ended = parse_iso(git(repo, "log", "-1", "--format=%cI", dones[-1])) if dones else dt.datetime.now(dt.timezone.utc)
    hours = round((ended - parse_iso(started[0])).total_seconds() / 3600, 1) if started else None
    rpaths = receipts_of(run)
    checks = [receipt_fields(p) for p in rpaths]
    c_shas = [c["sha"] for c in checks]
    fixes = sum(1 for a, b in zip(c_shas, c_shas[1:]) if a and b and changed(repo, a, b))
    if checks and c_shas[-1] and (tail := diff_files(repo, c_shas[-1], end)):
        clean = (checks[-1]["rows"] and set(checks[-1]["rows"]) <= {"PROVED", "ACCEPTED"}
                 and not section(rpaths[-1].read_text("utf-8"), "Defects"))
        fixes += not (clean and all(DOC_EXT.search(f) and not TEST_PATH.search(f) for f in tail))
    steps = [r for r in recs if r.get("step") in STEPS]
    sess = (max(1, sum(r["step"] == "spec" for r in steps)) + bool(checks or any(ls.values()))
            + len(checks) + sum(r["step"] in BUILDER_STEPS and r.get("session") == "fresh" for r in steps))
    return {"sessions": sess if steps else None, "checks": len(checks),
            "fix_rounds": max(fixes, sum(r["step"] == "fix" for r in steps)),
            "rows": len(re.findall(r"^\|\s*\d+\s*\|", proof[1], re.M)) if proof else 0,
            "accepted": len(section(spec, "Accepted")), "defects": sum(c["defects"] for c in checks),
            "first_check_clean": (checks[0]["defects"] == 0 and set(checks[0]["rows"]) <= {"PROVED", "WAITING", "ACCEPTED"}) if checks else None,
            **ls, "hours_spec_to_end": hours, **({"escaped": e} if (e := sum(r.get("step") == "escaped" for r in recs)) else {})}


def line(s):
    sess = s["sessions"] if s["sessions"] is not None else "?"
    chk = "check clean" if s["defects"] == 0 else f"check {s['defects']} defects"
    return (f"jflow: {sess} sessions · {s['fix_rounds']} fix rounds · {s['rows']} rows · {s['accepted']} accepted"
            f" · {chk} · net code {s['net_code']:+d} · tests {s['tests']:+d} · docs {s['docs']:+d}")


def next_step(repo, run, a, pr=0):
    slug = run.name
    spec = (run / "spec.md").read_text("utf-8") if (run / "spec.md").exists() else ""
    st = re.search(r"^Status:\s*(\w+)", spec, re.M)
    status = st and st[1]
    base = re.search(r"^Base:\s*(\S+)", spec, re.M)
    base_sha = base and base[1]
    rel = run.relative_to(repo).as_posix()
    spec_rel, notes_rel = f"{rel}/spec.md", f"{rel}/notes.md"
    notes = git(repo, "show", f"HEAD:{notes_rel}", check=False).stdout

    def after(x, y):
        return bool(x and y) and not git(repo, "merge-base", "--is-ancestor", x, y, check=False).returncode

    def spec_body(rev):
        p = git(repo, "show", f"{rev}:{spec_rel}", check=False)
        return re.split(r"^## Accepted[ \t]*$", p.stdout, maxsplit=1, flags=re.M)[0].rstrip() if not p.returncode else None

    spec_c = next((c for c in git(repo, "log", "--format=%H", "--", spec_rel, check=False).stdout.splitlines()
                   if spec_body(c) != spec_body(c + "^")), None)
    all_paths = receipts_of(run)

    def in_scope(p, f):
        made = born(repo, p)
        if spec_c and made and (made == spec_c or not after(spec_c, made)):
            return False
        return not (base_sha and f["sha"] and not after(base_sha, f["sha"]))

    scoped = [(p, f) for p in all_paths for f in (receipt_fields(p),) if in_scope(p, f)]
    rpaths, receipts = [p for p, _ in scoped], [f for _, f in scoped]
    newest, next_n = (receipts[-1] if receipts else None), len(all_paths) + 1
    step, blocker, n, session, options, details, late, wp = None, None, None, None, [], [], False, None
    bkind, qhash, clean_checked = None, None, False
    fix = f"Fix .jflow/{slug}/receipts/check-%s.md, then print the card."
    real_repo = pr.real if pr else repo
    policy = pr.done_policy if pr else done_policy(repo, getattr(a, "config", None))
    real_head = pr.head if pr else git(repo, "rev-parse", "HEAD")
    repo_id = safety.repo_common_id(git, real_repo)
    target_id = str(pr.issue) if (pr and pr.issue is not None) else slug
    spec_sha = safety.spec_body_digest(spec)
    store = safety.trusted_store_from_env(repo_id, pr.nwo if pr else "", target_id, spec_sha)

    def constraint(name):
        return safety.constraint_value(spec, name)

    pn, nl = git(repo, "show", f"{spec_c}^:{notes_rel}", check=False) if spec_c else None, notes.splitlines()
    new = [j for tag, _, _, j1, j2 in difflib.SequenceMatcher(None, pn.stdout.splitlines(), nl).get_opcodes()
           if tag[0] in "ir" for j in range(j1, j2)] if pn and not pn.returncode else range(len(nl))
    rnotes = "\n".join(nl[j] for j in new)

    def yes(pt, q=None, human=False):
        if store is not None:
            return store.approved(pt, question_sha256=q, require_human=human)
        return bool(re.search(rf"^Yes: {re.escape(pt)}\b", rnotes, re.M))

    shas = [base_sha] + [r["sha"] for r in receipts]
    counted = sum(changed(repo, x, y) is not False or bool(
        i and safety.head_changed_since_receipt(git, real_repo, x, y, policy, pr_mode=bool(pr)))
        for i, (x, y) in enumerate(zip(shas, shas[1:])))
    if store is not None:
        al_t = store.allowed_checks()
        allowed = al_t if al_t is not None else 3
    else:
        al = re.findall(r"^Checks allowed:\s*(\d+)", rnotes, re.M)
        allowed = int(al[-1]) if al else 3

    acceptances = [(m.group(1, 2), m.group(3), git(repo, "log", "-1", "--format=%H", "-S", l, "--", spec_rel))
                   for l in section(spec, "Accepted")
                   if (m := re.match(r"- (Row|Defect) (\d+) ·.*· ([0-9a-f]{7,40})\s*$", l))]
    if store is not None:
        acceptances = [x for x in acceptances if store.accept_authorized(x[0], x[1])]

    def accepted_late():
        made = born(repo, rpaths[-1])
        return counted >= allowed and any(c and c != made and after(made, c) for *_, c in acceptances)

    ask, gate = constraint("Ask first"), constraint("Gate")
    ap_q = safety.question_digest({"action": "approach", "ask": ask, "approach": safety.newest_section(notes, "Approach")}) if ask else None
    ap_ok = bool(ask and yes("approach", ap_q))
    if status == "done":
        why = "spec.md says Status: done"
    elif status != "ready" or not base:
        step, why = "spec", "no spec.md, or it is not ready"
    elif ask and not ap_ok:
        coded = changed(repo, spec_c or base_sha, "HEAD") is not False
        if not receipts and not coded:
            if re.search(r"^## Approach", notes, re.M):
                blocker = f"approve the approach in notes.md for Ask first: {ask}"
                options = [("It fits", "read ## Approach in notes.md first; I record your yes and build."),
                           ("Change it", "say what to change; I post a new approach.")]
                why, wp, bkind, qhash = "build posted its approach", "approach", "approach", ap_q
            else:
                step, why = "build", "no code commit since Base"
        else:
            blocker = f"Ask first ({ask}) requires an approved approach before implementation"
            options = [("Review commits", "inspect the premature commits before continuing."),
                       ("Reset to Base", "revert unapproved code and submit ## Approach first.")]
            why, bkind = "code changed before Ask first approach was approved", "ask_first_code"
            qhash = safety.question_digest({"action": bkind, "ask": ask, "head": git(repo, "rev-parse", "HEAD")})
    elif not receipts and changed(repo, spec_c or base_sha, "HEAD") is False:
        step, why = "build", "no code commit since Base"
        session = "builder" if ask and ap_ok else None
    elif not newest or (late := (changed(repo, newest["sha"], "HEAD") is not False or bool(
            safety.head_changed_since_receipt(git, real_repo, newest["sha"], real_head, policy, pr_mode=bool(pr),
                                              published_sha=pr.effective_published_head()[0] if pr else None)))) and counted < allowed:
        step, n = "check", next_n
        why = "code changed since the newest receipt" if newest else "no check receipt yet"
    else:
        paths, shas_n, cache = {f["n"]: p for f, p in zip(receipts, rpaths)}, {f["n"]: f["sha"] or "-" for f in receipts}, {}

        def items(k):
            if k not in cache:
                t = paths[k].read_text("utf-8") if k in paths else ""
                d = {("Row", m[1]): m[0] for m in re.finditer(r"^\|\s*(\d+)\s*\|.*$", t, re.M)}
                d.update({("Defect", (re.findall(r"\d+", x) or ["?"])[0]): x for x in section(t, "Defects")})
                cache[k] = d
            return cache[k]

        def csrc(k, key):
            m = re.search(r"carried from check-(\d+)", items(k).get(key, ""), re.I)
            j = int(m[1]) if m else 0
            return j if 0 < j < k and key in items(j) else None

        def origin(k, key):
            j = csrc(k, key)
            return origin(j, key) if j else k

        def closed(k, key):
            sha, made = shas_n[k], born(repo, paths[k])
            if made and any(it == key and (nm.startswith(sha) or sha.startswith(nm)) and (
                not ad or after(made, ad)) for it, nm, ad in acceptances):
                return True
            j = csrc(k, key)
            return bool(j and closed(j, key))

        last = newest["n"]
        text, li = paths[last].read_text("utf-8"), items(last)
        rows = [(int(r), v) for r, v in re.findall(r"^\|\s*(\d+)\s*\|\s*([A-Z]+)\s*\|", text, re.M)
                if v != "ACCEPTED" and not closed(last, ("Row", r))]
        defs = [k for k in li if k[0] == "Defect" and not closed(last, k)]
        stuck = [f"Row {r}, {v}: {li[('Row', str(r))].split('|')[3].strip()}" for r, v in rows if v in ("BLOCKED", "UNREACHABLE")]
        name = f"check-{last}"
        en = {k[1] for k in li if re.match(r"- \d+\. \[edge\]\s", li[k])}
        edge = [k for k in defs if k[1] in en]
        add = "I add them" + " and the [edge] defects" * bool(edge) + " under ## Accepted."
        prev = receipts[-2]["n"] if len(receipts) >= 2 else None
        carried2 = [k for k in defs if k not in edge and prev and csrc(last, k) and csrc(prev, k) and origin(last, k) == origin(prev, k)]
        waiting_rows = [r for r, v in rows if v == "WAITING"]
        gate_q = safety.question_digest({"action": "gate", "gate": gate, "check": name,
                                         "check_sha": newest["sha"], "waiting_rows": waiting_rows})
        gate_ok = bool(gate and (yes("gate", gate_q, human=True) or safety.prior_gate_approved(
            store, gate, rnotes, receipts, paths, yes)))
        live_done = bool(re.search(r"^Live done:", rnotes, re.M)) and gate_ok
        if late and not accepted_late():
            step, n, why = "check", next_n, "code changed since the newest receipt"
        elif late and (defs or {v for _, v in rows} - {"PROVED"}):
            step, n, why = "check", next_n, "code changed after an open receipt"
        elif any(v == "BROKEN" and not ({*re.findall(r"defect (\d+)", li["Row", str(r)])} or {0}) <= en for r, v in rows) or [k for k in defs if k not in edge and k not in carried2]:
            step, n, why = "fix", last, f"{name} has BROKEN rows or open defects"
        elif carried2:
            blocker = f"{name}: defect {', '.join(k[1] for k in carried2)} carried unchanged across two checks"
            options = [("Accept", add),
                       ("Override and fix", "I fix them" + " and raise the check limit" * (counted >= allowed) + ".")]
            why, bkind = f"{name} has defects carried unchanged across two checks", "carried"
        elif stuck and yes(f"supply:{name}" if store is not None else f"supply {name}", human=True):
            step, n, why = "check", next_n, f"{name} missing input supplied; rerun BLOCKED rows"
        elif stuck:
            blocker, details = f"{name} could not prove {len(stuck)} row{'s' * (len(stuck) > 1)}, and no fix can", stuck
            options = [("Supply what is missing", "give me what the rows above lack" + (
                "; for UNREACHABLE, delete the code or say what reaches it" * ("UNREACHABLE" in str(stuck)))
                + "; I hand you a fresh check."),
                ("Accept them unproved", add)]
            why, bkind = f"{name} has rows no fix can reach", "stuck"
        elif edge and not pr:
            blocker = f"{name}: every open defect is [edge]: defect " + ", ".join(k[1] for k in edge)
            options = [("Accept them", "I add them under ## Accepted."),
                       ("Fix them", "I fix them" + " and raise the check limit" * (counted >= allowed) + ".")]
            why, bkind = f"{name} has only [edge] defects", "edge"
        elif waiting_rows and not live_done:
            if not gate:
                blocker = f"{name} has WAITING live proof rows, but the spec has no valid Gate"
                options = [("Update the spec", "run jflow spec to add a non-none Gate: constraint before live work."),
                           ("Stop here", "leave WAITING rows unproved.")]
                why, bkind = f"{name} has WAITING rows with no valid Gate", "missing_gate"
            elif not gate_ok:
                blocker = f"run the live gate, {gate}, or not"
                options = [("Run it", "I record your yes and run the live steps."),
                           ("Not yet", "nothing changes; the WAITING rows stay unproved.")]
                why, wp, bkind, qhash = f"{name} leaves only WAITING rows before the gate", "gate", "gate", gate_q
            else:
                step, why = "live", f"{name} has WAITING rows and notes.md has no Live done: line"
        elif waiting_rows:
            step, n, why = "check", next_n, "live steps done; WAITING rows need a check"
        else:
            clean_checked = True
            waits = [f"{h[:-1]}: {l[2:]}" for h, ls in (
                ("Human checks", section(spec, "Human checks")), ("Maybes", section(text, "Maybes"))) for l in ls]
            done_q = safety.question_digest({"action": "done", "check": name, "check_sha": newest["sha"], "waits": waits})
            k = max([j for j, l in enumerate(nl) if l == "## Proposed edits"] or [len(nl)])
            bs = [j for j in range(k + 1, len(nl)) if nl[j][:2] == "- " and not any(l[:3] == "## " for l in nl[k + 1:j])]
            edits_q = safety.question_digest({"action": "edits", "check": name, "check_sha": newest["sha"],
                                              "proposed_edits": [nl[j][2:] for j in bs]})
            edits_ok = yes("edits", edits_q) if store is not None else any(nl[j][:10] == "Yes: edits" for j in new if j > k)
            if waits and not (pr or yes("done", done_q)):
                blocker, details = "answer these before done", waits
                options = [("They hold", "do each one first; I record your yes and run done."),
                           ("One fails", "say what failed; I fix it.")]
                why, wp, bkind, qhash = f"{name} has every row proved and waits on the human", "done", "done", done_q
            elif not pr and bs and {k, *bs} & {*new} and not edits_ok:
                blocker, details = "approve the proposed edits", [nl[j][2:] for j in bs]
                options = [("Make them", "I record your yes; done makes them."),
                           ("Change them", "say what to change; I rewrite them.")]
                why, wp, bkind, qhash = f"{name}: done proposed edits", "edits", "edits", edits_q
            else:
                step, why = "done", f"{name} has every row proved"
    if counted >= allowed and (step == "fix" or step == "check" and late):
        open_ = [len(re.findall(r"^\|\s*\d+\s*\|\s*BROKEN\s*\|", t, re.M)) + len(section(t, "Defects"))
                 for t in (p.read_text("utf-8") for p in rpaths[-2:])]
        blocker = f"{counted} checks used of {allowed} and {step} is next" + (
            f"; BROKEN rows and defects went from {open_[0]} to {open_[1]}" if len(open_) == 2 else "")
        details = [li["Row", str(r)] for r, v in rows if v != "PROVED"] + [li[k][2:] for k in defs]
        if late:
            details.append(f"Changes since {name} remain unchecked.")
        options = [("Accept", "I record what you accept under ## Accepted. It stays unfixed or unproved."
                    + " This also accepts the unchecked changes." * late),
                   ("One more check", "I raise the limit" + " and fix" * (step == "fix") + " for one more check."),
                   ("Step back", "We pause to reconsider the approach or revise the spec.")]
        why, step, n, bkind, qhash = f"check cap reached before {step}", None, None, "cap", None
    recommendation = getattr(a, "recommend", None)
    if recommendation and bkind != "cap":
        raise SystemExit("--recommend applies only at the check cap")
    if blocker:
        if qhash is None:
            qhash = safety.question_digest({"action": bkind, "blocker": blocker, "details": details,
                                            "check": newest["n"] if newest else None,
                                            "check_sha": newest["sha"] if newest else None})
        blocker = question(blocker, details, rpaths, nl, rel, options, bkind == "cap", recommendation)
        step = "human"
    meta = FLOW["steps"].get(step, {})
    seat = seat_for(repo, step, a) if meta else None
    cmd = {"fix": fix % n, "live": f"Run the live steps of jflow build {slug}, then print the card."}.get(step, seat and f"jflow {step} {slug}")
    out = {"schema_version": 1, "slug": slug, "step": step, "n": n, "role": "human" if blocker else meta.get("role"),
           "model": {k: seat[k] for k in ("model", "vendor", "effort")} if seat else None,
           "command": cmd, "session": session or meta.get("session"), "blocker": blocker, "why": why, **({"wait_point": wp} if wp else {})}
    if getattr(a, "meta", False):
        out["meta"] = safety.next_meta(spec_sha, qhash, bkind, ask, gate, base_sha, newest, clean_checked, pr, repo_id, target_id)
    return out


def card(n):
    if n["blocker"]:
        return (f"Next: you decide. {n['blocker'].splitlines()[0][3:]} Send this in the builder session; it asks you"
                f" there:\n\n```text\njflow {n['slug']}\n```")
    if not n["step"]:
        return f"Nothing next: {n['why']}."
    m = f"{n['model']['model']} · {n['model']['effort']}"
    where = f"send this in the builder session ({m})" if n["session"] == "builder" else f"open a fresh session on {m} and send"
    return f"Next: {where}:\n\n```text\n{n['command']}\n```"


class Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse echoes the bad value: never a secret-like one
        if secret(message):
            raise SystemExit("secret-like argument refused")
        super().error(message)


def main(argv=None):
    ap = Parser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    rec, summ, val, seat, nxt = map(sub.add_parser, ("record", "summary", "validate", "seat", "next"))
    for p in (rec, summ, val, nxt):
        p.add_argument("slug")
    import jflow_gh, jflow_escaped, jflow_checklist, jflow_learn, jflow_recall, jflow_usage, jflow_suites
    jflow_usage.add_args(sub, rec)
    jflow_gh.add_args(sub, rec, summ, val)
    jflow_learn.add_args(sub)
    jflow_recall.add_args(sub)
    jflow_escaped.add_args(sub)
    jflow_checklist.add_args(sub)
    jflow_suites.add_args(sub)
    for p in (summ, nxt):
        p.add_argument("--json", action="store_true")
    nxt.add_argument("--ask", action="store_true")
    nxt.add_argument("--recommend", nargs=2, metavar=("LETTER", "WHY"), help="builder's check-cap recommendation")
    nxt.add_argument("--meta", action="store_true")
    rec.add_argument("step", choices=STEPS)
    rec.add_argument("--test-budget", nargs=2, type=int, metavar=("NET", "LIMIT"),
                     help="build/fix: repo-counted net test lines since Base and the approved limit")
    rec.add_argument("--model", required=True, type=record_value)
    rec.add_argument("--effort", required=True, type=record_value)
    rec.add_argument("--session", choices=("fresh", "builder"))
    val.add_argument("step", choices=("spec", "check", "accept", "done"))
    seat.add_argument("step")
    for p in (seat, nxt):
        p.add_argument("--config")
        p.add_argument("--builder-vendor")
    for p in (rec, summ, seat, nxt, val):
        p.add_argument("--repo", default=".")
    if (r := jflow_escaped.run(argv, secret, SLUG)) is not None:
        return r
    a = ap.parse_args(argv)
    repo = Path(git(a.repo, "rev-parse", "--show-toplevel"))
    if a.cmd == "seat":
        if a.step not in STEPS:
            raise SystemExit("unknown flow step")
        print(json.dumps(seat_for(repo, a.step, a)))
        return 0
    if a.cmd == "recall":
        return jflow_recall.run(a, repo, SLUG)
    if a.cmd == "suites":
        return jflow_suites.run(a, repo, SLUG, git_fn=git)
    if a.cmd == "checklist" and not a.slug:
        return jflow_checklist.run(repo, a.base)
    jflow_learn.guard(a, a.repo, repo)
    hub = jflow_gh.Hub.of(a, repo, SLUG)
    repo, run = (hub.repo, hub.run) if hub else (repo, repo / ".jflow" / a.slug)
    if a.cmd in jflow_gh.COMMENTS_ONLY:
        return hub.dispatch(a) or 0
    if a.cmd in ("learn", "usage"):
        if not hub and not (run / "spec.md").is_file():
            raise SystemExit(f"no {run / 'spec.md'}")
        entry = (jflow_learn if a.cmd == "learn" else jflow_usage).entry(a, hub.real if hub else repo, hub.head if hub else git(repo, "rev-parse", "HEAD"))
        if hub:
            hub.learn(entry)
        else:
            log = run / "run.jsonl"
            cut = log.is_file() and log.read_bytes()[-1:] not in (b"", b"\n")  # keep the last record whole
            with log.open("a", encoding="utf-8") as f:
                f.write("\n" * cut + json.dumps(entry) + "\n")
        print(json.dumps(entry))
        return 0
    if a.cmd == "checklist":
        if not (run / "spec.md").is_file():
            raise SystemExit(f"no {run / 'spec.md'}")
        return jflow_checklist.run(hub.real if hub else repo, a.base, (run / "spec.md").read_text("utf-8"))
    if a.cmd == "next":
        n = next_step(repo, run, a, hub)
        hub and hub.tidy(n)
        print(json.dumps(n) if a.json else n["blocker"] if a.ask and n["blocker"] else card(n))
        return 0
    pol = hub.done_policy if hub else done_policy(repo, getattr(a, "config", None)) if a.cmd in ("validate", "record") else None
    if a.cmd == "validate" and a.step == "done":
        ok, err, _ = safety.check_done_cmd(git, repo, run, a, hub, pol)
        if not ok:
            print(err, file=sys.stderr)
        return int(not ok)
    if a.cmd == "validate" or a.cmd == "record" and a.step in ("spec", "check", "accept"):
        errs = validate(repo, run, a.step, exact_head=pol["exact_head"],
                        real_head=hub.head if hub else git(repo, "rev-parse", "HEAD"))
        if errs:
            print("\n".join(errs), file=sys.stderr)
        if errs or a.cmd == "validate":
            return int(bool(errs))
    if a.cmd == "record" and a.step == "done":
        ok, err, _ = safety.check_done_cmd(git, repo, run, a, hub, pol, require_local_guard=True)
        if not ok:
            raise SystemExit(f"record done refused: {err}")
    if not (run / "spec.md").exists():
        raise SystemExit(f"no {run / 'spec.md'}")
    if a.cmd == "summary":
        s = summary(repo, run)
        print(json.dumps(s) if a.json else line(s))
        return 0
    entry = {"v": 1, "step": a.step, "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
             "sha": git(repo, "rev-parse", "HEAD"), "model": a.model, "effort": a.effort,
             "session": (a.session or "builder") if a.step in BUILDER_STEPS else "fresh",
             "skill": "jflow@" + hashlib.sha256((SKILL / "SKILL.md").read_bytes()).hexdigest()[:12], **jflow_usage.fields(a)}
    records = read_records(run)
    if a.step in ("build", "fix"):
        previous = next((r for r in reversed(records) if r.get("step") in ("spec", "build", "fix")), {})
        if a.test_budget:
            net, limit = a.test_budget
            if net > limit:
                raise SystemExit(f"test budget exceeded ({net} > {limit}): reduce growth or obtain repo approval")
            entry["test_budget"] = {"net": net, "limit": limit}
        elif "test_budget" in previous:
            raise SystemExit("recheck the repo test budget from Base to HEAD and pass --test-budget NET LIMIT")
    elif a.test_budget:
        raise SystemExit("--test-budget applies only to build and fix")
    if a.step == "check":
        entry.update(receipt_fields(p := receipts_of(run)[-1]), receipt_sha256=jflow_gh.text_sha(p.read_text("utf-8")))
    if a.step == "fix":
        entry["n"] = 1 + sum(r.get("step") == "fix" for r in records)
        if jflow_learn.missing(records):
            print(f"jflow: no learning recorded since the newest check: unless it is a private correction, save it with"
                  f" jflow.py learn {a.slug} --event fix --symptom ... --cause ... --fix ...", file=sys.stderr)
    if a.step == "done":
        entry["summary"] = summary(repo, run)
    kept = [r for r in records if not (a.step == "check" and r.get("step") == "check" and r.get("n") == entry["n"])]
    if hub:
        hub.post(a.step, entry)
    else:
        (run / "run.jsonl").write_text("".join(json.dumps(r) + "\n" for r in kept + [entry]), encoding="utf-8")
    print(line(entry["summary"]) if a.step == "done" else json.dumps(entry))
    return 0


if __name__ == "__main__":
    sys.exit(main())
