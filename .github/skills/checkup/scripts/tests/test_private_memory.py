"""memory.remember's private store: capture, activation, compaction, review and publication (#61)."""
import json
import os
import pathlib
import pty
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from env_helper import clean_env
from test_memory_layout import ACCEPT, CHECKUP_SCAN, COMPACT, REMEMBER, RETRO_READ, SKILLS, UNDERSTAND_READ, block

SCRIPT = SKILLS / "memory.remember/scripts/private_memory.py"
JFLOW_PROBE = SKILLS / "jflow/scripts/jflow_learn.py"
ENTRY = block(COMPACT, "## First: is this repo restricted?")  # memory.compact's own probe
KEY = "jskills.restrictedMemory"
ORIGIN = "https://github.com/me/shared-skills"
FILE = "memory-proposals/check-first.proposal.md"
BODY = "# Check first\n\nRead the live value before you write.\n"
# Runs the script with os.link patched to die just before or just after the write.
DIE = """import os, runpy, sys
real, when = os.link, sys.argv[1]
def link(*a, **k):
    if when == "after": real(*a, **k)
    os.kill(os.getpid(), 9)
os.link = link
sys.argv = sys.argv[2:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
# Runs the script and logs each step: a file it opens, a folder it lists, a git command, the link. Right before step
# number N it runs a shell command, so a test changes the input at one chosen moment and never has to wait for it.
STEP = """import os, pathlib, runpy, subprocess, sys  # pathlib first: on 3.9 it keeps the os.open it finds
log, number, do = sys.argv[1], int(sys.argv[2]), sys.argv[3]
run, seen = subprocess.run, []
def watch(owner, name, label):
    real = getattr(owner, name)
    def call(*a, **k):
        seen.append(label(a))
        with open(log, "a") as f: f.write(seen[-1] + chr(10))
        if len(seen) == number: run(do, shell=True, check=True, capture_output=True)
        return real(*a, **k)
    setattr(owner, name, call)
watch(os, "open", lambda a: "open " + os.path.basename(a[0]))
watch(os, "listdir", lambda a: "listdir")
watch(os, "link", lambda a: "link")
watch(subprocess, "run", lambda a: "git " + " ".join(a[0][3:]))
sys.argv = sys.argv[4:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
# Stands in for git. Once armed, it holds the next redaction scan until the test says go.
SLOW_GIT = """#!/bin/sh
case " $* " in *" ls-files "*) if mv {at}/armed {at}/fired 2>/dev/null; then
  while [ ! -e {at}/go ]; do sleep 0.02; done; fi;; esac
exec {git} "$@"
"""


def evidence(lesson):
    return sorted({e for v in lesson["versions"] for e in v["evidence"]})


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(os.path.realpath(tmp.name))
        config = self.tmp / "gitconfig"
        config.write_text("[user]\n\tname = t\n\temail = t@example.com\n[init]\n\tdefaultBranch = main\n")
        (self.tmp / "home/person").mkdir(parents=True)
        self.env = clean_env({"HOME": str(self.tmp / "home/person")}, git_config_global=config)
        self.src = self.repo("falcon-ledger", {"MEMORY.md": "", "src/engine/rates.py": "", "docs/guide.md": ""},
                             "git@github.com:acme-corp/falcon-ledger.git")
        self.shared = self.repo("shared", {"README.md": "x\n", "docs/guide.md": ""}, ORIGIN)
        self.sibling = self.repo("sibling", {"a": "x\n"}, "https://github.com/me/sibling")
        self.common = self.src / ".git"
        self.store = self.common / "jskills-private"

    def git(self, cwd, *args):
        return subprocess.run(["git", "-C", str(cwd), *args], env=self.env, check=True, capture_output=True,
                              text=True).stdout.strip()

    def repo(self, name, files, origin):
        root = self.tmp / name
        for path, text in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text)
        self.git(self.tmp, "init", "-q", str(root))
        self.git(root, "add", "-A")
        self.git(root, "commit", "-qm", "init")
        self.git(root, "remote", "add", "origin", origin)
        return root

    def run_it(self, *args, repo=None, stdin="", ok=True):
        p = subprocess.run([sys.executable, str(SCRIPT), "--repo", str(repo or self.src), *args], input=stdin,
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(p.returncode == 0, ok, p.stdout + p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        return p.stdout if ok else p.stderr

    def policy(self, target=True, terms=("Zebra Corp",)):
        return {"v": 1, "private_terms": list(terms),
                "target": {"checkout": str(self.shared), "origin": ORIGIN} if target is True else target}

    def set_policy(self, value):
        (self.store / "policy.json").write_text(value if isinstance(value, str) else json.dumps(value))

    def enroll(self, **kw):
        self.run_it("enroll", stdin=json.dumps(self.policy(**kw)))

    def capture(self, lesson="Zebra Corp rates lag", evidence="1", fix="Read the Zebra Corp rate twice", **kw):
        out = self.run_it("capture", stdin=json.dumps({"lesson": lesson, "evidence": evidence, "fix": fix}), **kw)
        return out.split()[-1]

    def stage(self, name="check-first", body=BODY, **kw):
        return self.run_it("stage", "--lesson", self.state()["lessons"][0]["id"], "--name", name, stdin=body, **kw)

    def state(self):
        return json.loads((self.store / "lessons.json").read_text())

    def start(self, *args, wrap=()):
        """The command on its own terminal, read up to its question. Returns (process, terminal, shown)."""
        main, end = pty.openpty()
        p = subprocess.Popen([sys.executable, *wrap, str(SCRIPT), "--repo", str(self.src), *args], stdin=end, stdout=end,
                             stderr=end, env=self.env, start_new_session=True)
        os.close(end)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait()))
        return p, main, self.drain(main, rb"cancels: $")

    def drain(self, main, until=None):
        seen = b""
        while not (until and re.search(until, seen)):
            try:
                got = os.read(main, 4096)
            except OSError:  # Linux reports a closed terminal as EIO
                break
            if not got:
                break
            seen += got
        return seen.decode().replace("\r\n", "\n")

    def answer(self, started, text=None, during_scan=None):
        p, main, shown = started
        code = re.search(r"Type (\w+) to", shown)
        self.assertTrue(code, shown)
        at = self.tmp / "slow"
        if during_scan:
            (at / "armed").touch()
        os.write(main, ((code[1] if text is None else text) + "\n").encode())
        if during_scan:
            end = time.monotonic() + 20
            while not (at / "fired").exists():
                self.assertLess(time.monotonic(), end, "the final scan never ran")
                time.sleep(0.01)
            during_scan()
            (at / "go").touch()
        rest = self.drain(main)
        os.close(main)
        return p.wait(timeout=20), rest

    def snapshot(self, *skip):
        """Every file in every repo, Git's own data included, minus the private store and skipped paths."""
        return {str(p): os.readlink(p) if p.is_symlink() else p.read_bytes() for p in self.tmp.rglob("*")
                if (p.is_symlink() or p.is_file()) and self.store not in p.parents and p not in skip
                and p.name != "index"} | {r: self.git(self.tmp / r, "status", "--porcelain", "--ignored")
                                          for r in ("falcon-ledger", "sibling")}


