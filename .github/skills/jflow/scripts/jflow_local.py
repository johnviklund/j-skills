"""Local-only GitHub mode for jflow.py, for a step run by an outer host such as conductor.

"stage" saves the run's repo facts and trusted marked comments under <git-dir>/jflow/<id>/. With
JFLOW_GH_LOCAL=1, show, next, validate, summary, checklist, note, record, learn, recall, usage and pr read that snapshot
plus the queued outbox, and append their writes to the outbox instead of running gh or git push.
"sync", outside the step, replays the outbox in order and drops each item once it is done.
Standard library, Python 3.9+.
"""
import datetime as dt
import json
import os
import re
import subprocess
from pathlib import Path

import jflow_safety as safety

PENDING = "{pr}"  # a pull request queued with "pr create", numbered at sync


def local():
    return os.environ.get("JFLOW_GH_LOCAL") == "1"


def add_args(sub):
    """The pr, stage and sync parsers, each with its slug and --repo."""
    pr = sub.add_parser("pr", help="GitHub mode: create, edit, ready or push the run's pull request")
    stage = sub.add_parser("stage", help="GitHub mode: save the run's comments for JFLOW_GH_LOCAL=1 steps")
    sync = sub.add_parser("sync", help="GitHub mode: send the queued writes of JFLOW_GH_LOCAL=1 steps")
    for p in (pr, stage, sync):
        p.add_argument("slug")
        p.add_argument("--repo", default=".")
    pr.add_argument("action", choices=("create", "edit", "ready", "push"))
    pr.add_argument("--title", help="pr create: the pull request title")
    pr.add_argument("--body-file", help="pr edit: the new pull request description")
    sync.add_argument("--expected-sha", help="sync: verify HEAD and push this exact commit SHA")
    sync.add_argument("--expected-branch", help="sync: verify current branch before syncing")
    sync.add_argument("--expected-nwo", help="sync: verify repository owner/name before syncing")
    sync.add_argument("--expected-issue", type=int, help="sync: verify issue number before syncing")
    sync.add_argument("--expected-remote-sha", help="sync: verify remote target ref SHA before pushing (empty for absent)")
    sync.add_argument("--allow-pushed-sha", action="store_true",
                      help="sync: allow remote target ref to already equal --expected-sha on retry")
    return pr, stage, sync


def git(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if p.returncode:
        raise SystemExit(f"git {args[0]} failed: " + ((p.stderr.strip().splitlines() or ["?"])[0]))
    return p.stdout.strip()


def guard(a, real, ident):
    """Refuse a live-only command in local mode, and a live read that would hide queued writes."""
    if local() and a.cmd in ("stage", "sync"):
        raise SystemExit(f"{a.cmd} needs live GitHub access: run it outside the step, without JFLOW_GH_LOCAL=1")
    if not local() and a.cmd in ("next", "stage") and Box(real, ident).items():
        raise SystemExit(f"unsynced jflow writes for {a.slug}: run jflow.py sync {a.slug} first")


class Box:
    """<git-dir>/jflow/<id>/: snapshot.json from stage, outbox.jsonl of queued writes."""

    def __init__(self, real, ident):
        self.dir = Path(git(real, "rev-parse", "--path-format=absolute", "--git-dir")) / "jflow" / str(ident)
        self.outbox, self.local = self.dir / "outbox.jsonl", local()
        self.syncing = self.dir / "syncing"  # there from a sync's first send until it, or a later stage, finishes

    def items(self):
        try:
            return [json.loads(l) for l in self.outbox.read_text("utf-8").splitlines() if l.strip()]
        except OSError:
            return []

    def snapshot(self):
        try:
            return json.loads((self.dir / "snapshot.json").read_text("utf-8"))
        except (OSError, ValueError):
            raise SystemExit(f"no staged snapshot in {self.dir}: run jflow.py stage <slug> outside the step first")

    def comments(self, staged):
        """Queued comments, as GitHub would list them: after every staged one, in queue order."""
        floor = max((c["created_at"] for c in staged), default="")
        return [{"created_at": max(it["at"], floor), "id": 10 ** 12 + i, "body": it["body"]["body"]}
                for i, it in enumerate(self.items()) if it["op"] == "api" and it["path"].endswith("/comments")]

    def pending_pr(self):
        return any(it["op"] == "pr" and it["do"] == "create" for it in self.items())

    def queue(self, item):
        self.dir.mkdir(parents=True, exist_ok=True)
        item["at"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self.outbox.open("a", encoding="utf-8") as f:
            f.write(json.dumps(item) + "\n")

    def drop(self, first=()):
        """Remove the first item once it has reached GitHub, so a retry starts at the next one,
        or with first, replace it."""
        rest = [*first, *self.items()[1:]]
        tmp = self.outbox.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(it) + "\n" for it in rest), "utf-8")
        os.replace(tmp, self.outbox)


