"""jflow.py learn: save one compact lesson where it happens, as a run.jsonl record with step "learning".

A fix round, an accepted defect or a human correction holds its symptom, cause and fix in context
at that moment; this records them in under 1 KB so nothing has to re-read a session transcript.
In issue and pull request mode the record is a jflow:record comment: on the pull request, or on the
issue before one exists. Run as `jflow_learn.py [REPO]` it says whether the repo's owner keeps human
corrections private. Standard library, Python 3.9+.
"""
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

from jflow_escaped import _ref_is_secret
from jflow_seats import record_value, secret

EVENTS = ("fix", "correction", "accepted", "inline")
TEXT = ("symptom", "cause", "fix")
MAX_BYTES = 1024


def add_args(sub):
    p = sub.add_parser("learn", help="record one lesson: what failed, why, and the fix")
    p.add_argument("slug", type=record_value)
    p.add_argument("--event", required=True, type=record_value, choices=EVENTS)
    for k in TEXT:
        p.add_argument(f"--{k}", required=True, type=record_value)
    p.add_argument("--scope", default="repo", type=record_value, choices=("repo", "cross-repo"))
    p.add_argument("--ref", action="append", default=[], help="optional, once: a check defect, commit, issue or URL")
    p.add_argument("--repo", default=".", type=record_value)
    p.add_argument("--config", type=record_value)
    p.add_argument("--confirmed", action="store_true", help="GitHub mode: the human approved a public write")
    return p


def standalone(repo):
    """True only when memory.remember's restriction marker and private store are both confirmed absent.
    The same rule as its private_memory.py: jflow also runs without that skill installed. Inherited git
    variables can send jflow to another repo than the folder's own, so both must be clear."""
    own = {k: v for k, v in os.environ.items() if k not in (
        "GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX", "GIT_CONFIG",
        "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT", "GIT_OBJECT_DIRECTORY")}
    return clear(repo, own) and clear(repo, dict(os.environ))


def clear(repo, env):
    found = subprocess.run(["git", "-C", str(repo), "rev-parse", "--git-common-dir"], capture_output=True, env=env)
    if found.returncode:
        return False
    common = Path(os.path.realpath(repo)) / os.fsdecode(found.stdout).rstrip("\n")
    try:
        (common / "config").open("rb").close()
    except OSError:
        return False
    try:
        os.lstat(common / "jskills-private")
        return False
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return subprocess.run(["git", "config", "--file", str(common / "config"), "--no-includes", "--get-all",
                           "jskills.restrictedMemory"], capture_output=True, env=env).returncode == 1


def guard(a, *repos):
    """Stop a human correction before anything is recorded, queued or sent, and without repeating it.
    repos: the --repo folder as given, and the one git resolved it to."""
    if a.cmd == "learn" and a.event == "correction" and not all(map(standalone, repos)):
        raise SystemExit("learn: refused by the restricted memory policy: this repo's human corrections stay private."
                         " Follow references/restricted.md")


def entry(a, repo, sha):
    """The record, or SystemExit naming the bad field: nothing is written before this passes."""
    if any(_ref_is_secret(r, repo, secret) for r in a.ref):  # every --ref, not only the one kept
        raise SystemExit("secret-like argument refused")
    if len(a.ref) > 1:
        raise SystemExit("learn: --ref may be given only once")
    vals = dict({k: getattr(a, k) for k in TEXT}, **({"ref": a.ref[0]} if a.ref else {}))
    for k, v in vals.items():
        if v.splitlines() != [v] or not v.strip():  # a line break anywhere, even leading or trailing
            raise SystemExit(f"learn: --{k} must be one non-empty line")
    e = {"v": 1, "step": "learning", "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
         "sha": sha, "event": a.event, "scope": a.scope, **{k: v.strip() for k, v in vals.items()}}
    size = len(json.dumps(e).encode("utf-8"))
    if size > MAX_BYTES:
        raise SystemExit(f"learn: the record is {size} bytes, over the {MAX_BYTES}-byte cap: say it shorter")
    return e


def missing(records):
    """True when no learning record follows the newest check record, or the run start without one."""
    last = max((i for i, r in enumerate(records) if r.get("step") == "check"), default=-1)
    return not any(r.get("step") == "learning" for r in records[last + 1:])


if __name__ == "__main__":
    print("standalone" if standalone(sys.argv[1] if len(sys.argv) > 1 else ".") else "restricted")