class Capture(Base):
    def test_capture_replay_activation_and_readers(self):
        self.enroll()
        before = self.snapshot()
        first = self.capture()
        self.assertEqual(self.capture(), first)
        self.assertEqual([(evidence(l), len(l["versions"])) for l in self.state()["lessons"]], [(["1"], 1)])
        self.assertIn("version 1 · pending", self.run_it("list"))
        self.assertEqual(self.run_it("recall"), "")
        self.assertIn("terminal", self.run_it("activate", first, "1", ok=False))
        self.assertNotEqual(self.answer(self.start("activate", first, "1"), "no")[0], 0)
        self.assertEqual(self.run_it("recall"), "")
        self.assertEqual(self.answer(self.start("activate", first, "1"))[0], 0)
        self.capture(fix="Read the rate three times")
        self.assertIn("twice", self.run_it("recall"))
        self.assertNotIn("three", self.run_it("recall"))
        self.assertRegex(self.run_it("list"), r"(?s)version 1 · active.*version 2 · pending")
        self.assertEqual(evidence(self.state()["lessons"][0]), ["1"])
        self.assertIn("nothing is staged", self.answer_free("review"))
        for reader in (CHECKUP_SCAN, RETRO_READ, UNDERSTAND_READ):
            seen = subprocess.run(["sh", "-c", reader], cwd=self.src, env=self.env, capture_output=True, text=True)
            self.assertNotIn("Zebra", seen.stdout + seen.stderr)
        self.assertEqual(self.snapshot(), before)

    def answer_free(self, *args):
        """Output of a terminal command that refuses before it asks."""
        p, main, shown = self.start(*args)
        os.close(main)
        self.assertNotEqual(p.wait(timeout=20), 0)
        return shown

    def test_compaction_merges_records_and_keeps_activation(self):
        self.enroll()
        v = lambda fix, ev: {"applies": "", "cause": "", "fix": fix, "evidence": ev}
        rec = lambda i, claim, ev, fixes, active: {"id": i, "claims": [claim],
                                                   "versions": [v(f, ev) for f in fixes], "active": active}
        state = {"v": 1, "draft": None, "trees": [], "files": [], "lessons": [
            rec("d1", "Rates lag", ["1"], ["old"], None), rec("a1", "rates  LAG", ["2", "1"], ["old", "edit"], 1),
            rec("b1", "Other", ["1"], ["b"], None), rec("b2", "Other, said differently", ["9"], ["b", "c"], None),
            rec("x1", "Split", ["1"], ["p"], 1), rec("x2", "Split", ["2"], ["q"], 1),
            rec("y1", "Fork", ["1"], ["p", "q"], None), rec("y2", "Fork", ["2"], ["q"], None)]}
        (self.store / "lessons.json").write_text(json.dumps(state))
        writers = [subprocess.Popen([sys.executable, str(SCRIPT), "--repo", str(self.src), *args], stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, text=True, env=self.env)
                   for args in [("capture",)] * 6 + [("compact", "--same", "b1", "b2")]]
        for n, w in enumerate(writers):
            w.stdin.write(json.dumps({"lesson": f"New {n}", "evidence": "1", "fix": "f"}) if n < 6 else "")
            w.stdin.close()
        self.assertEqual([(w.wait(), w.stdout.close())[0] for w in writers], [0] * 7)
        got = {l["id"]: l for l in self.state()["lessons"]}
        self.assertEqual(sum(l["claims"][0].startswith("New") for l in got.values()), 6)
        self.assertEqual({k for k in got if len(k) == 2}, {"a1", "b1", "x1", "x2", "y1", "y2"})
        self.assertEqual((evidence(got["a1"]), got["a1"]["active"], [x["fix"] for x in got["a1"]["versions"]]),
                         (["1", "2"], 1, ["old", "edit"]))
        self.assertEqual((evidence(got["b1"]), [x["fix"] for x in got["b1"]["versions"]]), (["1", "9"], ["b", "c"]))
        self.assertEqual(self.capture("other, said differently", "9", "c"), "b1")
        self.assertIn("kept apart: 2 pairs", self.run_it("compact"))

    def test_compaction_keeps_the_staged_draft_on_its_text(self):
        self.enroll()
        first, second = self.capture("First", fix="same"), self.capture("Second", fix="same")
        outdated = self.capture("Third", fix="old")
        self.run_it("stage", "--lesson", second, "--name", "check-first", stdin=BODY)
        self.run_it("compact", "--same", first, second)
        self.assertEqual((self.state()["draft"]["lesson"], self.state()["draft"]["version"]), (first, 1))
        self.assertEqual(self.answer(self.start("review"))[0], 0)
        self.run_it("stage", "--lesson", outdated, "--name", "later", stdin=BODY)
        self.capture("Third", fix="same")
        other = self.capture("Fourth", fix="old")
        self.run_it("compact", "--same", other, outdated)
        self.assertEqual(self.state()["draft"]["lesson"], other)
        self.assertIn("lesson changed since staging", self.start("review")[2])

    def fixes(self):
        """What `list` says of each lesson: its versions' state and fix."""
        return [re.findall(r"version \d+ · (\w+)\n  fix: (.*)", l) for l in self.run_it("list").split("\n# ")[1:]]

    def test_an_earlier_fix_with_new_evidence_is_a_pending_edit(self):
        self.enroll()
        key = self.capture("Rates", "1", "A")
        self.capture("Rates", "2", "B")
        self.assertEqual(self.answer(self.start("activate", key, "2"))[0], 0)
        self.stage()
        self.capture("Rates", "3", "A")
        back = [("replaced", "A"), ("active", "B"), ("pending", "A")]
        self.assertEqual(self.fixes(), [back])
        self.assertIn("lesson changed since staging", self.answer_free("review"))
        saved = (self.store / "lessons.json").read_bytes()
        for proof, fix in (("1", "A"), ("2", "B"), ("3", "A")):
            self.capture("Rates", proof, fix)
        self.run_it("compact")
        self.assertEqual((self.store / "lessons.json").read_bytes(), saved)
        self.capture("Rates", "1", "B")  # known evidence, but never for this fix
        self.assertEqual(self.fixes(), [back + [("pending", "B")]])

    def test_compaction_never_buries_a_newer_fix_or_revives_a_replaced_one(self):
        cases = {  # versions as (fix, evidence) and the active one, of each lesson; the merged list, or None for apart
            "a fix that came back": (("A1 B2", 1), ("A1 B2 A3", 0), "active A, pending B, pending A"),
            "the same record twice": (("A1 B2", 2), ("A1", 0), None),
            "an earlier fix again": (("A1 B2", 2), ("A3", 0), None),
            "more evidence for the active fix": (("A1 B2", 1), ("A3", 0), "active A, pending B"),
            "equal fixes": (("A1 B2", 0), ("A3 B4", 0), "pending A, pending B"),
            "the same active version": (("A1 B2", 1), ("A3", 1), "active A, pending B"),
            "different active versions": (("A1 B2", 1), ("A1 B2", 2), None),
            "another first fix": (("Z1", 0), ("A1 B2 A3", 0), None),
            "another second fix": (("A1 B2", 0), ("A1 C2", 0), None),
            "only the later fix": (("B1", 1), ("A1 B2", 2), None),
        }
        self.enroll()
        for name, (*sides, want) in cases.items():
            for sides in (sides, sides[::-1]):
                with self.subTest(case=name, sides=sides):
                    (self.store / "lessons.json").write_text(json.dumps(self.state() | {"lessons": [], "draft": None}))
                    keys = []
                    for claim, (versions, active) in zip(("One", "Two"), sides):
                        keys += {self.capture(claim, v[1], v[0]) for v in versions.split()}
                        if active:
                            self.assertEqual(self.answer(self.start("activate", keys[-1], str(active)))[0], 0)
                    self.stage()  # from the first lesson
                    before = self.state()
                    said = self.run_it("compact", "--same", *keys)
                    if want is None:
                        self.assertEqual(self.state(), before)
                        self.assertIn("kept apart: 1 pair", said)
                        if name == "an earlier fix again":
                            self.assertCountEqual(self.fixes(), [[("replaced", "A"), ("active", "B")], [("pending", "A")]])
                        continue
                    self.assertEqual([", ".join(map(" ".join, l)) for l in self.fixes()], [want])
                    lesson, draft = self.state()["lessons"][0], self.state()["draft"]
                    histories = [versions.split() for versions, _ in sides]
                    self.assertEqual([sorted(v["evidence"]) for v in lesson["versions"]],
                                     [sorted({h[n][1] for h in histories if n < len(h)}) for n in range(want.count(",") + 1)])
                    self.assertEqual(draft["lesson"], lesson["id"])
                    if len(lesson["versions"]) == len(histories[0]):
                        self.assertEqual(draft["version"], len(histories[0]))
                    else:
                        self.assertIn("lesson changed since staging", self.answer_free("review"))


