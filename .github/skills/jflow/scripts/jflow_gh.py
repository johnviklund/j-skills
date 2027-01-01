"""Issue and pull request mode for jflow.py: the run lives in GitHub comments, not in .jflow/.

Hub replays the marked comments, in posting order, into a temporary git repo whose history
mirrors that order on top of the real code trees, so jflow.py's rules run unchanged.
With JFLOW_GH_LOCAL=1 (jflow_local.py) it reads a snapshot that "stage" saved under
<git-dir>/jflow/<id>/ and queues its writes there for "sync": the step never runs gh or git push.
Standard library, Python 3.9+.
"""
import atexit
import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import jflow_local
import jflow_safety as safety
import jflow_seats

URL = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/issues/(\d+)/?")
MARK = re.compile(r"<!-- jflow:(spec|accepted|notes|receipt|record) v1((?: [a-z]+=[\w.#-]+)*) -->\n?")
# Anyone can comment on a public repo: only the gh user and people with write access steer the run.
WRITE = ("admin", "maintain", "write")
POSTS = {"spec": "spec", "check": "receipt", "accept": "accepted"}
SHA = re.compile(r"[0-9a-f]{7,40}")
QUEUED = 10 ** 12  # queued comments get ids from here on, far above GitHub's own


def git(repo, *args, **kw):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                          **kw).stdout.strip()


def api(path, body=None, cwd=None, missing=False, method=None):
    """gh api, as parsed JSON; a list endpoint returns every page joined. missing: None on a refusal."""
    if body is not None:
        write = ["-X", method or "POST", "--input", "-"]
    elif method:
        write = ["-X", method]
    else:
        write = ["--paginate"]
    try:
        p = subprocess.run(["gh", "api", path, *write], capture_output=True, text=True, cwd=cwd,
                           input=None if body is None else json.dumps(body))
    except OSError:
        raise SystemExit("gh not found: install the GitHub CLI for issue and pull request mode")
    if p.returncode:
        if re.search(r"auth login|not logged in|authenticat|bad credentials|HTTP 401", p.stderr, re.I):
            raise SystemExit("gh is not authenticated: run gh auth login")
        if missing and re.search(r"HTTP 40[34]", p.stderr):
            return None
        raise SystemExit("gh api failed: " + (p.stderr.strip().splitlines() or [f"exit {p.returncode}"])[0])
    pages, out, i = [], p.stdout.strip(), 0
    try:  # --paginate prints one JSON document per page
        while i < len(out):
            page, i = json.JSONDecoder().raw_decode(out, i)
            pages.append(page)
            i = len(out) - len(out[i:].lstrip())
    except ValueError:
        raise SystemExit(f"gh api {path}: not JSON")
    return [x for p in pages for x in p] if pages and isinstance(pages[0], list) else (pages or [{}])[0]


def digest(body):
    return hashlib.sha256(body.replace("\r\n", "\n").encode()).hexdigest()


def text_sha(data):
    """A receipt's fingerprint: its exact bytes but for CRLF and one final newline, which file and comment may not share."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n").removesuffix(b"\n")).hexdigest()


def github_mode(a, repo):
    """A plain slug runs in GitHub mode when the external config or git config says so."""
    def mode(path):
        try:
            return json.loads(Path(path).read_text("utf-8")).get("mode")
        except (OSError, ValueError, AttributeError):
            return None  # seats() reports a bad config file

    if mode(repo / ".jflow/config.json") is not None:
        raise SystemExit(".jflow/config.json cannot set mode: use git config jflow.mode or an external config")
    external = getattr(a, "config", None) or os.environ.get("JFLOW_CONFIG")
    chosen = mode(external) if external else None
    if chosen is None:
        chosen = subprocess.run(["git", "-C", str(repo), "config", "--get", "jflow.mode"],
                                capture_output=True, text=True).stdout.strip() or None
    if chosen not in (None, "jflow", "github"):
        raise SystemExit("mode must be jflow or github")
    return chosen == "github"


def confirm_public_writes(a, repo):
    """True only when config or git config opts into asking before public-repo GitHub writes."""
    def flag(path):
        try:
            return bool(json.loads(Path(path).read_text("utf-8")).get("confirm_public_writes"))
        except (OSError, ValueError, AttributeError):
            return False

    external = getattr(a, "config", None) or os.environ.get("JFLOW_CONFIG")
    if (external and flag(external)) or flag(repo / ".jflow/config.json"):
        return True
    val = subprocess.run(["git", "-C", str(repo), "config", "--get", "jflow.confirmPublicWrites"],
                         capture_output=True, text=True).stdout.strip().lower()
    return val in ("1", "true", "yes")


COMMENTS_ONLY = ("show", "note", "pr", "stage", "sync")


def add_args(sub, rec, summ, val):
    """GitHub mode's note, show, pr, stage and sync commands and options."""
    note = sub.add_parser("note", help="GitHub mode: post a builder note to the pull request")
    show = sub.add_parser("show", help="GitHub mode: print a run's spec, notes, receipts and records, read-only")
    show.add_argument("--spec", action="store_true", help="only the spec and its Accepted lines")
    extra = jflow_local.add_args(sub)
    for p in (note, show):
        p.add_argument("slug")
        p.add_argument("--repo", default=".")
    for p in (rec, val, note):
        p.add_argument("--file", help="GitHub mode: the spec, receipt, Accepted lines or note to post")
    for p in (rec, note, *extra):
        p.add_argument("--confirmed", action="store_true", help="GitHub mode: the human approved a public write")
    for p in (rec, summ, val, note, show, *extra):
        p.add_argument("--config")


