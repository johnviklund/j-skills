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

KEY, STORE, FOLDER, SUFFIX = "jskills.restrictedMemory", "jskills-private", "memory-proposals", ".proposal.md"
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
    # realpath first, as Git does: abspath would drop `link/..` before following the link
    return Path(os.path.realpath(Path(os.path.realpath(repo)) / git(repo, "rev-parse", "--git-common-dir").rstrip("\n")))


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


def check_place(common):
    """Stop when a worktree holds the Git directory as ordinary files. Git itself skips anything under a `.git` name."""
    top = git(common, "--git-dir=.", "config", "--get", "core.worktree", codes=(0, 1)).rstrip("\n")
    top = top and os.path.realpath(common / top)
    for p in (common, *common.parents):
        if p.name == ".git":
            return
        inside = p != common and exists(p / ".git") and git(p, "rev-parse", "--is-inside-work-tree") == "true\n"
        need(not inside and str(p) != top, "the Git directory lies in a worktree, where Git can track or remove the store")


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
        return (shape(v, (*TEXT, "evidence")) and all(isinstance(v[k], str) for k in TEXT) and v["fix"].strip()
                and some_lines(v["evidence"]))

    def some_lines(v):
        return isinstance(v, list) and v and all(map(is_line, v))

    def lesson(l):
        return (shape(l, ("id", "claims", "versions", "active")) and is_line(l["id"]) and some_lines(l["claims"])
                and isinstance(l["versions"], list) and l["versions"] and all(map(version, l["versions"]))
                and (l["active"] is None or type(l["active"]) is int and 1 <= l["active"] <= len(l["versions"])))

    ok = shape(s, ("v", "lessons", "draft", "trees", "files")) and type(s["v"]) is int and s["v"] == 1
    ok = ok and all(isinstance(s[k], list) for k in ("lessons", "trees", "files"))
    ok = ok and all(isinstance(x, str) for x in s["trees"] + s["files"])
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
    check_place(common)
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


def bare(version):
    return {k: version[k] for k in TEXT}


def put(lesson, new, start):
    """Save the evidence of a fix on the version that holds it, looking from number `start` on, or as a new last
    version. Evidence already saved for that same fix changes nothing. Returns where to look for the next one."""
    held = [e for v in lesson["versions"] if bare(v) == bare(new) for e in v["evidence"]]
    left = [e for e in new["evidence"] if e not in held]
    if not left:
        return start
    n = next((n for n, v in enumerate(lesson["versions"], 1) if n >= start and bare(v) == bare(new)), None)
    if n:
        lesson["versions"][n - 1]["evidence"] += left
        return n
    lesson["versions"].append({**bare(new), "evidence": left})
    return len(lesson["versions"])


def merge(state, keep, dup):
    """Fold dup into keep and return True, or leave both when each has its own active text."""
    if dup["active"]:
        if keep["active"] and bare(keep["versions"][keep["active"] - 1]) != bare(dup["versions"][dup["active"] - 1]):
            return False
        if not keep["active"]:
            keep, dup = dup, keep  # the owner activated that claim and version number: both stay as they are
    d = state["draft"]
    source = d and next((l for l in (keep, dup) if l["id"] == d["lesson"]), None)
    basis = source and d["version"] == len(source["versions"]) and bare(source["versions"][-1])
    add(keep["claims"], dup["claims"])
    replaced = {"versions": keep["versions"][:(keep["active"] or 1) - 1]}
    for v in dup["versions"][:(dup["active"] or 1) - 1]:
        put(replaced, v, 1)  # what the owner replaced there does not become pending here
    if keep["active"]:
        keep["versions"][:keep["active"] - 1] = replaced["versions"]
        keep["active"] = len(replaced["versions"]) + 1
    at = keep["active"] or 1  # an earlier version is replaced: evidence added there would hide a pending edit
    for v in dup["versions"][(dup["active"] or 1) - 1:]:
        at = put(keep, v, at)
    if source:  # the draft follows its text; 0 keeps an outdated draft outdated
        d.update(lesson=keep["id"], version=len(keep["versions"]) if basis == bare(keep["versions"][-1]) else 0)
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


def git_dir(repo):
    return Path(os.path.realpath(git(repo, "rev-parse", "--absolute-git-dir").rstrip("\n")))


def tracked(own):
    """Every file in the index of this Git directory: a worktree that is missing on disk still has one."""
    files = git(own, "--git-dir=.", "ls-files", "-z").encode("utf-8", "replace").decode("utf-8")
    return {f for f in files.split("\0") if f}


def paths(files):
    """The files, and every folder path of two words or more: `src` alone is an ordinary word."""
    return files | {str(d) for f in files for d in Path(f).parents if len(words(str(d))) > 1}