class Policy(Base):
    def states(self):
        """Each way a state can be unsound, as a change to a restricted clone. The control is no change."""
        good, store = self.policy(), self.store
        texts = {"bad JSON": "{", "unknown key": {**good, "x": 1}, "unknown version": {**good, "v": 2},
                 "unknown destination": {**good, "target": {**good["target"], "also": "x"}},
                 "two targets": {**good, "target": [good["target"]] * 2}, "blank term": {**good, "private_terms": ["--"]},
                 "repeated target": json.dumps(good)[:-1] + ', "target": null}'}
        out = {k: lambda t=t: self.set_policy(t) for k, t in texts.items()}
        out |= {"missing policy": lambda: (store / "policy.json").unlink(),
                "unreadable policy": lambda: (store / "policy.json").chmod(0),
                "shared policy": lambda: (store / "policy.json").chmod(0o644),
                "linked policy": lambda: (os.rename(store / "policy.json", self.tmp / "p"),
                                          (store / "policy.json").symlink_to(self.tmp / "p")),
                "hard-linked policy": lambda: os.link(store / "policy.json", self.tmp / "p"),
                "unknown lessons": lambda: (store / "lessons.json").write_text("{}"),
                "draft without its lesson": lambda: (store / "lessons.json").write_text(json.dumps(
                    dict(self.state(), lessons=[]))),
                "broad store": lambda: store.chmod(0o750), "missing store": lambda: shutil.rmtree(store),
                "linked store": lambda: (os.rename(store, self.tmp / "s"), store.symlink_to(self.tmp / "s")),
                "no marker": lambda: self.git(self.src, "config", "--unset", KEY),
                "false marker": lambda: self.git(self.src, "config", KEY, "false"),
                "two markers": lambda: self.git(self.src, "config", "--add", KEY, "true")}
        return out

    def test_unsound_state_stops_every_command_and_both_other_probes(self):
        probe = lambda: subprocess.run([sys.executable, str(JFLOW_PROBE), str(self.src)], env=self.env,
                                       capture_output=True, text=True).stdout.strip()
        accept = lambda: subprocess.run(["sh", "-c", ACCEPT], cwd=self.src, env=self.env, capture_output=True, text=True)
        self.assertEqual((self.run_it("status"), probe()), ("standalone\n", "standalone"))
        self.assertEqual(self.entry(self.src), (0, "standalone\n"))
        self.assertIn("no proposal in", accept().stdout)
        self.assertIn("not restricted", self.run_it("capture", stdin='{"lesson":"a","evidence":"1","fix":"b"}', ok=False))
        self.enroll()
        self.capture()
        self.stage()
        self.assertEqual(self.run_it("status"), "restricted\n")
        env = dict(self.env, GIT_WORK_TREE=str(self.src))
        elsewhere = subprocess.run(["sh", "-c", ACCEPT], cwd=self.sibling, env=env, capture_output=True, text=True)
        self.assertIn(f"no proposal in {self.sibling}", elsewhere.stdout)
        kept = self.tmp / "kept"
        shutil.copytree(self.common, kept, symlinks=True)
        for name, change in {"control": lambda: None, **self.states()}.items():
            with self.subTest(state=name):
                shutil.rmtree(self.common)
                shutil.copytree(kept, self.common, symlinks=True)
                for p in ("p", "s"):
                    path = self.tmp / p
                    shutil.rmtree(path) if path.is_dir() else path.unlink(missing_ok=True)
                change()
                self.assertEqual(probe(), "restricted")
                self.assertIn("restricted, or that cannot", accept().stdout)
                self.assertEqual(self.entry(self.src), (0, "restricted\n") if name == "control" else (1, ""))
                self.assertEqual(self.entry(self.src, alone=True), (2, ""))
                if name == "control":
                    continue
                before = self.snapshot()
                rest = [("list",), ("recall",), ("compact",), ("stage", "--lesson", "x", "--name", "n")]
                for args in [("status",), ("capture",)] + rest * (name == "missing policy"):
                    err = self.run_it(*args, stdin='{"lesson":"Zebra","evidence":"2","fix":"z"}', ok=False)
                    self.assertNotIn("Zebra", err)
                if name == "linked store":
                    self.assertIn("ordinary folder", err)
                self.assertEqual(self.snapshot(), before)

    def entry(self, source, alone=False, **env):
        """memory.compact's first block as published, with or without memory.remember installed."""
        skill = self.tmp / "no such skill" if alone else SKILLS / "memory.remember"
        script = ENTRY.replace("<memory.remember skill's folder>", shlex.quote(str(skill))).replace("<source>", shlex.quote(str(source)))
        p = subprocess.run(["sh", "-c", script], cwd=self.tmp, env={**self.env, **env}, capture_output=True, text=True)
        return p.returncode, p.stdout

    def test_every_probe_follows_a_link_before_dot_dot(self):
        self.enroll()
        (self.sibling / "linked").symlink_to(self.src / "docs")
        for path, want in ((self.sibling, "standalone"), (f"{self.sibling}/linked/..", "restricted"),
                           ("sibling/linked/..", "restricted")):
            with self.subTest(path=path):
                said = [subprocess.run([sys.executable, *args], cwd=self.tmp, env=self.env, capture_output=True, text=True).stdout
                        for args in ((str(SCRIPT), "--repo", str(path), "status"), (str(JFLOW_PROBE), str(path)))]
                self.assertEqual(said, [want + "\n"] * 2)
                self.assertEqual(self.entry(path), (0, want + "\n"))
                self.assertEqual(self.entry(path, alone=True), (0, "standalone\n") if want == "standalone" else (2, ""))

    def test_compact_alone_reads_only_the_named_repo(self):
        names = set(re.search(r"GIT_LOCAL = \{(.*?)\}", SCRIPT.read_text(), re.S)[1].replace('"', "").replace(",", " ").split())
        for name, text in (("entry", ENTRY), ("accept", ACCEPT)):
            with self.subTest(block=name):
                self.assertEqual(set(re.findall(r"GIT_\w+", text)), names)
        self.enroll()
        for named, other, want in ((self.src, self.sibling, (2, "")), (self.sibling, self.src, (0, "standalone\n"))):
            for env in ({}, {"GIT_DIR": f"{other}/.git"}, {"GIT_COMMON_DIR": f"{other}/.git"}, {"CDPATH": str(other)},
                        {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": KEY, "GIT_CONFIG_VALUE_0": "true"}):
                with self.subTest(named=named.name, env=env):
                    self.assertEqual(self.entry(named, alone=True, **env), want)
        self.assertNotEqual(self.entry(self.tmp / "home", alone=True), (0, "standalone\n"))  # no Git repo at all
        (self.tmp / "cd").mkdir()
        (self.tmp / "cd/falcon-ledger").symlink_to(self.sibling)
        self.assertEqual(self.entry("falcon-ledger", alone=True, CDPATH=str(self.tmp / "cd")), (2, ""))

    def separate(self, name, where):
        """A checkout whose Git directory lies at `where`."""
        top = self.tmp / name
        where.parent.mkdir(parents=True, exist_ok=True)
        self.git(self.tmp, "init", "-q", f"--separate-git-dir={where}", str(top))
        self.git(top, "commit", "-q", "--allow-empty", "-m", "init")
        return top

    def test_the_store_never_lies_where_git_can_track_or_remove_it(self):
        lesson = json.dumps({"lesson": "a", "evidence": "1", "fix": "b"})
        out = self.separate("outside", self.tmp / "gitdirs/outside")
        self.git(self.src, "worktree", "add", "-q", str(self.tmp / "linked"))
        for name in ("bare", "bare-too"):
            self.git(self.tmp, "clone", "-q", "--bare", str(self.src), f"{name}/.bare")
            (self.tmp / name / ".git").write_text("gitdir: ./.bare\n")  # bare, so this folder is no worktree
        self.git(self.tmp / "bare-too", "worktree", "add", "-q", "beside")
        self.workspace("early", relative=True)
        os.rename(self.tmp / "early", self.tmp / "renamed")
        for repo in (self.tmp / "linked", out, self.tmp / "bare", self.tmp / "bare-too/beside", self.tmp / "renamed/review"):
            with self.subTest(allowed=repo.name):
                self.assertEqual(self.run_it("status", repo=repo), "standalone\n")
                self.run_it("enroll", repo=repo, stdin=json.dumps(self.policy(target=None)))
                self.run_it("capture", repo=repo, stdin=lesson)
        moved = self.separate("moved", self.tmp / "moved/metadata")
        config = self.separate("config", self.tmp / "home/meta")
        self.git(config, "config", "core.worktree", str(self.tmp / "home"))
        for repo, common in ((moved, moved / "metadata"), (config, self.tmp / "home/meta"),
                             (self.separate("foreign", self.sibling / "deep/metadata"), self.sibling / "deep/metadata")):
            with self.subTest(refused=repo.name):
                before = self.snapshot()
                self.assertIn("Git can track or remove", self.run_it("enroll", repo=repo, stdin=json.dumps(self.policy()), ok=False))
                self.assertFalse((common / "jskills-private").exists())
                self.assertEqual(self.snapshot(), before)
        os.rename(self.tmp / "gitdirs/outside", out / "metadata")  # a sound clone, rearranged later
        (out / ".git").write_text(f"gitdir: {out}/metadata\n")
        for args in (("status",), ("capture",), ("list",)):
            self.assertIn("Git can track or remove", self.run_it(*args, repo=out, stdin=lesson, ok=False))

    def workspace(self, name, relative=False):
        """The folder of a repo `main` and its linked worktree `review`, which holds a clone in an ignored folder."""
        top = self.tmp / name
        main = self.repo(f"{name}/main", {".gitignore": "scratch/\n"}, ORIGIN)
        self.git(main, "worktree", "add", "-q", "../review")
        if relative:
            (top / "review/.git").write_text("gitdir: ../main/.git/worktrees/review\n")
            (main / ".git/worktrees/review/gitdir").write_text("../../../../review/.git\n")
        self.git(self.tmp, "clone", "-q", str(self.src), str(top / "review/scratch/inner"))
        return top

    def sibling_tree(self):
        """A linked worktree of the sibling, with a submodule `part` and a clone `nested`. The sibling has both too."""
        tree = self.tmp / "sibling-tree"
        self.git(self.sibling, "-c", "protocol.file.allow=always", "submodule", "--quiet", "add", str(self.src), "part")
        self.git(self.sibling, "commit", "-qm", "part")
        self.git(self.sibling, "worktree", "add", "-q", str(tree))
        self.git(tree, "-c", "protocol.file.allow=always", "submodule", "--quiet", "update", "--init")
        for where in (self.sibling, tree):
            self.git(self.tmp, "clone", "-q", str(self.src), str(where / "nested"))
        return tree

    def test_the_store_never_goes_away_with_another_repos_worktree(self):
        policy, lesson = json.dumps(self.policy(target=None)), json.dumps({"lesson": "a", "evidence": "1", "fix": "b"})
        tree = self.sibling_tree()
        later = self.tmp / "worktrees/box/later"  # an ordinary folder that only has the name Git uses
        self.git(self.tmp, "clone", "-q", str(self.src), str(later))
        self.git(self.sibling, "worktree", "add", "-q", str(self.sibling / "inner"))
        for repo in (self.sibling / "part", self.sibling / "nested", self.sibling / "inner", later):
            with self.subTest(allowed=repo.name):
                self.assertEqual(self.run_it("status", repo=repo), "standalone\n")
                self.run_it("enroll", repo=repo, stdin=policy)
                self.assertEqual(self.run_it("status", repo=repo), "restricted\n")
        for repo in (tree / "part", tree / "nested"):
            with self.subTest(refused=repo.name):
                before = self.snapshot()
                self.assertIn("linked worktree", self.run_it("enroll", repo=repo, stdin=policy, ok=False))
                self.assertEqual(self.snapshot(), before)
                self.assertFalse(list(tree.rglob("jskills-private")))
        os.rename(later, tree / "later")  # a sound clone, moved there after it was enrolled
        for args in (("status",), ("capture",), ("list",)):
            self.assertIn("linked worktree", self.run_it(*args, repo=tree / "later", stdin=lesson, ok=False))

    def refuses_enrollment(self, repo, says, *skip):
        """Neither enroll nor capture creates or changes anything, and the clone still counts as standalone."""
        self.assertEqual(self.run_it("status", repo=repo), "standalone\n")
        before = self.snapshot(*skip)
        self.assertIn(says, self.run_it("enroll", repo=repo, stdin=json.dumps(self.policy(target=None)), ok=False))
        self.run_it("capture", repo=repo, stdin='{"lesson":"a","evidence":"1","fix":"b"}', ok=False)
        self.assertEqual(self.snapshot(*skip), before)
        self.assertFalse(list(self.tmp.rglob("jskills-private*")))

    def test_a_renamed_workspace_never_hides_an_enclosing_worktree(self):
        for relative, says in ((False, "link is broken"), (True, "linked worktree")):
            with self.subTest(relative=relative):
                self.refuses_enrollment(self.workspace("early", relative) / "review/scratch/inner", "linked worktree")
                late = self.tmp / f"late-{relative}"
                os.rename(self.tmp / "early", late)
                self.refuses_enrollment(late / "review/scratch/inner", says)
                self.git(late / "main", "worktree", "repair", "../review")
                self.refuses_enrollment(late / "review/scratch/inner", "linked worktree")
                self.git(late / "main", "worktree", "remove", "../review")  # without force, as Git allows
                self.assertFalse((late / "review").exists())

    def test_a_broken_link_or_private_folder_above_refuses_enrollment(self):
        tree = self.sibling_tree()
        dot, private, away = tree / ".git", self.sibling / ".git/worktrees/sibling-tree", self.tmp / "away"

        def pruned():
            os.rename(tree, away)
            self.git(self.sibling, "worktree", "prune")
            os.rename(away, tree)

        def without(*names):
            return lambda: [(private / n).unlink() for n in names]

        kept = {top: self.tmp / f"kept-{top.name}" for top in (self.sibling, tree)}
        for top, copy in kept.items():
            shutil.copytree(top, copy, symlinks=True)
        broken, linked = "link is broken", "linked worktree"
        for name, repo, says, change in (
                ("control", "nested", linked, lambda: None), ("control", "part", linked, lambda: None),
                ("pruned entry", "nested", broken, pruned),
                ("malformed file", "nested", broken, lambda: dot.write_text(f"{private}\n")),
                ("empty file", "nested", broken, lambda: dot.write_text("")),
                ("unreadable file", "nested", broken, lambda: dot.chmod(0)),
                ("link to no repo", "nested", broken, lambda: (dot.unlink(), dot.symlink_to(self.tmp / "home"))),
                ("no commondir", "nested", broken, without("commondir")),
                ("no commondir", "part", broken, without("commondir")), ("no gitdir", "part", broken, without("gitdir")),
                ("neither", "part", broken, without("commondir", "gitdir")), ("no HEAD", "part", linked, without("HEAD"))):
            with self.subTest(state=name, repo=repo):
                for top, copy in kept.items():
                    shutil.rmtree(top)
                    shutil.copytree(copy, top, symlinks=True)
                change()
                self.refuses_enrollment(tree / repo, says, dot)

    def test_a_link_that_breaks_later_refuses_and_a_repair_brings_the_lessons_back(self):
        repo = self.separate("top", self.tmp / "gitdirs/top") / "nested"
        self.git(self.tmp, "clone", "-q", str(self.src), str(repo))
        lesson = json.dumps({"lesson": "a", "evidence": "1", "fix": "b"})
        self.run_it("enroll", repo=repo, stdin=json.dumps(self.policy(target=None)))
        self.run_it("capture", repo=repo, stdin=lesson)
        saved = lambda: {p.name: p.read_bytes() for p in (repo / ".git/jskills-private").iterdir()}
        before, listed = saved(), self.run_it("list", repo=repo)
        os.rename(self.tmp / "gitdirs", self.tmp / "gone")
        for args in (("status",), ("capture",), ("list",), ("recall",), ("compact",)):
            with self.subTest(command=args[0]):
                self.assertIn("link is broken", self.run_it(*args, repo=repo, stdin=lesson.replace("1", "2"), ok=False))
                self.assertEqual(saved(), before)
        os.rename(self.tmp / "gone", self.tmp / "gitdirs")
        self.assertEqual((self.run_it("list", repo=repo), saved()), (listed, before))

    def test_worktrees_share_one_live_policy_and_the_lessons_outlive_them(self):
        self.enroll()
        one, two = self.tmp / "wt-one", self.tmp / "wt-two"
        self.git(self.src, "worktree", "add", "-q", str(one))
        self.git(self.src, "worktree", "add", "-q", str(two))
        key = self.capture(repo=one / "src")
        self.git(one, "checkout", "-qb", "other")
        self.git(self.src, "config", "extensions.worktreeConfig", "true")
        self.git(one, "config", "--worktree", KEY, "false")
        self.env["GIT_DIR"] = str(self.sibling / ".git")
        self.assertEqual(self.run_it("status", repo=one), "restricted\n")
        del self.env["GIT_DIR"]
        good = (self.store / "policy.json").read_text()
        for bad in ("{", None):
            (self.store / "policy.json").unlink() if bad is None else self.set_policy(bad)
            self.run_it("capture", repo=one / "src", stdin='{"lesson":"a","evidence":"1","fix":"b"}', ok=False)
        self.set_policy(good)
        (self.store / "policy.json").chmod(0o600)
        self.git(self.src, "worktree", "remove", "--force", str(one))
        self.assertIn(key, self.run_it("list", repo=two))
        self.assertEqual(self.capture(repo=two), key)
        self.assertEqual(evidence(self.state()["lessons"][0]), ["1"])


class Publish(Base):
    def setUp(self):
        super().setUp()
        self.enroll()
        self.capture()

    def test_review_shows_and_writes_exactly_one_file(self):
        self.stage()
        before = self.snapshot()
        self.assertIn("terminal", self.run_it("review", ok=False))
        self.assertNotEqual(self.answer(self.start("review"), "yes")[0], 0)
        self.assertEqual(self.snapshot(), before)
        started = self.start("review")
        shown = started[2]
        self.assertRegex(shown, rf"--- begin (\w+) ---\n{re.escape(BODY)}--- end \1 ---")
        for part in (str(self.shared), ORIGIN, FILE):
            self.assertIn(part, shown)
        for private in ("Zebra", "falcon", self.state()["lessons"][0]["id"]):
            self.assertNotIn(private, shown)
        self.assertEqual(self.answer(started)[0], 0)
        out = self.shared / FILE
        self.assertEqual(out.read_text(), BODY)
        self.assertEqual(self.snapshot(out), before)
        self.assertEqual(self.git(self.shared, "status", "--porcelain", "-uall"), f"?? {FILE}")
        out.unlink()
        self.assertIn("nothing is staged", self.start("review")[2])
        self.assertFalse(out.exists())

    def test_no_target_means_private_only(self):
        self.set_policy(self.policy(target=None))
        self.assertIn("private only", self.stage(ok=False))
        self.assertIsNone(self.state()["draft"])

    def test_any_change_after_the_preview_refuses(self):
        def draft(**kw):
            state = self.state()
            state["draft"].update(kw)
            (self.store / "lessons.json").write_text(json.dumps(state))

        folder = self.shared / "memory-proposals"
        origin = lambda: self.git(self.shared, "remote", "set-url", "origin", "https://github.com/me/other")
        moved = {"checkout": str(self.sibling), "origin": "https://github.com/me/sibling"}
        changes = {
            "text": (lambda: draft(body=BODY + "x"), "text changed"),
            "name": (lambda: draft(name="other"), "file name changed"),
            "lesson": (lambda: self.capture(fix="better"), "lesson changed"),
            "checkout": (lambda: self.set_policy(self.policy(target=moved)), "target checkout changed"),
            "branch": (lambda: self.git(self.shared, "checkout", "-qb", "b2"), "target branch changed"),
            "origin": (origin, "origin does not match"),
            "origin and policy": (lambda: (origin(), self.set_policy(self.policy(
                target={"checkout": str(self.shared), "origin": "https://github.com/me/other"}))), "target origin changed"),
            "withdrawn": (lambda: self.set_policy(self.policy(target=None)), "private only"),
            "linked folder": (lambda: folder.symlink_to(self.sibling), "unsafe target"),
            "nested repo": (lambda: self.git(self.shared, "init", "-q", str(folder)), "unsafe target"),
            "taken": (lambda: (folder.mkdir(), (self.shared / FILE).write_text("mine")), "already exists"),
            "dangling link": (lambda: (folder.mkdir(), (self.shared / FILE).symlink_to(self.sibling / "new")), "already exists"),
            "term in text": (lambda: self.set_policy(self.policy(terms=["live value"])), "the text holds a private term"),
            "term in name": (lambda: self.set_policy(self.policy(terms=["check-first"])), "the file name holds a private term"),
        }
        kept = self.tmp / "kept"
        self.stage()
        for name in ("falcon-ledger", "shared"):
            shutil.copytree(self.tmp / name, kept / name, symlinks=True)
        for case, (change, says) in changes.items():
            with self.subTest(change=case):
                for name in ("falcon-ledger", "shared"):
                    shutil.rmtree(self.tmp / name)
                    shutil.copytree(kept / name, self.tmp / name, symlinks=True)
                started = self.start("review")
                change()
                before = self.snapshot()
                code, said = self.answer(started)
                self.assertNotEqual(code, 0)
                self.assertIn(says, said)
                self.assertEqual(self.snapshot(), before)

    def slow_git(self):
        at = self.tmp / "slow"
        at.mkdir()
        (at / "git").write_text(SLOW_GIT.format(at=shlex.quote(str(at)), git=shlex.quote(shutil.which("git"))))
        (at / "git").chmod(0o755)
        self.env["PATH"] = f"{at}{os.pathsep}{self.env['PATH']}"

    def test_the_last_check_sees_a_change_made_before_the_code_or_during_the_scan(self):
        self.slow_git()
        self.stage()
        aside, kept = self.tmp / "aside", self.tmp / "kept"

        def swap(part, origin=ORIGIN):
            """An exact copy takes the place of the original, which moves aside."""
            os.rename(self.shared / part, aside)
            shutil.copytree(aside, self.shared / part, symlinks=True)
            self.git(self.shared, "remote", "set-url", "origin", origin)

        cases = {
            "checkout": (lambda: swap(""), "target checkout was replaced"),
            "Git directory": (lambda: swap(".git"), "target Git directory was replaced"),
            "checkout and origin": (lambda: swap("", "https://github.com/me/other"), "origin does not match"),
            "branch": (lambda: self.git(self.shared, "checkout", "-qb", "b2"), "target branch changed"),
            "withdrawn": (lambda: self.set_policy(self.policy(target=None)), "private only|policy changed"),
            "new term": (lambda: self.set_policy(self.policy(terms=["live value"])), "private term|policy changed"),
            "broken policy": (lambda: self.set_policy("{"), "not valid JSON"),
        }
        for name in ("falcon-ledger", "shared"):
            shutil.copytree(self.tmp / name, kept / name, symlinks=True)
        for case, (change, says) in cases.items():
            for during in (False, True):
                with self.subTest(change=case, during_scan=during):
                    shutil.rmtree(aside, ignore_errors=True)
                    for name in ("falcon-ledger", "shared"):
                        shutil.rmtree(self.tmp / name)
                        shutil.copytree(kept / name, self.tmp / name, symlinks=True)
                    for flag in ("fired", "go"):
                        (self.tmp / "slow" / flag).unlink(missing_ok=True)
                    before, started = [], self.start("review")
                    act = lambda: (change(), before.append(self.published()))
                    if not during:
                        act()
                    code, said = self.answer(started, during_scan=act if during else None)
                    self.assertNotEqual(code, 0)
                    self.assertRegex(said, says)
                    self.assertEqual(self.published(), before[0])
                    self.assertFalse((self.store / "outgoing.tmp").exists())

    def steps(self, number=0, do=":"):
        """A confirmed review that runs `do` right before that step. Returns its exit code, output and steps."""
        log = self.tmp / "slow/steps"
        log.parent.mkdir(exist_ok=True)
        log.unlink(missing_ok=True)
        code, said = self.answer(self.start("review", wrap=("-c", STEP, str(log), str(number), do)))
        return code, said, log.read_text().splitlines()

    def moments(self, *kinds):
        """The number of the last step of each kind in a review that publishes, and all its steps. Undoes that review."""
        self.stage()
        draft = self.state()["draft"]
        code, said, took = self.steps()
        self.assertEqual((code, took.count("link")), (0, 1), said)
        shutil.rmtree(self.shared / "memory-proposals")
        (self.store / "lessons.json").write_text(json.dumps(self.state() | {"draft": draft}))
        return [max(n for n, s in enumerate(took, 1) if re.match(k, s)) for k in kinds], took

    def refuses(self, says, number, do, at):
        code, said, took = self.steps(number, do)
        self.assertNotEqual(code, 0)
        self.assertEqual(took[number - 1], at)
        self.assertRegex(said, says)
        self.assertNotIn("link", took)
        self.assertFalse((self.shared / "memory-proposals").exists())
        self.assertFalse((self.store / "outgoing.tmp").exists())

    def test_only_the_small_live_facts_are_read_after_the_slow_work(self):
        slow = r"open (lessons\.json|outgoing\.tmp|memory-proposals)$|listdir|git (ls-files|--git-dir=\. ls-files|worktree)"
        (read, last), took = self.moments(r"open lessons\.json$", slow)
        new, old = self.tmp / "slow/new.json", self.tmp / "slow/old.json"
        new.write_text(json.dumps(self.policy(target=None)))
        shutil.copy(self.store / "policy.json", old)
        put = lambda path: f"cat {shlex.quote(str(path))} > {shlex.quote(str(self.store / 'policy.json'))}"
        origin = lambda url: f"git -C {shlex.quote(str(self.shared))} remote set-url origin {url}"
        mark = f"git -C {shlex.quote(str(self.src))} config"
        for case, do, undo, says in (
                ("withdrawn", put(new), put(old), "policy changed"),
                ("origin", origin("https://github.com/me/other"), origin(ORIGIN), "origin does not match"),
                ("marker", f"{mark} --unset {KEY}", f"{mark} {KEY} true", "marker"),
                ("branch", *(f"git -C {shlex.quote(str(self.shared))} symbolic-ref HEAD refs/heads/{b}" for b in ("b2", "main")),
                 "branch changed")):
            for number in (read, last):
                with self.subTest(change=case, at=took[number - 1]):
                    self.refuses(says, number, do, took[number - 1])
                subprocess.run(undo, shell=True, check=True, env=self.env)
        self.assertEqual(self.steps()[0], 0)
        tail = took[last:took.index("link")]
        for fact in (f"git config --file .*{KEY}", r"open policy\.json", r"git config --get-all remote\.origin\.url",
                     "git symbolic-ref", "git rev-parse --absolute-git-dir"):
            self.assertTrue([s for s in tail if re.match(fact, s)], (fact, tail))
        self.assertFalse([s for s in tail if not re.match(r"open policy\.json$|git (config|rev-parse|symbolic-ref) ", s)])

    def test_a_folder_moved_away_after_it_was_opened_gets_nothing(self):
        (number,), _ = self.moments("listdir")
        folder, aside = self.shared / "memory-proposals", self.sibling / "aside"
        folder.mkdir()
        number += 1  # the preview lists the folder too when it is there already
        code, said, took = self.steps(number, f"mv {shlex.quote(str(folder))} {shlex.quote(str(aside))}"
                                   f" && ln -s {shlex.quote(str(aside))} {shlex.quote(str(folder))}")
        self.assertNotEqual(code, 0)
        self.assertEqual(took[number - 1], "listdir")
        self.assertIn("memory-proposals was replaced", said)
        self.assertEqual(list(aside.iterdir()), [])

    def test_a_file_that_becomes_tracked_during_the_scan_refuses(self):
        for root in (self.src, self.shared):
            (root / "plover_notes.md").write_text("")
        at = lambda root: f"git -C {shlex.quote(str(root))} "
        extra = shlex.quote(str(self.tmp / "extra"))
        (scan, read), took = self.moments(r"git --git-dir=\. ls-files", r"open lessons\.json$")
        self.stage(body="See plover_notes.md now\n")
        for case, do, undo in (
                ("source", at(self.src) + "add plover_notes.md", at(self.src) + "rm -q --cached plover_notes.md"),
                ("shared clone", at(self.shared) + "add plover_notes.md", at(self.shared) + "rm -q --cached plover_notes.md"),
                ("worktree", at(self.src) + f"worktree add -q {extra}", at(self.src) + f"worktree remove {extra}")):
            for number in (scan, read):
                with self.subTest(change=case, at=took[number - 1]):
                    self.refuses("review again", number, do, took[number - 1])
                    if case == "source":
                        self.assertIn("source name or path", self.stage(body="See plover_notes.md now\n", ok=False))
                subprocess.run(undo, shell=True, check=True, env=self.env, capture_output=True)
        self.assertEqual(self.steps()[0], 0)
        log, before = self.tmp / "slow/steps", self.state()
        for number in (0, None):  # staging: the control, then a change at its last index read
            if number is None:
                number = max(n for n, s in enumerate(log.read_text().splitlines(), 1) if "ls-files" in s)
                (self.store / "lessons.json").write_text(json.dumps(before))
            log.unlink()
            p = subprocess.run([sys.executable, "-c", STEP, str(log), str(number), at(self.src) + "add plover_notes.md", str(SCRIPT),
                                "--repo", str(self.src), "stage", "--lesson", before["lessons"][0]["id"], "--name", "n"],
                               input="See plover_notes.md now\n", capture_output=True, text=True, env=self.env)
            self.assertEqual(p.returncode == 0, number == 0, p.stderr)
        self.assertIn("review again", p.stderr)
        self.assertEqual(self.state(), before)

    def published(self):
        return {p: b for p, b in self.snapshot().items() if "/slow/" not in p}

    def test_the_owner_sees_the_version_being_decided(self):
        previews = []
        for fix in ("one", "two"):
            self.capture("Versioned", fix=fix)
            self.run_it("stage", "--lesson", self.state()["lessons"][1]["id"], "--name", "check-first", stdin=BODY)
            previews.append(self.start("review"))
        for n, (_, _, shown) in enumerate(previews, 1):
            self.assertRegex(shown, rf"(?m)^Version: +{n} of the lesson$")
            self.assertRegex(shown, rf"Type \w+ to .*version {n}\b")
        self.assertEqual(self.answer(previews[1])[0], 0)
        self.assertEqual((self.shared / FILE).read_text(), BODY)

    def test_unrelated_policy_edit_still_publishes(self):
        self.stage()
        started = self.start("review")
        self.set_policy(self.policy(terms=["Zebra Corp", "unrelated"]))
        self.assertEqual(self.answer(started)[0], 0)
        self.assertEqual((self.shared / FILE).read_text(), BODY)

    def test_interruption_and_racing_reviews_leave_none_or_one_whole_file(self):
        self.stage()
        out = self.shared / FILE
        for when in ("before", "after"):
            with self.subTest(killed=when):
                code, _ = self.answer(self.start("review", wrap=("-c", DIE, when)))
                self.assertEqual(code, -9)
                self.assertEqual(out.exists(), when == "after")
                self.assertIn("terminal", self.run_it("review", ok=False))
        self.assertEqual(out.read_text(), BODY)
        self.assertIn("already exists", self.start("review")[2])
        aside = out.rename(self.shared / "aside.md")
        races = [self.start("review") for _ in range(2)]
        self.assertEqual(sorted(self.answer(r)[0] for r in races), [0, 1])
        self.assertEqual((out.read_text(), aside.read_text()), (BODY, BODY))
        self.assertFalse(out.samefile(aside))  # the killed review's leftover is unlinked, never written again

    def test_staging_refuses_each_forbidden_class_in_each_field(self):
        for path in ("customer-ledger.csv", "imports/zeta/a.csv"):  # at the root, and a folder of its own
            (self.src / path).parent.mkdir(parents=True, exist_ok=True)
            (self.src / path).write_text("")
        self.git(self.src, "add", "customer-ledger.csv", "imports")
        cases = {
            "private term": ["zebra corp", "Zebra_Corp", "ZebraCorpDB", "zebra\ncorp", "ｚebra corp"],
            "source name or path": ["falcon-ledger", "FalconLedgerApp", "acme-corp", str(self.src), "src/engine/rates.py",
                                    "customer-ledger.csv", "imports/zeta",
                                    "~/falcon_ledger", str(self.tmp / "home/person")],
            "secret-like": ["ghp_abc", "AKIAIOSFODNN7EXAMPLE", "sk-ant-x1", "a1" * 20, "password = hunter22"],
        }
        for kind, texts in cases.items():
            for text in texts:
                for field, args in (("text", {"body": f"See {text} now\n"}), ("file name", {"name": text})):
                    with self.subTest(kind=kind, text=text, field=field):
                        err = self.stage(ok=False, **args)
                        self.assertIn(f"redaction: the {field} holds a {kind}", err)
                        self.assertNotIn(text, err)
        for args in ({"name": "../up"}, {"name": "SKILL.md"}, {"body": "a\x1b[2Kb"}, {"body": "a\u200bb"}, {"body": " \n"}):
            with self.subTest(args=args):
                self.stage(ok=False, **args)
        self.assertIsNone(self.state()["draft"])
        self.assertIn("Zebra", self.run_it("list"))
        self.stage(body="Zebras rate a guide in docs/guide.md, a token: explained, and\n" + "=" * 50 + "\n")

    def test_a_listed_number_is_private_and_an_unlisted_folder_number_is_not(self):
        self.git(self.src, "worktree", "add", "-q", str(self.tmp / "417"))
        self.capture("From a numbered folder", "7", "x", repo=self.tmp / "417")
        self.stage("audit-417", "See 417 now\n")
        self.set_policy(self.policy(terms=["417"]))
        self.assertIn("the text holds a private term", self.stage(body="See 417 now\n", ok=False))
        self.assertIn("the file name holds a private term", self.stage("audit-417", ok=False))
        self.stage("audit-24170", "See 4170 and 2417 now\n")

    def test_redaction_reads_the_whole_file_name_that_is_written(self):
        spans = ["audit proposal", "proposals audit", "audit.proposal.md"]
        for term in spans + ["proposal"]:
            with self.subTest(term=term):
                self.set_policy(self.policy(terms=[term]))
                self.assertIn("the file name holds a private term", self.stage("audit", ok=False))
                self.set_policy(self.policy())
                self.stage("audit")
                started = self.start("review")
                self.set_policy(self.policy(terms=[term]))
                code, said = self.answer(started)
                self.assertNotEqual(code, 0)
                self.assertIn("the file name holds a private term", said)
                self.assertFalse((self.shared / "memory-proposals").exists())
                self.set_policy(self.policy())
        for path in ("proposal", "proposal.md", "memory/proposals/x"):  # the source's names for our own words
            (self.src / path).parent.mkdir(parents=True, exist_ok=True)
            (self.src / path).write_text("")
        self.git(self.src, "add", "proposal", "proposal.md", "memory")
        self.stage("audit")
        self.stage("a" * 35)
        self.assertIn("source name", self.stage("my-proposal", ok=False))
        (self.src / "audit.proposal.md").write_text("")
        self.git(self.src, "add", "audit.proposal.md")
        self.assertIn("the file name holds a source name", self.stage("audit", ok=False))

    def test_redaction_remembers_every_worktree(self):
        wt, gone = self.tmp / "osprey-nest", self.tmp / "heron-pond"
        for tree, name in ((wt, "kestrel_rates.py"), (gone, "bittern_rates.py")):
            self.git(self.src, "worktree", "add", "-q", str(tree))
            (tree / name).write_text("")
            self.git(tree, "add", name)
        refused = lambda text: self.assertIn("source name or path", self.stage(body=f"See {text} now\n", ok=False))
        refused("kestrel_rates.py")  # registered, and nothing was captured there
        self.capture("From the pond", "7", "x", repo=gone / "src")
        listed = self.run_it("list")
        shutil.rmtree(gone)  # still registered, but missing on disk
        self.stage()
        refused("bittern_rates.py")
        self.git(self.src, "worktree", "prune")
        for text in ("bittern_rates.py", "Heron Pond", str(gone)):
            refused(text)
        keys = [l["id"] for l in self.state()["lessons"]]
        self.run_it("compact", "--same", *keys)
        for text in ("bittern_rates.py", "heron-pond"):
            refused(text)
        for said in (listed, self.run_it("list"), self.run_it("recall")):
            self.assertNotRegex(said, "heron|bittern")
        self.git(self.src, "checkout", "-qb", "side")  # the main checkout moves on from a file it had
        (self.src / "plover_rates.py").write_text("")
        self.git(self.src, "add", "plover_rates.py")
        self.capture("On a branch", "8", "x")
        self.git(self.src, "rm", "-qf", "plover_rates.py")
        refused("plover_rates.py")
        self.stage(body="See docs/guide.md now\n")  # the target has it too

    def test_a_separate_git_directory_does_not_hide_the_checkout_name(self):
        top, wt = self.tmp / "ibis-marsh", self.tmp / "linked"
        self.git(self.tmp, "init", "-q", f"--separate-git-dir={self.tmp}/meta", str(top))
        self.git(top, "commit", "-q", "--allow-empty", "-m", "init")
        self.git(top, "worktree", "add", "-q", str(wt))
        self.run_it("enroll", repo=wt, stdin=json.dumps(self.policy()))
        key = self.capture(repo=wt)
        for body, ok in ((BODY, True), ("See ibis-marsh now\n", False)):
            self.run_it("stage", "--lesson", key, "--name", "n", repo=top, stdin=body, ok=ok)

    def test_a_file_name_that_is_not_text_never_blocks_a_capture(self):
        with open(os.path.join(os.fsencode(self.src), b"r\xffd.py"), "w"):
            pass
        self.git(self.src, "add", "-A")
        self.capture("Still saved", "9", "x")
        self.stage()


class Instructions(unittest.TestCase):
    def test_build_and_fix_start_at_the_restricted_page(self):
        read = lambda name: (SKILLS / "jflow/references" / name).read_text()
        for part, then in (("Build", "Read `spec.md`"), ("Fix", "A receipt comes back")):
            text = read("build.md").split(f"\n## {part}\n")[1]
            self.assertIn("restricted.md", text[:text.index(then)], part)
        intro = read("restricted.md").split("\n\n")[1]
        self.assertRegex(intro, r"start of build and of fix")
        self.assertIn("human correction", intro)

    def test_the_restricted_branch_comes_before_every_ordinary_route(self):
        for name, text in (("remember", REMEMBER), ("compact", COMPACT)):
            with self.subTest(skill=name):
                headings = re.findall(r"^## (.*)$", text, re.M)
                self.assertEqual(headings[0], "First: is this repo restricted?")
                self.assertRegex(text.split("\n## ")[1], r"private_memory\.py --repo <source> status\n")
        self.assertLess(ACCEPT.index(KEY), min(ACCEPT.index(c) for c in ("mv ", "git rm", "git commit")))


if __name__ == "__main__":
    unittest.main()
