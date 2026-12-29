#!/usr/bin/env python3
"""Private lessons for a repo whose owner restricts its memory. Usage: private_memory.py [--repo DIR] COMMAND -h.

The marker jskills.restrictedMemory in the shared local Git config says a clone is restricted. Its
policy and lessons live in jskills-private/ under the common Git directory: every worktree shares
them, and Git never tracks them. References: ../references/restricted.md. Standard library, Python 3.9+.
"""
import argparse
import fcntl
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import unicodedata
from contextlib import contextmanager
from pathlib import Path

KEY, STORE, FOLDER = "jskills.restrictedMemory", "jskills-private", "memory-proposals"
TEXT = ("applies", "cause", "fix")
# Variables that point git at another repo or config than the one --repo names.
GIT_LOCAL = {"GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX", "GIT_CONFIG",
             "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT", "GIT_OBJECT_DIRECTORY"}
SECRETS = re.compile(
    r"(?<![\w-])(?:sk-ant-|sk-(?=[\w-]*\d)[\w-]{20,}|gh[pousr]_|github_pat_|glpat-|xox[a-z]-|AKIA|ASIA|AIza|eyJ[\w-]{10,}\.)"
    r"|(?<![\w+/=])(?=[\d_+/=]*[A-Za-z])[A-Za-z0-9_+/=]{40,}|-----BEGIN [A-Z ]*PRIVATE KEY|://[^\s/@]+:[^\s/@]+@"
    r"|(?i:password|passwd|secret|token|api[_-]?key)[\"']?\s*(?:=\s*|:\s*(?=\S*\d))[\"']?[^\s\"']{6,}")


class Stop(Exception):
    """A refusal. Its message never holds lesson text, a private term or a match."""


def need(ok, message):
    if not ok:
        raise Stop(message)


def git(cwd, *args, codes=(0,)):
    env = {k: v for k, v in os.environ.items() if k not in GIT_LOCAL}
    p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, env=env)
    need(p.returncode in codes, f"git {args[0]} failed")
    return os.fsdecode(p.stdout)


def lines(text):
    return [l for l in text.splitlines() if l]


# Where the state lives, and whether it is sound

def common_dir(repo):
    return Path(os.path.realpath(Path(os.path.abspath(repo)) / git(repo, "rev-parse", "--git-common-dir").rstrip("\n")))


def exists(path):
    try:
        os.lstat(path)
    except FileNotFoundError:
        return False
    return True  # any other OSError reaches main and stops the command


def enrolled(common):
    """True when marker and store are both there, False when both are confirmed absent, else Stop."""
    config = common / "config"
    config.open("rb").close()
    values = git(common, "config", "--file", str(config), "--no-includes", "--get-all", KEY, codes=(0, 1)).split("\n")[:-1]
    store = exists(common / STORE)
    if not values and not store:
        return False
    need(values == ["true"], f"the restriction marker {KEY} is missing, repeated or not `true`")
    need(store, "the private store is missing")
    return True


def owned(info, what):
    need(info.st_uid == os.geteuid() and not info.st_mode & 0o077, f"{what} is not owner-only")


def read(store, name):
    fd = os.open(store / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with open(fd, "rb") as f:
        info = os.fstat(fd)
        need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, f"{name} is not an ordinary file")
        owned(info, name)
        raw = f.read()
    return parse(raw, name)


def parse(raw, name):
    def pairs(items):
        need(len({k for k, _ in items}) == len(items), f"{name} repeats a key")
        return dict(items)

    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs)
    except (ValueError, RecursionError):
        raise Stop(f"{name} is not valid JSON") from None


def is_line(v):
    return isinstance(v, str) and bool(v.strip()) and v.splitlines() == [v]


def shape(v, keys):
    return isinstance(v, dict) and set(v) == set(keys)


def check_policy(p):
    need(shape(p, ("v", "private_terms", "target")) and type(p["v"]) is int and p["v"] == 1,
         "policy.json needs exactly v: 1, private_terms and target")
    need(isinstance(p["private_terms"], list) and all(is_line(t) and words(t) for t in p["private_terms"]),
         "policy.json private_terms must be a list of one-line terms with a letter or digit")
    t = p["target"]
    need(t is None or shape(t, ("checkout", "origin")) and all(map(is_line, t.values())) and os.path.isabs(t["checkout"]),
         "policy.json target must be null or one {checkout: absolute path, origin: URL}")
    return p