def checkout_of(repo):
    """The top folder of this worktree as a list, empty in a bare repo."""
    return lines(git(repo, "rev-parse", "--show-toplevel", codes=(0, 128)).encode("utf-8", "replace").decode("utf-8"))


def remember_source(state, repo):
    """Keep this worktree's folder and tracked files, for redaction only: both must outlive the worktree."""
    add(state["trees"], checkout_of(repo))
    state["files"] = sorted(tracked(git_dir(repo)).union(state["files"]))


def source_names(common, repo, target, state):
    """The source's checkout, worktree and remote names, and its paths that the target does not have too."""
    listed = [l[9:] for l in lines(git(repo, "worktree", "list", "--porcelain")) if l.startswith("worktree ")]
    trees = {*listed, *checkout_of(repo), *state["trees"]}  # a separate Git directory is listed instead of its checkout
    names = {str(common), *trees}
    names |= {str(p) for p in [Path.home()] if len(words(str(p))) > 1}  # /root would refuse the word root
    names |= {n for n in (re.sub(r"\.git$", "", Path(t).name) for t in trees)
              if re.search(r"[^\W\d_]", n) and n not in ("main", "master")}
    shared = set(url_parts(target["origin"]))
    for remote in lines(git(repo, "remote")):
        for url in urls(repo, remote):
            parts = url_parts(url)[-2:]
            names |= {url, "/".join(parts), *parts[-1:]} | (set(parts) - shared)
    indexes = [common, *(g.parent for g in common.glob("worktrees/*/gitdir"))]
    files = set(state["files"]).union(*map(tracked, indexes))
    return {n for n in names | (paths(files) - paths(tracked(target["Git directory"]))) if words(n)}


def spaced(text):
    """The text, and again with its camel case split: AcmePayrollApp holds the name acme-payroll."""
    plain = unicodedata.normalize("NFKC", text)
    return plain + "\n" + re.sub(r"(?<=[a-z\d])(?=[A-Z])", " ", plain)


def said_in(text, names):
    """The names whose words this text says in a row."""
    said = f" {' '.join(words(spaced(text)))} "
    return {n for n in names if any(f" {sep.join(words(n))} " in said for sep in (" ", ""))}


def refuse_private(policy, names, draft):
    name, body = draft["name"], draft["body"]
    ours = said_in(FOLDER, names) | said_in(SUFFIX, names)  # a source name equal to our own words says nothing private
    path = relative(draft)
    for field, text, found, secret in (
            ("file name", path, said_in(path, names) - ours | said_in(name, names), name + SUFFIX),
            ("text", body, said_in(body, names), body)):
        need(not any(has_term(spaced(text).casefold(), t) for t in policy["private_terms"]),
             f"redaction: the {field} holds a private term")
        need(not found, f"redaction: the {field} holds a source name or path")
        need(not SECRETS.search(unicodedata.normalize("NFKC", secret)), f"redaction: the {field} holds a secret-like value")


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
    return {"checkout": path, "Git directory": str(git_dir(path)), "origin": t["origin"], "branch": branch or "(detached)"}


