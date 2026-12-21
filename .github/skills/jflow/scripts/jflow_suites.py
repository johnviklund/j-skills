"""Required verification suite runner and proof checker for jflow done_policy.

Stores per-run suite results bound to clean HEAD under <git-dir>/jflow/<id>/suites.json so
no .jflow/ files or extra outbox.jsonl step types are added during done.
Standard library, Python 3.9+.
"""
import datetime as dt
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import jflow_seats

URL_RE = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/issues/(\d+)/?")


def run_ident(slug):
    m = re.fullmatch(r"#(\d+)", slug) or URL_RE.fullmatch(slug)
    return m[2] if m and m.re is URL_RE else m[1] if m else slug


def format_command(cmd):
    if isinstance(cmd, list):
        return shlex.join(cmd)
    return str(cmd).strip()


def retry_command(slug, config=None):
    cmd = ["jflow.py", "suites", str(slug)]
    if config:
        cmd += ["--config", str(config)]
    return shlex.join(cmd)


def suites_path(git_fn, real_repo, ident):
    git_dir = git_fn(real_repo, "rev-parse", "--path-format=absolute", "--git-dir")
    return Path(git_dir) / "jflow" / str(ident) / "suites.json"


def _write_json_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _read_suites(path):
    try:
        data = json.loads(path.read_text("utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _resolve_commit(git_fn, real_repo, rev):
    if not rev:
        return None
    p = git_fn(real_repo, "rev-parse", "--verify", f"{rev}^{{commit}}", check=False)
    return p.stdout.strip() if p.returncode == 0 else None


def add_args(sub):
    p = sub.add_parser("suites", help="Run and record done_policy.required_suites on clean HEAD")
    p.add_argument("slug")
    p.add_argument("--suite", action="append", help="run only named required suite(s)")
    p.add_argument("--config")
    p.add_argument("--repo", default=".")
    p.add_argument("--json", action="store_true")
    return p


def verify_required_suites(git_fn, real_repo, ident, head_sha, policy, *, slug=None, config=None):
    """Verify every configured required_suite passed on exact commit head_sha. Returns (ok, err_or_None)."""
    required = policy.get("required_suites") or []
    if not required:
        return True, None
    full_head = _resolve_commit(git_fn, real_repo, head_sha) or str(head_sha)
    retry = retry_command(slug or ident, config)
    path = suites_path(git_fn, real_repo, ident)
    data = _read_suites(path)
    if not data or data.get("v") != 1 or not isinstance(data.get("suites"), dict):
        items = "; ".join(f"{s['name']} [missing]: {format_command(s['command'])}" for s in required)
        return False, f"required suites unverified at {full_head[:12]}: {items}. Retry: {retry}"
    rec_sha = data.get("sha") or ""
    full_rec = _resolve_commit(git_fn, real_repo, rec_sha) or rec_sha
    if full_rec != full_head:
        items = "; ".join(f"{s['name']} [stale]: {format_command(s['command'])}" for s in required)
        rec_disp = full_rec[:12] if full_rec else "<none>"
        return False, (f"required suites stale at {full_head[:12]} (recorded @ {rec_disp}): "
                       f"{items}. Retry: {retry}")
    recorded = data["suites"]
    problems = []
    for s in required:
        name, cmd = s["name"], s["command"]
        entry = recorded.get(name)
        cmd_s = format_command(cmd)
        if not isinstance(entry, dict):
            problems.append(f"{name} [missing]: {cmd_s}")
        elif entry.get("command") != cmd:
            problems.append(f"{name} [stale-command]: {cmd_s}")
        elif entry.get("status") == "failed":
            rc = entry.get("returncode")
            problems.append(f"{name} [failed, exit {rc}]: {cmd_s}")
        elif entry.get("status") != "passed" or entry.get("returncode") != 0:
            st = entry.get("status") or "incomplete"
            problems.append(f"{name} [{st}]: {cmd_s}")
    if problems:
        return False, f"required suites unverified at {full_head[:12]}: {'; '.join(problems)}. Retry: {retry}"
    return True, None


def run(a, repo, slug_re, *, git_fn):
    import jflow_gh
    import jflow_safety as safety

    m = re.fullmatch(r"#(\d+)", a.slug) or URL_RE.fullmatch(a.slug)
    if not m and not slug_re.fullmatch(a.slug):
        raise SystemExit(f"bad slug: {a.slug!r}")
    is_gh = bool(m) or jflow_gh.github_mode(a, repo)
    ident = run_ident(a.slug)
    policy = jflow_seats.done_policy(repo, a.config)
    required = policy["required_suites"]
    head = git_fn(repo, "rev-parse", "HEAD")
    retry = retry_command(a.slug, a.config)
    if not required:
        out = {"v": 1, "sha": head, "suites": {}, "passed": True}
        print(json.dumps(out) if a.json else f"no required_suites configured for {a.slug} @ {head[:12]}")
        return 0

    by_name = {s["name"]: s for s in required}
    if a.suite:
        unknown = [n for n in a.suite if n not in by_name]
        if unknown:
            raise SystemExit(f"unknown required suite(s): {', '.join(unknown)}")
        targets = [by_name[n] for n in dict.fromkeys(a.suite)]
    else:
        targets = list(required)

    dirty = safety.relevant_dirty_files(git_fn, repo, policy, file_mode=not is_gh)
    if dirty:
        print(f"suites refused at {head[:12]}: uncommitted working-tree change(s): {', '.join(dirty)}. "
              f"Retry: {retry}", file=sys.stderr)
        return 1

    path = suites_path(git_fn, repo, ident)
    existing = _read_suites(path)
    if a.suite and existing and existing.get("v") == 1 and existing.get("sha") == head and isinstance(existing.get("suites"), dict):
        suites_map = dict(existing["suites"])
    else:
        suites_map = {}

    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for s in targets:
        suites_map[s["name"]] = {"name": s["name"], "command": s["command"],
                                 "status": "incomplete", "returncode": None, "at": now}
    state = {"v": 1, "sha": head, "suites": suites_map}
    _write_json_atomic(path, state)

    failures = []
    for s in targets:
        name, cmd = s["name"], s["command"]
        cmd_s = format_command(cmd)
        try:
            p = subprocess.run(cmd, cwd=str(repo), shell=isinstance(cmd, str), capture_output=True, text=True)
            rc = p.returncode
            detail = (p.stderr or p.stdout or "").strip()
        except OSError as err:
            rc = 127
            detail = str(err)
        head_after = git_fn(repo, "rev-parse", "HEAD")
        dirty_after = safety.relevant_dirty_files(git_fn, repo, policy, file_mode=not is_gh)
        finished_at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if head_after != head or dirty_after:
            status = "incomplete"
            reason = f"HEAD moved to {head_after[:12]}" if head_after != head else f"dirty tree: {', '.join(dirty_after)}"
            failures.append((name, status, rc, cmd_s, reason))
        elif rc == 0:
            status = "passed"
        else:
            status = "failed"
            failures.append((name, status, rc, cmd_s, detail.splitlines()[-1] if detail else f"exit {rc}"))
        suites_map[name] = {"name": name, "command": cmd, "status": status, "returncode": rc, "at": finished_at}
        _write_json_atomic(path, state)

    ok = not failures
    if a.json:
        print(json.dumps({**state, "passed": ok, "retry": retry}))
    if failures:
        parts = [f"{n} [{st}, exit {rc}]: {c} ({msg})" for n, st, rc, c, msg in failures]
        print(f"required suites failed at {head[:12]}: {'; '.join(parts)}. Retry: {retry}", file=sys.stderr)
        return 1
    if not a.json:
        names = ", ".join(s["name"] for s in targets)
        print(f"required suites passed at {head[:12]}: {names}")
    return 0