def stage(hub, a):
    hub.box.dir.mkdir(parents=True, exist_ok=True)
    pub_sha, pub_known = hub.published_head()
    snap = {"nwo": hub.nwo, "public": hub.public, "default_branch": hub.default, "issue": hub.issue,
            "pr": hub.pr, "pr_head_sha": pub_sha, "pr_head_known": pub_known,
            "assignee": hub.assignee() if hub.issue else None,  # recall's person for spec
            "comments": [{k: c[k] for k in ("created_at", "id", "body")} for c in hub.raw]}
    tmp = hub.box.dir / "snapshot.tmp"
    tmp.write_text(json.dumps(snap), "utf-8")
    os.replace(tmp, hub.box.dir / "snapshot.json")
    hub.box.syncing.unlink(missing_ok=True)
    print(f"staged {hub.slug}: issue #{hub.issue}, " + (f"PR #{hub.pr}" if hub.pr else "no pull request")
          + f", {len(hub.raw)} jflow comments in {hub.box.dir}")


def remote_ref_sha(repo, remote, ref):
    """Current SHA of ref on remote via git ls-remote, or None if the ref does not exist."""
    p = subprocess.run(["git", "-C", str(repo), "ls-remote", "--heads", remote, ref],
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit(f"git ls-remote {remote} {ref} failed: " + ((p.stderr.strip().splitlines() or ["?"])[0]))
    for line in p.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == ref:
            return parts[0]
    return None


def is_ancestor(repo, ancestor, descendant):
    if not ancestor or not descendant:
        return False
    return subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", ancestor, descendant],
                          capture_output=True, text=True).returncode == 0


def _queued_done_info(item):
    """If item is a queued jflow:record comment for step 'done', return (record_dict_or_None, marker_sha)."""
    if not (item.get("op") == "api" and str(item.get("path", "")).endswith("/comments")):
        return None
    body = ((item.get("body") or {}).get("body") or "").replace("\r\n", "\n")
    if "jflow:record" not in body:
        return None
    mark = re.match(r"<!-- jflow:record v1((?: [a-z]+=[\w.#-]+)*) -->", body)
    attrs = dict(x.split("=", 1) for x in mark[1].split()) if mark else {}
    m = re.search(r"```json\n(.*?)\n```", body, re.S)
    if m:
        try:
            rec = json.loads(m[1])
            return (rec, attrs.get("sha")) if isinstance(rec, dict) and rec.get("step") == "done" else None
        except ValueError:
            pass
    if re.search(r'"step"\s*:\s*"done"', body):
        return None, attrs.get("sha")
    return None


