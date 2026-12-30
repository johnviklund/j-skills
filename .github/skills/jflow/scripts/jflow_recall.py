"""jflow.py recall: read stored lessons, memory pages, preferences and research for one step.

The repo's config names a knowledge provider in "knowledge": a command run without a shell that
reads one JSON request on stdin and prints {"entries": [...]}. Code fixes the scope and the token
budget for each step, and logs each lookup as a compact run.jsonl record with step "retrieval",
holding opaque revision IDs and token counts, never the entry, query or person. Without "knowledge" it
writes nothing. A failing provider costs a warning, never the run. Standard library, Python 3.9+.
"""
import datetime as dt
import json
import re
import subprocess
import sys

import jflow_feedback as feedback
import jflow_gh
from jflow_seats import record_value, seats, secret

KINDS = {"spec": ["preference", "lesson", "memory", "research"]}
CODING = ["lesson", "memory"]  # build, check and fix: no research and no raw pages
BUDGETS = {"spec": 4000, "build": 1500, "check": 1500, "fix": 1500}
FIELDS = ("ref", "kind", "layer", "title", "text")
TIMEOUT = 30
HEX40 = re.compile(r"[0-9a-f]{40}", re.I)


def add_args(sub):
    p = sub.add_parser("recall", help="look up stored knowledge for a step, within its token budget")
    p.add_argument("slug", type=record_value)
    p.add_argument("--step", choices=tuple(BUDGETS))
    p.add_argument("--query", type=record_value)
    p.add_argument("--decide", choices=feedback.DECISIONS, help="log what this step did with the lesson --rev names")
    p.add_argument("--rev", help="with --decide: the lesson's rev from a lookup in this run")
    p.add_argument("--evidence", help="with --decide: row:N, check-N#D or commit:SHA; used and confirmed need it")
    p.add_argument("--status", action="store_true", help="print the decisions on each lesson; no credit is awarded")
    p.add_argument("--person", type=record_value, help="spec only: whose preferences to read")
    p.add_argument("--budget", type=int, help="the token budget, instead of the step's default")
    p.add_argument("--json", action="store_true")
    p.add_argument("--repo", default=".")  # a real path may look like a token: never refused
    p.add_argument("--config")
    p.add_argument("--confirmed", action="store_true", help="GitHub mode: the human approved a public write")