def check_state(s):
    def version(v):
        return shape(v, TEXT) and all(isinstance(x, str) for x in v.values()) and v["fix"].strip()

    def lesson(l):
        return (shape(l, ("id", "claims", "evidence", "versions", "active")) and is_line(l["id"])
                and all(isinstance(l[k], list) and l[k] and all(map(is_line, l[k])) for k in ("claims", "evidence"))
                and isinstance(l["versions"], list) and l["versions"] and all(map(version, l["versions"]))
                and (l["active"] is None or type(l["active"]) is int and 1 <= l["active"] <= len(l["versions"])))

    ok = shape(s, ("v", "lessons", "draft")) and type(s["v"]) is int and s["v"] == 1 and isinstance(s["lessons"], list)
    ok = ok and all(map(lesson, s["lessons"])) and len({l["id"] for l in s["lessons"]}) == len(s["lessons"])
    d = ok and s["draft"]
    ok = ok and (d is None or shape(d, ("lesson", "version", "name", "body")) and type(d["version"]) is int
                 and all(isinstance(d[k], str) for k in ("lesson", "name", "body"))
                 and any(l["id"] == d["lesson"] and 0 <= d["version"] <= len(l["versions"]) for l in s["lessons"]))
    need(ok, "lessons.json has an unknown shape")
    return s


def load(common):
    """The live policy and lessons, or Stop: nothing is guessed and there is no second place to look."""
    need(enrolled(common), "this repo is not restricted")
    store = common / STORE
    info = os.lstat(store)
    need(stat.S_ISDIR(info.st_mode), "the private store is not an ordinary folder")
    owned(info, "the private store")
    return check_policy(read(store, "policy.json")), check_state(read(store, "lessons.json"))