def sync(hub, a):
    items = hub.box.items()
    if items:
        hub.confirm(a)
    exp_nwo = getattr(a, "expected_nwo", None)
    exp_issue = getattr(a, "expected_issue", None)
    exp_branch = getattr(a, "expected_branch", None)
    exp_sha = getattr(a, "expected_sha", None)
    exp_remote = getattr(a, "expected_remote_sha", None)
    allow_pushed = bool(getattr(a, "allow_pushed_sha", False))
    if exp_nwo and exp_nwo.lower() != (hub.nwo or "").lower():
        raise SystemExit(f"sync refused: repo {hub.nwo!r} does not match expected {exp_nwo!r}; nothing was synced")
    if exp_issue is not None and exp_issue != hub.issue:
        raise SystemExit(f"sync refused: issue #{hub.issue} does not match expected #{exp_issue}; nothing was synced")
    branch_now = git(hub.real, "branch", "--show-current")
    head_now = git(hub.real, "rev-parse", "HEAD")
    if exp_branch is not None and branch_now != exp_branch:
        raise SystemExit(f"sync refused: checkout is on {branch_now or 'detached HEAD'}, expected {exp_branch}; nothing was synced")
    if exp_sha and head_now != exp_sha:
        raise SystemExit(f"sync refused: local HEAD is {head_now[:12]}, expected {exp_sha[:12]}; nothing was synced")
    push_sha = exp_sha or head_now
    has_push = False
    for item in items:
        if item.get("nwo") and str(item["nwo"]).lower() != (hub.nwo or "").lower():
            raise SystemExit(f"sync refused: queued item repo {item['nwo']!r} does not match {hub.nwo!r}; nothing was synced")
        if item.get("issue") is not None and int(item["issue"]) != hub.issue:
            raise SystemExit(f"sync refused: queued item issue #{item['issue']} does not match #{hub.issue}; nothing was synced")
        if item.get("op") == "pr":
            if item.get("do") in ("push", "create", "ready"):
                has_push = True
            if item.get("branch") and exp_branch is None and branch_now != item["branch"]:
                raise SystemExit(f"sync refused: checkout is on {branch_now or 'detached HEAD'}, queued on {item['branch']}; nothing was synced")
            if item.get("sha") and not is_ancestor(hub.real, item["sha"], push_sha):
                raise SystemExit(f"sync refused: queued commit {item['sha'][:12]} is not an ancestor of {push_sha[:12]}; nothing was synced")
    if has_push and exp_remote is not None:
        ref = f"refs/heads/jflow/{hub.issue}"
        actual_remote = remote_ref_sha(hub.real, "origin", ref)
        want = exp_remote or None
        allowed = {want} | ({push_sha} if allow_pushed else set())
        if actual_remote not in allowed:
            raise SystemExit(f"sync refused: remote {ref} is {actual_remote or '<absent>'}, expected {want or '<absent>'}; nothing was synced")
    # Priority 3: validate candidate tree against latest applicable clean receipt before publishing pr ready or done record.
    full_push = safety.resolve_commit(hub._git_raw, hub.real, push_sha) or push_sha
    completion_checks = [(idx, item, item.get("op") == "pr" and item.get("do") == "ready", _queued_done_info(item))
                         for idx, item in enumerate(items)]
    if any(is_ready or done_info is not None for _, _, is_ready, done_info in completion_checks):
        actual_pub, pub_known = hub.published_head()
        pub_disp = actual_pub[:12] if actual_pub else ("<unpushed>" if pub_known else "<unknown>")
        for idx, item, is_ready, done_info in completion_checks:
            if not (is_ready or done_info is not None):
                continue
            if is_ready and item.get("sha"):
                q_sha = safety.resolve_commit(hub._git_raw, hub.real, item["sha"]) or item["sha"]
                if q_sha != full_push:
                    raise SystemExit(
                        f"sync refused: queued pr ready commit {q_sha[:12]} disagrees with pushed head "
                        f"{full_push[:12]} (local {head_now[:12]}, published {pub_disp}); nothing was synced")
            if done_info is not None:
                rec, mark_sha = done_info
                if rec is None:
                    raise SystemExit("sync refused: queued done record holds invalid JSON; nothing was synced")
                for label, raw_sha in (("done record", rec.get("sha")), ("done marker", mark_sha)):
                    if raw_sha:
                        q_sha = safety.resolve_commit(hub._git_raw, hub.real, raw_sha) or raw_sha
                        if q_sha != full_push:
                            raise SystemExit(
                                f"sync refused: queued {label} commit {q_sha[:12]} disagrees with pushed head "
                                f"{full_push[:12]} (local {head_now[:12]}, published {pub_disp}); nothing was synced")
            will_push = is_ready or any(
                x.get("op") == "pr" and x.get("do") in ("push", "create", "ready") for x in items[:idx])
            ok, err, _ = hub.verify_done_proof(
                head_sha=push_sha, check_dirty=True, queued_items=items[:idx],
                require_published=bool(not will_push and hub.done_policy.get("exact_head")),
                published_sha=actual_pub, published_known=pub_known)
            if not ok:
                raise SystemExit(f"sync refused: stale proof before publishing done/ready: {err}; nothing was synced")
    if items:
        hub.box.syncing.touch()
    for item in items:
        send(hub, item, push_sha=push_sha)
        hub.box.drop()
    # The snapshot no longer matches GitHub: the next local step stages again.
    (hub.box.dir / "snapshot.json").unlink(missing_ok=True)
    hub.box.syncing.unlink(missing_ok=True)
    print(f"synced {len(items)} queued jflow writes for {hub.slug}" + (f" (PR #{hub.pr})" if hub.pr else ""))