def tokens(text):
    return max(1, (len(text) + 3) // 4)


def ref_secret(ref):
    """A path, anchor or 40-character commit sha, alone or in a file name, is fine; a part that looks
    like a token is not."""
    return any(secret(p) and not HEX40.fullmatch(p) for p in re.split(r"[/\\#:@?&=.]+", ref))


def ask(command, request, repo):
    """The provider's entries, or a short error that names no provider output."""
    try:
        p = subprocess.run(command, input=json.dumps(request).encode("utf-8"), capture_output=True,
                           cwd=str(repo), timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return None, f"timed out after {TIMEOUT} s"
    except (OSError, ValueError):  # ValueError: a NUL byte in the command
        return None, "command not found or not runnable"
    if p.returncode:
        return None, f"exit {p.returncode}"
    try:
        entries = json.loads(p.stdout.decode("utf-8"))["entries"]
        if not isinstance(entries, list) or not all(
                isinstance(e, dict) and all(isinstance(e.get(k), str) for k in FIELDS) for e in entries):
            raise ValueError
    except (ValueError, TypeError, KeyError, UnicodeError):
        return None, "invalid JSON output"
    return entries, None


def fit(entries, budget):
    """Whole entries in order while they fit; then at most one entry cut to the tokens left."""
    out, left = [], budget
    for e in entries:
        t = tokens(e["text"])
        if t > left:
            if left:
                out.append(dict(e, text=e["text"][:4 * left - 3], tokens=left, cut=True))
            break
        out.append(dict(e, tokens=t, cut=False))
        left -= t
    return out


def run(a, repo, slug_re):
    if ((a.query is not None) + bool(a.decide) + a.status != 1 or bool(a.step) == a.status
            or bool(a.rev) != bool(a.decide) or a.evidence is not None and not a.decide):
        raise SystemExit("recall: give --step with --query, --step with --decide and --rev, or --status alone")
    for name in ("query", "person"):
        v = getattr(a, name)
        if v is not None and (v.splitlines() != [v] or not v.strip()):
            raise SystemExit(f"recall: --{name} must be one non-empty line")
    if a.person is not None and a.step != "spec":
        raise SystemExit("recall: --person goes only with --step spec")
    if a.budget is not None and a.budget < 1:
        raise SystemExit("recall: --budget must be a positive integer")
    if a.decide or a.status:
        hub, run_dir = jflow_gh.Hub.of(a, repo, slug_re), repo / ".jflow" / a.slug
        if not (hub.issue if hub else run_dir.is_dir()):
            raise SystemExit(f"recall: no jflow run for {a.slug}")
        return (feedback.decide if a.decide else feedback.status)(a, repo, hub, run_dir) or 0
    k = seats(repo, a.config).get("knowledge")
    if not k:
        return 0  # no knowledge provider: standalone jflow is unchanged
    hub = jflow_gh.Hub.of(a, repo, slug_re)
    kinds = KINDS.get(a.step, CODING)
    budget = a.budget or k.get("budgets", {}).get(a.step) or BUDGETS[a.step]
    person = a.person or k.get("person") or (hub.assignee() if hub and hub.issue else None) if a.step == "spec" else None
    request = {"v": 1, "step": a.step, "kinds": kinds, "query": a.query, "budget": budget,
               "repo": str(repo), "person": person}
    got, error = ask(k["command"], request, repo)
    shown = []
    if error:
        print(f"jflow: knowledge provider failed ({error}); this step goes on without it", file=sys.stderr)
    else:
        kept = [e for e in got if e["kind"] in kinds]
        bad = [e for e in kept if ref_secret(e["ref"]) or secret(e["layer"])]
        if bad:
            print(f"jflow: dropped {len(bad)} knowledge entr{'ies' if len(bad) > 1 else 'y'}"
                  " with a secret-like ref or layer", file=sys.stderr)
        kept = [e for e in kept if e not in bad]
        if a.step == "spec":
            kept.sort(key=lambda e: e["kind"] != "preference")
        shown = fit(kept, budget)
        feedback.mint(None if hub and not hub.issue else feedback.map_path(repo, hub, a.slug), shown)
    total = sum(e["tokens"] for e in shown)
    record = {"v": 1, "step": "retrieval", "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
              "sha": hub.head if hub else subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                                                         capture_output=True, text=True).stdout.strip(),
              "for_step": a.step, "kinds": kinds, "budget": budget, "tokens": total,
              "status": "error" if error else "ok",
              "entries": [{"ref": e["rev"], "kind": e["kind"], "tokens": e["tokens"], "rev": e["rev"], "cut": e["cut"],
                           "layer": e["layer"] if e["layer"] in ("factory", "repo", "upstream") else "private"} for e in shown],
              **({"error": error} if error else {})}
    if hub and not hub.issue:
        print(f"jflow: no issue for {hub.slug} yet, so this lookup is not logged", file=sys.stderr)
    else:
        feedback.save(hub, repo / ".jflow" / a.slug, record)
    if error:
        return 0
    if a.json:
        print(json.dumps({k: record[k] for k in ("for_step", "kinds", "budget", "tokens")} | {"entries": shown}))
    elif shown:
        print(f"# Knowledge for {a.step}: {total} of {budget} tokens")
        for e in shown:
            print(f"\n## {e['title']}\n{e['kind']} · {e['layer']} · {e['ref']} · {e['rev']}\n\n{e['text']}")
    return 0