def fresh(path, data, mode=0o600):
    """A new file with these bytes on disk. An old one is unlinked, never truncated: it may be a hard
    link to a published proposal."""
    path.unlink(missing_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with open(fd, "wb") as f:
        f.write(data)
        os.fchmod(fd, mode)
        f.flush()
        os.fsync(fd)


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def save(store, name, value):
    tmp = store / (name + ".tmp")
    fresh(tmp, (json.dumps(value, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    os.replace(tmp, store / name)
    sync_dir(store)


@contextmanager
def locked(common):
    """One writer at a time across worktrees. Yields the state read under the lock."""
    load(common)  # refuse before creating the lock file
    fd = os.open(common / STORE / "lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield load(common)
    finally:
        os.close(fd)


# Lessons

def same(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def find(state, key):
    lesson = next((l for l in state["lessons"] if l["id"] == key), None)
    need(lesson, "no lesson has that id")
    return lesson


def add(old, new):
    old.extend(x for x in new if x not in old)


def merge(state, keep, dup):
    """Fold dup into keep and return True, or leave both when each has its own active text."""
    if dup["active"]:
        if keep["active"] and keep["versions"][keep["active"] - 1] != dup["versions"][dup["active"] - 1]:
            return False
        if not keep["active"]:
            keep, dup = dup, keep  # the owner activated that claim and version number: both stay as they are
    for k in ("claims", "evidence", "versions"):
        add(keep[k], dup[k])
    d = state["draft"]
    if d and d["lesson"] == dup["id"]:  # the draft follows its text; 0 keeps an outdated draft outdated
        current = d["version"] == len(dup["versions"])
        d.update(lesson=keep["id"], version=keep["versions"].index(dup["versions"][-1]) + 1 if current else 0)
    state["lessons"].remove(dup)
    return True


# What may leave the store

def words(text):
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold())


def has_term(text, term):
    """A configured term, whatever separates its words, even inside a longer word when it has 4 letters or more."""
    parts = words(term)
    edge = "" if len("".join(parts)) >= 4 else r"[^\W_]"
    return re.search((edge and f"(?<!{edge})") + r"[\W_]*".join(map(re.escape, parts)) + (edge and f"(?!{edge})"), text)


def urls(cwd, name):
    return lines(git(cwd, "config", "--get-all", f"remote.{name}.url", codes=(0, 1)))


def url_parts(url):
    return [p for p in re.split(r"[/:]", re.sub(r"\.git/*$", "", url.rstrip("/"))) if p]


def tracked(cwd):
    """Every tracked file, and every folder path of two words or more: `src` alone is an ordinary word."""
    top = git(cwd, "rev-parse", "--show-toplevel").rstrip("\n")
    files = {f for f in git(top, "ls-files", "-z").split("\0") if f}
    return files | {str(d) for f in files for d in Path(f).parents if len(words(str(d))) > 1}


def source_names(common, repo, target):
    """The source's checkout, worktree and remote names, and its paths that the target does not have too."""
    trees = [Path(l[9:]) for l in lines(git(repo, "worktree", "list", "--porcelain")) if l.startswith("worktree ")]
    names = {str(common), *map(str, trees)}
    names |= {str(p) for p in [Path.home()] if len(words(str(p))) > 1}  # /root would refuse the word root
    names |= {n for n in (re.sub(r"\.git$", "", t.name) for t in trees)
              if re.search(r"[^\W\d_]", n) and n not in ("main", "master")}
    shared = set(url_parts(target["origin"]))
    for remote in lines(git(repo, "remote")):
        for url in urls(repo, remote):
            parts = url_parts(url)[-2:]
            names |= {url, "/".join(parts), *parts[-1:]} | (set(parts) - shared)
    return {n for n in names | (tracked(repo) - tracked(target["checkout"])) if words(n)}


def refuse_private(policy, names, draft):
    for field, text in (("file name", draft["name"]), ("text", draft["body"])):
        plain = unicodedata.normalize("NFKC", text)
        split = re.sub(r"(?<=[a-z\d])(?=[A-Z])", " ", plain)  # AcmePayrollApp holds the name acme-payroll
        both = plain + "\n" + split
        need(not any(has_term(both.casefold(), t) for t in policy["private_terms"]),
             f"redaction: the {field} holds a private term")
        said = f" {' '.join(words(both))} "
        need(not any(f" {sep.join(words(n))} " in said for n in names for sep in (" ", "")),
             f"redaction: the {field} holds a source name or path")
        need(not SECRETS.search(plain), f"redaction: the {field} holds a secret-like value")


def resolve(common, policy):
    """The one permitted clone as it is now, or Stop."""
    t = policy["target"]
    need(t, "private only: the policy permits no shared clone")
    path = os.path.realpath(t["checkout"])
    need(os.path.isdir(path) and os.path.realpath(git(path, "rev-parse", "--show-toplevel").rstrip("\n")) == path,
         "the target is not the top of a Git checkout")
    need(common_dir(path) != common, "the target is the restricted repo itself")
    need(urls(path, "origin") == [t["origin"]], "the target's origin does not match the policy")
    branch = git(path, "symbolic-ref", "-q", "--short", "HEAD", codes=(0, 1)).strip()
    return {"checkout": path, "origin": t["origin"], "branch": branch or "(detached)"}


def outgoing(common, repo, policy, state):
    """Every check on the staged draft against live state, at staging, at preview and right before the
    write. Returns the draft and the resolved target."""
    draft = state["draft"]
    need(draft, "nothing is staged")
    lesson = find(state, draft["lesson"])
    need(draft["version"] == len(lesson["versions"]), "the lesson changed since staging: stage again")
    target = resolve(common, policy)
    refuse_private(policy, source_names(common, repo, target), draft)
    need(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", draft["name"]), "the file name must be lowercase letters, digits and hyphens")
    bad = {unicodedata.category(c) for c in draft["body"] if c not in "\n\t"} & {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}
    need(draft["body"].strip() and not bad, "the text is empty or holds invisible or control characters")
    return draft, target


def relative(draft):
    return f"{FOLDER}/{draft['name']}.proposal.md"


def open_folder(top, create):
    """The proposals folder inside an open checkout, never through a link; None when absent."""
    made = False
    try:
        if create:
            try:
                os.mkdir(FOLDER, 0o755, dir_fd=top)
                made = True
            except FileExistsError:
                pass
        fd = os.open(FOLDER, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=top)
    except FileNotFoundError:
        return None, made
    except OSError:
        raise Stop(f"unsafe target: {FOLDER} is a link or not a folder") from None
    return fd, made


def place(store, target, draft, write):
    """Refuse an unsafe or taken path; with write, link the finished file into it in one step."""
    top = os.open(target["checkout"], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    folder, made, done = None, False, False
    name = os.path.basename(relative(draft))
    try:
        folder, made = open_folder(top, write)
        if folder is None:
            return
        held = os.listdir(folder)
        need(".git" not in held, f"unsafe target: {FOLDER} is another Git repo")
        need(name not in held, "unsafe target: that file already exists")
        if write:
            tmp = store / "outgoing.tmp"
            fresh(tmp, draft["body"].encode("utf-8"), 0o644)
            try:
                os.link(tmp, name, dst_dir_fd=folder)
                done = True
            except FileExistsError:
                raise Stop("unsafe target: that file already exists") from None
            except OSError:
                raise Stop("cannot link into the target: it must be writable and on the store's filesystem") from None
            finally:
                tmp.unlink()
            os.fsync(folder)
    finally:
        if folder is not None:
            os.close(folder)
        if made and not done:
            os.rmdir(FOLDER, dir_fd=top)
        os.close(top)


def confirm(action):
    """The owner types a code printed only now, so no earlier, piped or stored answer counts."""
    code = secrets.token_hex(3)
    try:
        answer = input(f"\nType {code} to {action}. Anything else cancels: ")
    except (EOFError, KeyboardInterrupt):
        raise Stop("cancelled: nothing changed") from None
    need(answer.strip() == code, "rejected: nothing changed")


def attended():
    need(sys.stdin.isatty() and sys.stdout.isatty(), "this needs the owner at a terminal")


# Commands

def status(a, common):
    if enrolled(common):
        load(common)
        print("restricted")
    else:
        print("standalone")


def enroll(a, common):
    need(not enrolled(common), "already restricted: edit policy.json in the private store")
    policy = check_policy(parse(sys.stdin.buffer.read(), "the policy"))
    store = common / STORE
    store.mkdir(mode=0o700)
    save(store, "policy.json", policy)
    save(store, "lessons.json", {"v": 1, "lessons": [], "draft": None})
    # Last, so a stop before this line leaves a store without a marker, which every command refuses.
    git(common, "config", "--file", str(common / "config"), KEY, "true")
    load(common)
    print(f"restricted: every worktree now follows {store / 'policy.json'}")


def capture(a, common):
    given = parse(sys.stdin.buffer.read(), "the lesson")
    need(isinstance(given, dict) and {"lesson", "evidence", "fix"} <= set(given) <= {"lesson", "evidence", *TEXT}
         and is_line(given["lesson"]) and is_line(given["evidence"])
         and all(isinstance(given.get(k, ""), str) for k in TEXT) and given["fix"].strip(),
         "the lesson needs one-line lesson and evidence, a fix, and optionally applies and cause")
    version = {k: given.get(k, "").strip() for k in TEXT}
    with locked(common) as (_, state):
        claim = given["lesson"].strip()
        lesson = next((l for l in state["lessons"] if same(claim) in map(same, l["claims"])), None)
        if not lesson:
            lesson = {"id": secrets.token_hex(4), "claims": [claim], "evidence": [], "versions": [], "active": None}
            state["lessons"].append(lesson)
        before = json.dumps(lesson)
        add(lesson["evidence"], [given["evidence"].strip()])
        add(lesson["versions"], [version])
        if json.dumps(lesson) != before:
            save(common / STORE, "lessons.json", state)
    print(f"saved privately: {lesson['id']}")


def show(lesson, n):
    print(f"\n## {lesson['claims'][0]}\nid {lesson['id']} · version {n}"
          + "".join(f"\n{k}: {v}" for k, v in lesson["versions"][n - 1].items() if v))


def listing(a, common):
    _, state = load(common)
    for l in state["lessons"]:
        print(f"\n# {l['id']} · {' / '.join(l['claims'])}\nevidence: {' · '.join(l['evidence'])}")
        for n, v in enumerate(l["versions"], 1):
            label = "active" if n == l["active"] else "pending" if n > (l["active"] or 0) else "replaced"
            print(f"version {n} · {label}" + "".join(f"\n  {k}: {x}" for k, x in v.items() if x))
    if state["draft"]:
        print(f"\nstaged for review: {relative(state['draft'])}, from {state['draft']['lesson']}")


def recall(a, common):
    _, state = load(common)
    for l in state["lessons"]:
        if l["active"]:
            show(l, l["active"])


def activate(a, common):
    attended()
    _, state = load(common)
    lesson = find(state, a.id)
    need(1 <= a.version <= len(lesson["versions"]), "no such version")
    seen = lesson["claims"][0], lesson["versions"][a.version - 1]
    show(lesson, a.version)
    confirm("reuse this version in local sessions")
    with locked(common) as (_, state):
        lesson = find(state, a.id)
        need(seen == (lesson["claims"][0], *lesson["versions"][a.version - 1:a.version]), "the lesson changed: look again")
        lesson["active"] = a.version
        save(common / STORE, "lessons.json", state)
    print("active for local reuse; nothing may leave this clone")


def compact(a, common):
    with locked(common) as (_, state):
        before, kept = len(state["lessons"]), 0
        for one, two in a.same:
            need(one != two, "--same needs two different ids")
            kept += not merge(state, find(state, one), find(state, two))
        i = 0
        while i < len(state["lessons"]):
            one = state["lessons"][i]
            dup = next((l for l in state["lessons"][i + 1:] if set(map(same, one["claims"])) & set(map(same, l["claims"]))
                        and merge(state, one, l)), None)
            i += dup is None  # a merge may widen the claims: look again
        if len(state["lessons"]) != before:
            save(common / STORE, "lessons.json", state)
    print(f"compacted privately: {before} → {len(state['lessons'])} lessons")
    if kept:
        print(f"{kept} named pairs kept apart: each side has its own active version")


def stage(a, common):
    body = sys.stdin.buffer.read()
    try:
        body = body.decode("utf-8").strip("\n") + "\n"
    except UnicodeError:
        raise Stop("the text is not UTF-8") from None
    with locked(common) as (policy, state):
        lesson = find(state, a.lesson)
        state["draft"] = {"lesson": a.lesson, "version": len(lesson["versions"]), "name": a.name, "body": body}
        outgoing(common, a.repo, policy, state)
        save(common / STORE, "lessons.json", state)
    print("staged privately: the owner runs `review` in a terminal")


def review(a, common):
    attended()
    draft, target = outgoing(common, a.repo, *load(common))
    place(common / STORE, target, draft, write=False)
    data, edge = draft["body"].encode("utf-8"), secrets.token_hex(3)  # the text cannot fake this edge
    print(f"Checkout: {target['checkout']}\nBranch:   {target['branch']}\nOrigin:   {target['origin']}\n"
          f"File:     {relative(draft)}\nText:     {len(data)} bytes\n\n--- begin {edge} ---")
    sys.stdout.flush()
    sys.stdout.buffer.write(data)
    print(f"--- end {edge} ---")
    confirm("write exactly this file there")
    with locked(common) as (policy, state):
        now = state["draft"]
        need(now, "nothing is staged any more: review again")
        need(now["body"] == draft["body"], "mismatch: the text changed after the preview")
        need(now["name"] == draft["name"], "mismatch: the file name changed after the preview")
        now, there = outgoing(common, a.repo, policy, state)
        need(now == draft, "mismatch: the draft changed after the preview")
        for k in target:
            need(there[k] == target[k], f"mismatch: the target {k} changed after the preview")
        place(common / STORE, target, draft, write=True)
        state["draft"] = None
        save(common / STORE, "lessons.json", state)
    print(f"written: {relative(draft)}. It is not committed, pushed or installed")


class Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse would echo the argument, which may be private
        print(f"private_memory: bad arguments. {self.format_usage().strip()}", file=sys.stderr)
        raise SystemExit(2)


def main():
    ap = Parser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", default=".", help="any folder of the source repo")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, run, text in (
            ("status", status, "print standalone or restricted; any other outcome exits 1"),
            ("enroll", enroll, "owner: restrict this clone with the policy JSON on stdin"),
            ("capture", capture, "save the lesson JSON on stdin"),
            ("list", listing, "every lesson, version and its state"),
            ("recall", recall, "only the versions the owner activated"),
            ("activate", activate, "owner, at a terminal: allow local reuse of one version"),
            ("compact", compact, "merge duplicate lessons"),
            ("stage", stage, "hold the sanitized proposal on stdin for review"),
            ("review", review, "owner, at a terminal: preview, decide and write the staged proposal")):
        p = sub.add_parser(name, help=text)
        p.set_defaults(run=run)
        if name == "activate":
            p.add_argument("id")
            p.add_argument("version", type=int)
        if name == "compact":
            p.add_argument("--same", nargs=2, action="append", default=[], metavar="ID", help="two lessons that teach the same")
        if name == "stage":
            p.add_argument("--lesson", required=True, metavar="ID")
            p.add_argument("--name", required=True, help=f"becomes {FOLDER}/NAME.proposal.md")
    a = ap.parse_args()
    try:
        a.run(a, common_dir(a.repo))
    except Stop as e:
        print(f"private_memory: {e}", file=sys.stderr)
        return 1
    except (OSError, UnicodeError) as e:  # str(e) may name a private path
        print(f"private_memory: cannot use the private state safely ({type(e).__name__})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