def pr(hub, a):
    branch_now = git(hub.real, "branch", "--show-current")
    item = {"op": "pr", "do": a.action, "sha": hub.head, "branch": branch_now,
            "nwo": hub.nwo, "issue": hub.issue, "target_ref": f"refs/heads/jflow/{hub.issue}"}
    if a.action == "create":
        if not a.title:
            raise SystemExit("pr create needs --title")
        if hub.pr == PENDING:
            raise SystemExit("a pull request is already queued for this run")
        item["title"] = a.title
    elif not hub.pr and a.action != "push":
        raise SystemExit(f"no pull request for {hub.slug}: run jflow.py pr {hub.slug} create first")
    if a.action == "edit":
        if not a.body_file:
            raise SystemExit("pr edit needs --body-file")
        item["body"] = Path(a.body_file).read_text("utf-8")
    if a.action == "ready":
        ok, err, _ = hub.verify_done_proof(head_sha=hub.head, check_dirty=True, require_published=not hub.box.local)
        if not ok:
            raise SystemExit(f"pr ready refused: {err}")
    if hub.box.local:
        hub.box.queue(item)
        return print(f"queued pr {a.action} for {hub.slug}: jflow.py sync sends it")
    send(hub, item, push_sha=hub.head)
    print(f"pr {a.action} done for {hub.slug}" + (f": PR #{hub.pr}" if hub.pr else ""))


def send(hub, item, push_sha=None):
    """One outbox item, live."""
    if item["op"] == "api":
        path = item["path"]
        if PENDING in path:
            if not hub.pr:
                raise SystemExit("a queued comment is for a pull request that does not exist yet")
            path = path.replace(PENDING, str(hub.pr))
        if path.endswith("/comments"):
            # GitHub may save a comment and the reply still get lost: count the copies before the
            # first try, so a retry that finds one more knows the comment is already there.
            text = item["body"]["body"]
            have = sum((c.get("body") or "").replace("\r\n", "\n") == text
                       for c in hub.api(path + "?per_page=100"))
            if "seen" in item and have > item["seen"]:
                return
            hub.box.drop([dict(item, seen=item.get("seen", have))])
        return hub.api(path, item["body"], missing=item["missing"], method=item["method"])
    do = item["do"]
    if do in ("push", "create", "ready"):
        push(hub, sha=push_sha)  # GitHub opens or readies a pull request only for a branch it has
    if do == "create":
        if hub.pr and hub.api(f"repos/{hub.nwo}/pulls/{hub.pr}").get("state") == "open":
            return  # a retried sync, or a PR opened by hand: reuse it
        # From a fork, GitHub needs the head as owner:branch.
        fork = re.search(r"github\.com[:/]([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", git(hub.real, "remote", "get-url", "origin"))
        owner = f"{fork[1]}:" if fork and f"{fork[1]}/{fork[2]}".lower() != hub.nwo.lower() else ""
        hub.pr = hub.api(f"repos/{hub.nwo}/pulls", {
            "title": item["title"], "head": f"{owner}jflow/{hub.issue}", "base": hub.default,
            "body": f"Closes #{hub.issue}", "draft": True})["number"]
    elif do == "edit":
        hub.api(f"repos/{hub.nwo}/pulls/{hub.pr}", {"body": item["body"]}, method="PATCH")
    elif do == "ready":
        p = subprocess.run(["gh", "pr", "ready", str(hub.pr), "--repo", hub.nwo], capture_output=True,
                           text=True, cwd=hub.real)
        if p.returncode:
            raise SystemExit("gh pr ready failed: " + (p.stderr.strip().splitlines() or [f"exit {p.returncode}"])[0])


def push(hub, sha=None):
    """Push the explicit validated commit SHA to jflow/<issue>; gitleaks always scans unpushed commits first."""
    real, remote = hub.real, "origin"
    target_sha = sha or hub.head
    if not target_sha or not re.fullmatch(r"[0-9a-fA-F]{7,40}", target_sha):
        raise SystemExit(f"push refused: invalid target commit SHA {target_sha!r}; nothing was pushed")
    try:
        p = subprocess.run(["gitleaks", "git", "--no-banner", "--redact", "--log-opts",
                            f"{target_sha} --not --remotes={remote}", str(real)], capture_output=True, text=True)
    except OSError:
        raise SystemExit("gitleaks not found: install gitleaks; nothing was pushed")
    if p.returncode:
        raise SystemExit("gitleaks flagged unpushed commits, or failed: nothing was pushed\n" + (p.stdout + p.stderr)[-2000:])
    git(real, "push", "-q", remote, f"{target_sha}:refs/heads/jflow/{hub.issue}")