@contextmanager
def opened(target):
    """The checkout and its Git directory as open folders. While they are open, no other folder can get their inodes."""
    fds = {}
    try:
        for k in ("checkout", "Git directory"):
            fds[k] = os.open(target[k], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        yield fds
    finally:
        for fd in fds.values():
            os.close(fd)


def last_check(common, seen, target, fds):
    """Right before the write, after all slow work: the permission and the clone are still the ones just checked."""
    there = resolve(common, seen[0])
    for k in target:
        need(there[k] == target[k], f"mismatch: the target {k} changed after the preview")
    need(load(common) == seen, "mismatch: the policy changed during the last check: review again")
    for k, fd in fds.items():
        need(os.path.samestat(os.stat(target[k]), os.fstat(fd)), f"mismatch: the target {k} was replaced after the preview")


def outgoing(common, repo, policy, state):
    """Every check on the staged draft against live state, at staging, at preview and after the decision.
    Returns the draft and the resolved target."""
    draft = state["draft"]
    need(draft, "nothing is staged")
    lesson = find(state, draft["lesson"])
    need(draft["version"] == len(lesson["versions"]), "the lesson changed since staging: stage again")
    target = resolve(common, policy)
    refuse_private(policy, source_names(common, repo, target, state), draft)
    need(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", draft["name"]), "the file name must be lowercase letters, digits and hyphens")
    bad = {unicodedata.category(c) for c in draft["body"] if c not in "\n\t"} & {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}
    need(draft["body"].strip() and not bad, "the text is empty or holds invisible or control characters")
    return draft, target


def relative(draft):
    return f"{FOLDER}/{draft['name']}{SUFFIX}"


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


def place(top, draft, finished=None):
    """Refuse an unsafe or taken path in the open checkout; link the finished file into it in one step."""
    folder, made, done = None, False, False
    name = os.path.basename(relative(draft))
    try:
        folder, made = open_folder(top, bool(finished))
        if folder is None:
            return
        held = os.listdir(folder)
        need(".git" not in held, f"unsafe target: {FOLDER} is another Git repo")
        need(name not in held, "unsafe target: that file already exists")
        if finished:
            try:
                os.link(finished, name, dst_dir_fd=folder)
                done = True
            except FileExistsError:
                raise Stop("unsafe target: that file already exists") from None
            except OSError:
                raise Stop("cannot link into the target: it must be writable and on the store's filesystem") from None
            os.fsync(folder)
    finally:
        if folder is not None:
            os.close(folder)
        if made and not done:
            os.rmdir(FOLDER, dir_fd=top)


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
    check_place(common)
    policy = check_policy(parse(sys.stdin.buffer.read(), "the policy"))
    state = {"v": 1, "lessons": [], "draft": None, "trees": [], "files": []}
    remember_source(state, a.repo)
    store = common / STORE
    store.mkdir(mode=0o700)
    save(store, "policy.json", policy)
    save(store, "lessons.json", state)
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
    version = {**{k: given.get(k, "").strip() for k in TEXT}, "evidence": [given["evidence"].strip()]}
    with locked(common) as (_, state):
        before = json.dumps(state)
        claim = given["lesson"].strip()
        lesson = next((l for l in state["lessons"] if same(claim) in map(same, l["claims"])), None)
        if not lesson:
            lesson = {"id": secrets.token_hex(4), "claims": [claim], "versions": [], "active": None}
            state["lessons"].append(lesson)
        put(lesson, version, len(lesson["versions"]))  # an older fix that comes back is a new edit
        remember_source(state, a.repo)
        if json.dumps(state) != before:
            save(common / STORE, "lessons.json", state)
    print(f"saved privately: {lesson['id']}")


def show(lesson, n):
    print(f"\n## {lesson['claims'][0]}\nid {lesson['id']} · version {n}"
          + "".join(f"\n{k}: {v}" for k, v in bare(lesson["versions"][n - 1]).items() if v))


def listing(a, common):
    _, state = load(common)
    for l in state["lessons"]:
        proof = dict.fromkeys(e for v in l["versions"] for e in v["evidence"])
        print(f"\n# {l['id']} · {' / '.join(l['claims'])}\nevidence: {' · '.join(proof)}")
        for n, v in enumerate(l["versions"], 1):
            label = "active" if n == l["active"] else "pending" if n > (l["active"] or 0) else "replaced"
            print(f"version {n} · {label}" + "".join(f"\n  {k}: {x}" for k, x in bare(v).items() if x))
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
    seen = [lesson["claims"][0], bare(lesson["versions"][a.version - 1])]
    show(lesson, a.version)
    confirm("reuse this version in local sessions")
    with locked(common) as (_, state):
        lesson = find(state, a.id)
        need(seen == [lesson["claims"][0], *map(bare, lesson["versions"][a.version - 1:a.version])], "the lesson changed: look again")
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
    with opened(target) as fds:
        place(fds["checkout"], draft)
        data, edge = draft["body"].encode("utf-8"), secrets.token_hex(3)  # the text cannot fake this edge
        print(f"Checkout: {target['checkout']}\nBranch:   {target['branch']}\nOrigin:   {target['origin']}\n"
              f"File:     {relative(draft)}\nVersion:  {draft['version']} of the lesson\nText:     {len(data)} bytes\n\n"
              f"--- begin {edge} ---")
        sys.stdout.flush()
        sys.stdout.buffer.write(data)
        print(f"--- end {edge} ---")
        confirm(f"write exactly this file there, for version {draft['version']}")
        with locked(common) as seen:
            now = seen[1]["draft"]
            need(now, "nothing is staged any more: review again")
            need(now["body"] == draft["body"], "mismatch: the text changed after the preview")
            need(now["name"] == draft["name"], "mismatch: the file name changed after the preview")
            need(outgoing(common, a.repo, *seen)[0] == draft, "mismatch: the draft changed after the preview")
            store = common / STORE
            tmp = store / "outgoing.tmp"
            fresh(tmp, data, 0o644)
            try:
                last_check(common, seen, target, fds)
                place(fds["checkout"], draft, tmp)
            finally:
                tmp.unlink()
            save(store, "lessons.json", {**seen[1], "draft": None})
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