class Hub:
    @classmethod
    def of(cls, a, real, slug):
        """The run's Hub in GitHub mode; None in .jflow/ mode. Refuses a bad slug in both."""
        m = re.fullmatch(r"#(\d+)", a.slug) or URL.fullmatch(a.slug)
        if not m and not slug.fullmatch(a.slug):
            raise SystemExit(f"bad slug: {a.slug!r}")  # repr: a newline in it stays on one line
        if not m and not github_mode(a, real):
            if a.cmd in COMMENTS_ONLY:
                raise SystemExit(f"{a.cmd} works only in issue and pull request mode")
            return None
        try:
            jflow_local.guard(a, real, m[2] if m and m.re is URL else m[1] if m else a.slug)
            return cls(a, real, m)
        except subprocess.CalledProcessError as error:
            raise SystemExit("git failed: " + ((error.stderr or "").strip().splitlines() or ["?"])[0])
        except OSError as error:
            raise SystemExit(f"cannot read {error.filename}: {error.strerror}")

    def __init__(self, a, real, m):
        self.real, self.head = real, git(real, "rev-parse", "HEAD")
        self.config_path = getattr(a, "config", None)
        self.done_policy = jflow_seats.done_policy(real, self.config_path)
        self.ident = m[2] if m and m.re is URL else m[1] if m else a.slug
        self.box = jflow_local.Box(real, self.ident)
        self.trust, self.me, self.snap, self.pr_open = {}, None, None, False
        if self.box.local:
            self.snap = snap = self.staged()
            self.nwo, self.public, self.default = snap["nwo"], snap["public"], snap.get("default_branch")
            self.issue, self.pr, raw = snap["issue"], snap["pr"], snap["comments"]
            self.pr = self.pr or (jflow_local.PENDING if self.box.pending_pr() else None)
        else:
            info = self.api("repos/" + (m[1] if m and m.re is URL else "{owner}/{repo}"))
            self.nwo, self.public = info.get("full_name"), info.get("private") is False
            self.default = info.get("default_branch")
            self.issue = int(m[2] if m.re is URL else m[1]) if m else self.find(a.slug)
            raw = []
        step = getattr(a, "step", None)
        if a.cmd in ("record", "note", "pr", "learn", "recall", "usage") and not (self.box.local or getattr(a, "status", False)):
            self.confirm(a)
        self.slug = f"#{self.issue}" if m else a.slug
        if a.cmd in ("show", "learn", "usage") and not (self.issue and (self.box.local or
                                                               self.api(f"repos/{self.nwo}/issues/{self.issue}", missing=True))):
            raise SystemExit(f"no jflow issue for {self.slug} in {self.nwo}")
        if not self.box.local:
            self.pr = self.issue and self.find_pr()
            for number in filter(None, (self.issue, self.pr)) if a.cmd not in ("pr", "sync", "learn", "recall", "usage") else ():
                raw += [c for c in self.api(f"repos/{self.nwo}/issues/{number}/comments?per_page=100")
                        if MARK.match((c.get("body") or "").replace("\r\n", "\n"))
                        and self.trusted((c.get("user") or {}).get("login"))]
        self.raw, events = raw, self.parse_raw_events(raw)
        nopr = (f"no linked pull request: open a draft PR from branch jflow/{self.issue or '<issue>'}"
                f" with Closes #{self.issue or '<issue>'} in its body (jflow.py pr {self.slug} create)")
        # show, note, pr, stage, sync, learn, recall and usage need only the comments: no lock, branch or replay, so a merged
        # run whose commits were pruned still reads, and memory.remember can still post its routing note.
        if a.cmd in COMMENTS_ONLY or a.cmd in ("learn", "recall", "usage"):
            if a.cmd == "note" and not self.pr:
                raise SystemExit(nopr)
            self.events, self.repo, self.run = events, None, None
            return
        specs = [e for e in events if e[2] == "spec"]
        locks = [r.get("spec_sha256") for r in self.records(events) if r.get("step") == "spec"]
        # A spec comment edited, unmarked or deleted after record spec no longer matches the lock.
        if locks and (not specs or digest(specs[-1][5]) != locks[-1]) and step != "spec":
            raise SystemExit(f"the spec comment on #{self.issue} changed after record spec; only jflow spec changes it")
        base = re.search(r"^Base:\s*(\S+)", specs[-1][4], re.M) if specs else None
        base = base[1] if base and SHA.fullmatch(base[1]) else None
        stray = [f for f in (git(real, "diff", "--cached", "--name-only", "--", ".jflow")
                             + "\n" + (git(real, "diff", "--name-only", f"{base}..HEAD", "--", ".jflow") if base else "")).splitlines()
                 if f and f != ".jflow/config.json"]
        if stray:
            raise SystemExit(f"issue and pull request mode keeps no .jflow/ files on the branch: remove {stray[0]}")
        respec = a.cmd in ("validate", "record") and step == "spec"
        coded = base and not respec and any(
            f and (not f.startswith(".jflow/") or f == ".jflow/config.json")
            for f in git(real, "diff", "--name-only", f"{base}..HEAD").splitlines())
        if not self.pr and (coded or a.cmd == "record" and step not in ("spec", "accept")):
            # Code past Base on another branch is a wrong checkout, not a missing pull request.
            want = f"jflow/{self.issue or '<issue>'}"
            on = git(real, "branch", "--show-current")
            if coded and on != want:
                raise SystemExit(f"HEAD is {f'on {on}' if on else 'detached'}, not {want}, and has commits"
                                 f" past Base: check out Base or {want} and rerun; build opens the draft PR")
            raise SystemExit(nopr)
        self.text = None
        if a.cmd in ("validate", "record") and a.file:
            if step not in POSTS:
                raise SystemExit("--file goes with spec, check or accept")
            self.text = Path(a.file).read_text("utf-8")
            n = re.match(r"# check-(\d+) ", self.text)
            events.append(("9", 0, POSTS[step], {"sha": self.head, "n": n[1] if n else "0"}, self.text, self.text))
        elif a.cmd == "record" and step in POSTS:
            raise SystemExit(f"record {step} in issue and pull request mode needs --file")
        if a.cmd == "record" and step == "spec":
            if self.box.local:
                raise SystemExit("record spec needs live GitHub access: run it outside a local worker step")
            if self.pr_open:
                want = f"jflow/{self.issue}"
                on = git(real, "branch", "--show-current")
                if on != want:
                    raise SystemExit(
                        f"HEAD is {f'on {on}' if on else 'detached'}, not {want}: rerun record spec from a checkout on {want}")
            spec_base = re.search(r"^Base:\s*(\S+)", self.text, re.M)
            spec_base = spec_base[1] if spec_base and SHA.fullmatch(spec_base[1]) else None
            if spec_base and self.default and not (self.pr and spec_base == base):
                behind = subprocess.run(
                    ["git", "-C", str(real), "rev-list", "--count",
                     f"{spec_base}..refs/remotes/origin/{self.default}"],
                    capture_output=True, text=True)
                if behind.returncode == 0 and int(behind.stdout.strip() or 0) > 0:
                    ahead = int(behind.stdout.strip())
                    raise SystemExit(
                        f"origin/{self.default} is {ahead} commit{'' if ahead == 1 else 's'} ahead of Base: "
                        f"{spec_base}: pull {self.default}, update Base: to HEAD, and rerun record spec")
            # The comment is stamped with HEAD, and next counts every change after that stamp as the build's.
            # validate refuses a Base this clone does not have.
            at = safety.resolve_commit(self._git_raw, real, spec_base)
            if at and at != self.head and not self.pr:
                raise SystemExit(f"HEAD is {self.head[:12]}, not Base: {at[:12]}: rerun record spec from a checkout at Base")
        self.events = events
        self.repo, self.run = self.replay(events)

    def api(self, path, body=None, missing=False, method=None):
        return api(path, body, cwd=self.real, missing=missing, method=method)

    def write(self, path, body=None, missing=False, method=None):
        """A GitHub write: queued in the outbox in local-only mode, sent now otherwise."""
        if self.box.local:
            self.box.queue({"op": "api", "path": path, "body": body, "missing": missing, "method": method,
                            "nwo": self.nwo, "issue": self.issue})
            return body or {}
        return self.api(path, body, missing=missing, method=method)

    def confirm(self, a):
        if self.public and confirm_public_writes(a, self.real) and not a.confirmed:
            raise SystemExit(f"{self.nwo} is public: ask the human before this GitHub write, then pass --confirmed")

    def staged(self):
        """The snapshot, with the queued comments after the staged ones. sync saves this before it sends any: a retry then
        still sees what an interrupted sync sent. Those are known by time and body, so a note queued again later counts."""
        try:
            snap = self.box.snapshot()
            old, kept = ([c for c in snap["comments"] if (c["id"] >= QUEUED) == k] for k in (False, True))
            new = [c for c in self.box.comments(old) if (c["created_at"], c["body"]) not in [(k["created_at"], k["body"]) for k in kept]]
            if kept and not self.box.items():  # sent in full or discarded: only GitHub knows
                raise KeyError
        except (KeyError, TypeError):
            raise SystemExit(f"no usable snapshot in {self.box.dir}: run jflow.py stage <slug> outside the step first")
        return dict(snap, comments=old + kept + [dict(c, id=QUEUED + len(kept) + i) for i, c in enumerate(new)])

    def dispatch(self, a):
        """note, show, pr, stage or sync."""
        if a.cmd == "sync" and self.box.items():
            with contextlib.suppress(SystemExit):  # a missing or damaged snapshot stays as it is and stops no sync
                text, tmp = json.dumps(self.staged()), self.box.dir / "snapshot.tmp"
                tmp.write_text(text, "utf-8")
                os.replace(tmp, self.box.dir / "snapshot.json")
        if a.cmd in ("pr", "stage", "sync"):
            return getattr(jflow_local, a.cmd)(self, a)
        return getattr(self, a.cmd)(a)

    def trusted(self, login):
        if login and login not in self.trust:
            self.me = self.me or self.api("user").get("login")
            perm = login != self.me and self.api(f"repos/{self.nwo}/collaborators/{login}/permission", missing=True)
            self.trust[login] = login == self.me or (perm or {}).get("permission") in WRITE
        return self.trust.get(login, False)

    def find_pr(self):
        """The pull request from branch jflow/<issue>, in this repo or a fork's that references the issue:
        an open one first, then the newest."""
        head = f"jflow/{self.issue}"
        found = self.api(f"repos/{self.nwo}/pulls?state=all&per_page=100&head={self.nwo.split('/')[0]}:{head}")
        if not any(p.get("state") == "open" for p in found):
            for e in self.api(f"repos/{self.nwo}/issues/{self.issue}/timeline?per_page=100"):
                source = (e.get("source") or {}).get("issue") or {}
                if e.get("event") == "cross-referenced" and "pull_request" in source and \
                        (source.get("repository") or {}).get("full_name", self.nwo) == self.nwo:
                    pr = self.api(f"repos/{self.nwo}/pulls/{source['number']}")
                    found += [pr] if (pr.get("head") or {}).get("ref") == head else []
        best = max(found, key=lambda p: (p.get("state") == "open", p["number"])) if found else None
        self.pr_open = bool(best and best.get("state") == "open")
        return best["number"] if best else None

    def find(self, slug):
        """The issue titled 'jflow: <slug>', or None."""
        return min((i["number"] for i in self.api(f"repos/{self.nwo}/issues?state=all&per_page=100")
                    if i.get("title") == f"jflow: {slug}" and "pull_request" not in i), default=None)

    def parse_raw_events(self, raw_comments):
        events = []
        for c in raw_comments:
            body = (c.get("body") or "").replace("\r\n", "\n")
            mark = MARK.match(body)
            if not mark:
                continue
            attrs = dict(x.split("=", 1) for x in mark[2].split())
            events.append((c["created_at"], c["id"], mark[1], attrs, body[mark.end():], body))
        events.sort(key=lambda e: e[:2])
        return events

    def current_events(self, queued_items=()):
        """All trusted events currently on GitHub (or staged snapshot + outbox in local mode) plus optional queued_items."""
        if self.box.local:
            return list(self.events)
        raw = []
        for number in filter(None, (self.issue, self.pr)):
            raw += [c for c in self.api(f"repos/{self.nwo}/issues/{number}/comments?per_page=100")
                    if MARK.match((c.get("body") or "").replace("\r\n", "\n"))
                    and self.trusted((c.get("user") or {}).get("login"))]
        floor = max((c["created_at"] for c in raw), default="")
        for i, it in enumerate(queued_items):
            if it.get("op") == "api" and str(it.get("path", "")).endswith("/comments"):
                b = (it.get("body") or {}).get("body") or ""
                if MARK.match(b.replace("\r\n", "\n")):
                    raw.append({"created_at": max(it.get("at", ""), floor), "id": QUEUED + i, "body": b})
        return self.parse_raw_events(raw)

    @staticmethod
    def _git_raw(repo, *args, check=True):
        p = subprocess.run(["git", "-C", str(repo), *args], check=check, capture_output=True, text=True)
        return p.stdout.strip() if check else p

    def published_head(self):
        """Return (published_sha, source_known) for the PR or remote jflow/<issue> head."""
        if self.box.local:
            pub = (self.snap or {}).get("pr_head_sha")
            return pub, (self.snap or {}).get("pr_head_known", pub is not None)
        pr_sha = None
        if self.pr:
            pr_info = self.api(f"repos/{self.nwo}/pulls/{self.pr}", missing=True) or {}
            pr_sha = (pr_info.get("head") or {}).get("sha")
        has_origin = self._git_raw(self.real, "remote", "get-url", "origin", check=False).returncode == 0
        remote_sha = (jflow_local.remote_ref_sha(self.real, "origin", f"refs/heads/jflow/{self.issue}")
                      if has_origin and self.issue else None)
        if pr_sha:
            return pr_sha, True
        if has_origin:
            return remote_sha, True
        return None, False

    def effective_published_head(self):
        """Published head for exact_head replay/next, honoring queued pushes in local mode."""
        if not self.done_policy.get("exact_head"):
            return None, False
        if not hasattr(self, "_eff_pub"):
            pub_sha, pub_known = self.published_head()
            if self.box.local and any(
                    it.get("op") == "pr" and it.get("do") in ("push", "create", "ready")
                    and it.get("sha") == self.head for it in self.box.items()):
                pub_sha, pub_known = self.head, True
            self._eff_pub = (pub_sha, pub_known)
        return self._eff_pub

    def verify_done_proof(self, head_sha=None, *, check_dirty=True, queued_items=(),
                          require_published=False, published_sha=None, published_known=None):
        """Verify candidate commit (and working tree) against the latest applicable clean receipt."""
        if published_known is None:
            published_sha, published_known = self.published_head()
        events = self.current_events(queued_items=queued_items)
        return safety.verify_done_proof_events(
            self._git_raw, self.real, events, head_sha or self.head, self.done_policy,
            check_dirty=check_dirty, pr_mode=True,
            published_sha=published_sha, published_known=published_known,
            require_published=require_published,
            ident=self.ident, slug=self.slug, config=self.config_path)

    @staticmethod
    def records(events):
        out = []
        for e in (e for e in events if e[2] == "record"):
            try:
                r = json.loads(re.search(r"```json\n(.*?)\n```", e[4], re.S)[1])
            except (TypeError, ValueError):
                raise SystemExit(f"jflow record comment {e[1]} holds no JSON record")
            # Re-recording replaces the check's line.
            out = [x for x in out if not (r.get("step") == "check" == x.get("step") and x.get("n") == r.get("n"))] + [r]
        return out

    def replay(self, events):
        tmp = Path(tempfile.mkdtemp(prefix="jflow-gh-"))
        atexit.register(shutil.rmtree, tmp, True)
        git(tmp, "init", "-q")
        objects = Path(git(self.real, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "objects"
        (tmp / ".git/objects/info/alternates").write_text(f"{objects}\n", "utf-8")
        spec, accepted, notes, receipts, files, parent, checked, done = None, [], [], {}, {}, None, None, False
        now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        last_spec = max((i for i, e in enumerate(events) if e[2] == "spec"), default=-1)
        for i, (at, _, kind, attrs, body, _) in enumerate(events):
            if kind == "spec":
                spec = body
            elif kind == "accepted":
                accepted += [l for l in body.splitlines() if l.startswith("- ")]
            elif kind == "notes":
                notes.append(body.rstrip("\n") + "\n")
            elif kind == "receipt":
                receipts[attrs.get("n", "0")], checked = body, spec
            records = self.records(events[:i + 1])
            # Only an authoritative done after the newest spec whose commit and HEAD pass candidate-tree proof
            # validation counts: a stale queued or posted done record never suppresses a recheck.
            if not done and i > last_spec and kind == "record" and records[-1].get("step") == "done":
                done_sha = records[-1].get("sha") or attrs.get("sha")
                pub_sha, pub_known = self.effective_published_head()
                req_pub = bool(self.done_policy.get("exact_head"))
                ok_d, _, _ = safety.verify_done_proof_events(
                    self._git_raw, self.real, events[:i], done_sha, self.done_policy, check_dirty=False, pr_mode=True,
                    published_sha=pub_sha, published_known=pub_known, require_published=req_pub,
                    ident=self.ident, slug=self.slug, config=self.config_path)
                ok_h, _, _ = (safety.verify_done_proof_events(
                    self._git_raw, self.real, events[:i], self.head, self.done_policy, check_dirty=False, pr_mode=True,
                    published_sha=pub_sha, published_known=pub_known, require_published=req_pub,
                    ident=self.ident, slug=self.slug, config=self.config_path)
                    if ok_d else (False, None, None))
                done = bool(ok_d and ok_h)
            if spec is not None:
                text = spec.rstrip("\n") + "\n" + ("\n## Accepted\n" + "\n".join(accepted) + "\n") * bool(accepted)
                files["spec.md"] = re.sub(r"^Status: ready", "Status: done", text, flags=re.M) if done else text
            files.update({"notes.md": "".join(notes), "run.jsonl": "".join(json.dumps(r) + "\n" for r in records),
                          **{f"receipts/check-{n}.md": t for n, t in receipts.items()}})
            if not SHA.fullmatch(attrs.get("sha", "")):
                raise SystemExit(f"jflow comment {events[i][1]} has no commit sha in its marker")
            parent = self.commit(tmp, attrs["sha"], files, parent, now if at == "9" else at)
        # A spec changed after the newest receipt needs every row again: a stand-in file outside
        # .jflow/ makes jflow.py see a change since that check, until the next receipt.
        extra = {".jflow-spec-changed": "the spec changed after the newest check\n"} if receipts and spec != checked else {}
        git(tmp, "update-ref", "HEAD", self.commit(tmp, self.head, files, parent, now, extra))
        run = tmp / ".jflow" / self.slug
        for name, text in files.items():
            (run / name).parent.mkdir(parents=True, exist_ok=True)
            (run / name).write_text(text, "utf-8")
        if (self.real / "PRODUCT.md").exists():
            shutil.copy(self.real / "PRODUCT.md", tmp / "PRODUCT.md")
        return tmp, run

    def commit(self, tmp, sha, files, parent, at, extra=None):
        env = dict(os.environ, GIT_INDEX_FILE=str(tmp / ".git/jflow-index"), GIT_AUTHOR_NAME="jflow",
                   GIT_AUTHOR_EMAIL="jflow@localhost", GIT_COMMITTER_NAME="jflow",
                   GIT_COMMITTER_EMAIL="jflow@localhost", GIT_AUTHOR_DATE=at, GIT_COMMITTER_DATE=at)
        try:
            git(tmp, "read-tree", sha, env=env)
        except subprocess.CalledProcessError:
            raise SystemExit(f"unknown commit {sha} in a jflow comment: fetch the run branch first")
        paths = dict({f".jflow/{self.slug}/{n}": t for n, t in files.items()}, **(extra or {}))
        index = "".join(f"100644 {git(tmp, 'hash-object', '-w', '--stdin', input=t)}\t{n}\n" for n, t in paths.items())
        git(tmp, "update-index", "--add", "--index-info", input=index, env=env)
        tree = git(tmp, "write-tree", env=env)
        return git(tmp, "commit-tree", "--no-gpg-sign", tree, *(["-p", parent] if parent else []), "-m", "jflow", env=env)

    def comment(self, number, kind, body, **attrs):
        attrs = "".join(f" {k}={v}" for k, v in dict(attrs, sha=self.head).items())
        return self.write(f"repos/{self.nwo}/issues/{number}/comments", {"body": f"<!-- jflow:{kind} v1{attrs} -->\n{body}"})

    def post(self, step, entry):
        """Post the step's spec, receipt or Accepted lines, then its record."""
        entry["sha"] = self.head
        if step == "spec" and self.box.local:
            raise SystemExit("record spec needs live GitHub access: run it outside a local worker step")
        if step == "spec" and not self.issue:
            if self.box.local:
                raise SystemExit(f"no issue for {self.slug}: record spec once without JFLOW_GH_LOCAL to open it")
            self.issue = self.api(f"repos/{self.nwo}/issues", {
                "title": f"jflow: {self.slug}",
                "body": f"jflow run `{self.slug}`: the spec and its Accepted lines are in the comments."})["number"]
        if step in POSTS:
            extra = {"n": entry["n"]} if step == "check" else {"slug": self.slug} if step == "spec" and \
                not self.slug.startswith("#") else {}
            posted = self.comment(self.pr if step == "check" else self.issue, POSTS[step], self.text, **extra)
            if step == "spec":
                entry["spec_sha256"] = digest(posted.get("body", ""))
        self.comment(self.issue if step in ("spec", "accept") else self.pr, "record",
                     "```json\n" + json.dumps(entry) + "\n```")
        if step == "spec":
            self.write(f"repos/{self.nwo}/issues/{self.issue}/labels", {"labels": ["ready-for-agent"]}, missing=True)
            self.write(f"repos/{self.nwo}/issues/{self.issue}/labels/next", missing=True, method="DELETE")

    def learn(self, entry):
        """A learning record: on the pull request, or on the issue before one exists."""
        self.comment(self.pr or self.issue, "record", "```json\n" + json.dumps(entry) + "\n```")

    def assignee(self):
        """The issue's first assignee login, or None: from the snapshot in local-only mode."""
        if self.box.local:
            return self.box.snapshot().get("assignee")
        issue = self.api(f"repos/{self.nwo}/issues/{self.issue}", missing=True) or {}
        return ((issue.get("assignees") or [{}])[0] or {}).get("login")

    def note(self, a):
        text = Path(a.file).read_text("utf-8")
        if self.box.local:
            err = safety.validate_local_note(text)
            if err:
                raise SystemExit(err)
        self.comment(self.pr, "notes", text)
        print(f"{'queued' if self.box.local else 'posted'} a jflow note for {self.slug}")

    def show(self, a):
        """The run's trusted comments as the .jflow/ files they stand for, in posting order."""
        ev, receipts = self.events, {}
        for e in ev:
            if e[2] == "receipt":
                receipts[f"receipts/check-{e[3].get('n', '0')}.md"] = e[4]
        accepted = [l for e in ev if e[2] == "accepted" for l in e[4].splitlines() if l.startswith("- ")]
        spec = ([e[4].rstrip("\n") for e in ev if e[2] == "spec"] or ["(no spec comment)"])[-1]
        if a.spec:  # check reads the answer key before any builder note or receipt
            return print(spec + "\n\n## Accepted\n" * bool(accepted) + "\n".join(accepted))
        print(f"jflow {self.slug}: issue #{self.issue}, " + (f"PR #{self.pr}" if self.pr else "no pull request"))
        files = {"spec.md": spec + "\n\n## Accepted\n" * bool(accepted) + "\n".join(accepted),
                 "notes.md": "\n".join(e[4].rstrip("\n") for e in ev if e[2] == "notes"), **receipts,
                 "run.jsonl": "\n".join(json.dumps(r) for r in self.records(ev))}
        for name, text in files.items():
            print(f"\n==> {name} <==\n{text.rstrip()}")

    def tidy(self, n):
        """Point a next decision at comments instead of files."""
        pr = "the queued pull request" if self.pr == jflow_local.PENDING else f"PR #{self.pr}"
        for k in ("command", "blocker", "why"):
            if n[k]:
                n[k] = re.sub(r"\.jflow/\S+/receipts/(check-\d+)\.md", rf"the \1 receipt comment on {pr}",
                              n[k]).replace("notes.md", f"the jflow notes on {pr}").replace("spec.md", "the spec")
        return n
