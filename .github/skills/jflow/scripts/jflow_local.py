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
    snap = {"nwo": hub.nwo, "public": hub.public, "default_branch": hub.default, "issue": hub.issue,
            "pr": hub.pr, "assignee": hub.assignee() if hub.issue else None,  # recall's person for spec
            "comments": [{k: c[k] for k in ("created_at", "id", "body")} for c in hub.raw]}
    tmp = hub.box.dir / "snapshot.tmp"
    tmp.write_text(json.dumps(snap), "utf-8")
    os.replace(tmp, hub.box.dir / "snapshot.json")
    print(f"staged {hub.slug}: issue #{hub.issue}, " + (f"PR #{hub.pr}" if hub.pr else "no pull request")
          + f", {len(hub.raw)} jflow comments in {hub.box.dir}")


def sync(hub, a):
    items = hub.box.items()
    if items:
        hub.confirm(a)
    for item in items:
        send(hub, item)
        hub.box.drop()
    # The snapshot no longer matches GitHub: the next local step stages again.
    (hub.box.dir / "snapshot.json").unlink(missing_ok=True)
    print(f"synced {len(items)} queued jflow writes for {hub.slug}" + (f" (PR #{hub.pr})" if hub.pr else ""))


def pr(hub, a):
    item = {"op": "pr", "do": a.action}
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
    if hub.box.local:
        hub.box.queue(item)
        return print(f"queued pr {a.action} for {hub.slug}: jflow.py sync sends it")
    send(hub, item)
    print(f"pr {a.action} done for {hub.slug}" + (f": PR #{hub.pr}" if hub.pr else ""))


def send(hub, item):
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
        push(hub)  # GitHub opens or readies a pull request only for a branch it has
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


def push(hub):
    """Push HEAD to jflow/<issue>; with no executable pre-push hook, gitleaks scans unpushed commits first."""
    real, remote = hub.real, "origin"
    hook = Path(git(real, "rev-parse", "--path-format=absolute", "--git-path", "hooks/pre-push"))
    if not (hook.is_file() and os.access(hook, os.X_OK)):
        try:
            p = subprocess.run(["gitleaks", "git", "--no-banner", "--redact", "--log-opts",
                                f"HEAD --not --remotes={remote}", str(real)], capture_output=True, text=True)
        except OSError:
            raise SystemExit("gitleaks not found and no pre-push hook: install gitleaks; nothing was pushed")
        if p.returncode:
            raise SystemExit("gitleaks flagged unpushed commits, or failed: nothing was pushed\n" + (p.stdout + p.stderr)[-2000:])
    git(real, "push", "-q", remote, f"HEAD:refs/heads/jflow/{hub.issue}")
