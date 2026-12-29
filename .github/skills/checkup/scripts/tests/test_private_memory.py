"""memory.remember's private store: capture, activation, compaction, review and publication (#61)."""
import json
import os
import pathlib
import pty
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from env_helper import clean_env
from test_memory_layout import ACCEPT, CHECKUP_SCAN, COMPACT, REMEMBER, RETRO_READ, SKILLS, UNDERSTAND_READ

SCRIPT = SKILLS / "memory.remember/scripts/private_memory.py"
JFLOW_PROBE = SKILLS / "jflow/scripts/jflow_learn.py"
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

    def answer(self, started, text=None):
        p, main, shown = started
        code = re.search(r"Type (\w+) to", shown)
        self.assertTrue(code, shown)
        os.write(main, ((code[1] if text is None else text) + "\n").encode())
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
        self.assertEqual([(l["evidence"], len(l["versions"])) for l in self.state()["lessons"]], [(["1"], 1)])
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
        self.assertEqual(self.state()["lessons"][0]["evidence"], ["1"])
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
        v = lambda fix: {"applies": "", "cause": "", "fix": fix}
        rec = lambda i, claim, ev, fixes, active: {"id": i, "claims": [claim], "evidence": ev,
                                                   "versions": [v(f) for f in fixes], "active": active}
        state = {"v": 1, "draft": None, "lessons": [
            rec("d1", "Rates lag", ["1"], ["old"], None), rec("a1", "rates  LAG", ["2", "1"], ["old", "edit"], 1),
            rec("b1", "Other", ["1"], ["b"], None), rec("b2", "Other, said differently", ["9"], ["c"], None),
            rec("x1", "Split", ["1"], ["p"], 1), rec("x2", "Split", ["2"], ["q"], 1)]}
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
        self.assertEqual({k for k in got if len(k) == 2}, {"a1", "b1", "x1", "x2"})
        self.assertEqual((sorted(got["a1"]["evidence"]), got["a1"]["active"], [x["fix"] for x in got["a1"]["versions"]]),
                         (["1", "2"], 1, ["old", "edit"]))
        self.assertEqual((got["b1"]["evidence"], [x["fix"] for x in got["b1"]["versions"]]), (["1", "9"], ["b", "c"]))
        self.assertEqual(self.capture("other, said differently", "9", "c"), "b1")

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
        self.capture("First", fix="old")
        self.run_it("compact", "--same", first, outdated)
        self.assertIn("lesson changed since staging", self.start("review")[2])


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
        self.assertEqual(self.state()["lessons"][0]["evidence"], ["1"])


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


class Instructions(unittest.TestCase):
    def test_the_restricted_branch_comes_before_every_ordinary_route(self):
        for name, text in (("remember", REMEMBER), ("compact", COMPACT)):
            with self.subTest(skill=name):
                headings = re.findall(r"^## (.*)$", text, re.M)
                self.assertEqual(headings[0], "First: is this repo restricted?")
                self.assertRegex(text.split("\n## ")[1], r"private_memory\.py --repo <source> status\n")
        self.assertLess(ACCEPT.index(KEY), min(ACCEPT.index(c) for c in ("mv ", "git rm", "git commit")))


if __name__ == "__main__":
    unittest.main()
