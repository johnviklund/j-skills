"""jflow.py learn and the record fix nudge: Proof rows 1 to 5 of #40."""
import json
import shutil
import subprocess
import sys
import unittest

from env_helper import clean_env
import test_jflow as fixture
import test_local as tl

SCRIPT = fixture.SCRIPT
SECRET = "sk-ant-" + "a1" * 20
LESSON = ["--symptom", "cache returned stale key", "--cause", "key missed tenant id",
          "--fix", "include tenant id in cache key"]
MODEL = ["--model", "m", "--effort", "high"]
PRIVATE = ["--symptom", "Zebra Corp said no", "--cause", "Zebra", "--fix", "ask Zebra"]


def restrict(repo):
    """What memory.remember's private_memory.py enroll leaves; jflow reads only that both are there."""
    subprocess.run(["git", "-C", str(repo), "config", "jskills.restrictedMemory", "true"], check=True, env=clean_env())
    (repo / ".git/jskills-private").mkdir(mode=0o700)


class FileMode(unittest.TestCase):
    setUp, tearDown = fixture.RunRecord.setUp, fixture.RunRecord.tearDown
    git, commit, jflow, receipt = (fixture.RunRecord.git, fixture.RunRecord.commit, fixture.RunRecord.jflow,
                                   fixture.RunRecord.receipt)

    def run_jflow(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args, "--repo", str(self.repo)],
                              capture_output=True, text=True, env=clean_env())

    def log(self):
        p = self.run_dir / "run.jsonl"
        return p.read_text() if p.exists() else ""

    # Row 1
    def test_learn_appends_one_compact_record_and_prints_it(self):
        out = self.jflow("learn", "demo", "--event", "fix", *LESSON, "--ref", "check-1#1")
        printed, [saved] = json.loads(out), map(json.loads, self.log().splitlines())
        self.assertEqual(printed, saved)
        self.assertLessEqual(len(out.encode()), 1024)
        self.assertEqual({k: saved[k] for k in ("v", "step", "event", "scope", "ref", "sha", "symptom", "cause", "fix")},
                         {"v": 1, "step": "learning", "event": "fix", "scope": "repo", "ref": "check-1#1",
                          "sha": self.git("rev-parse", "HEAD"), "symptom": "cache returned stale key",
                          "cause": "key missed tenant id", "fix": "include tenant id in cache key"})
        self.assertRegex(saved["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$")
        cross = json.loads(self.jflow("learn", "demo", "--event", "inline", "--scope", "cross-repo", *LESSON))
        self.assertEqual((cross["scope"], "ref" in cross), ("cross-repo", False))

    # Row 3
    def test_learn_refuses_secrets_multiline_and_oversized_without_writing(self):
        head = self.git("rev-parse", "HEAD")
        cases = [("demo", ["--symptom", "leak " + SECRET], "secret-like"), ("demo", ["--ref", SECRET], "secret-like"),
                 ("demo", ["--event", SECRET], "secret-like"), ("demo", ["--bogus", SECRET], "secret-like"),
                 (SECRET, [], "secret-like"), ("demo", ["--ref", SECRET, "--ref", "check-1#1"], "secret-like"),
                 ("demo", ["--ref", "a", "--ref", "b"], "only once"),
                 ("demo", ["--cause", "two\nlines"], "one non-empty line"),
                 ("demo", ["--cause", "\nvalue\n"], "one non-empty line"),
                 ("demo", ["--fix", "  "], "one non-empty line"), ("demo", ["--ref", "a\nb"], "one non-empty line"),
                 ("demo", ["--fix", "too long " * 125], "byte cap")]
        for slug, extra, says in cases:
            with self.subTest(slug=slug[:4], extra=extra[:1], says=says):
                out = self.run_jflow("learn", slug, "--event", "fix", *LESSON, *extra)
                self.assertNotEqual(out.returncode, 0)
                self.assertIn(says, out.stderr)
                self.assertNotIn(SECRET, out.stdout + out.stderr)
                self.assertEqual(self.log(), "")
        out = self.run_jflow("learn", "nope", "--event", "fix", *LESSON)
        self.assertIn("spec.md", out.stderr)
        self.assertEqual(json.loads(self.jflow("learn", "demo", "--event", "fix", *LESSON, "--ref", head))["ref"], head)

    def test_learn_keeps_a_last_record_that_lacks_its_newline_whole(self):
        (self.run_dir / "run.jsonl").write_text('{"v": 1, "step": "spec"}')
        self.jflow("learn", "demo", "--event", "fix", *LESSON)
        self.assertEqual([r["step"] for r in map(json.loads, self.log().splitlines())], ["spec", "learning"])

    # Rows 7 and 8 of #61: the unrestricted control is test_learning_lines_survive_later_records
    def test_restricted_repo_refuses_only_a_human_correction_and_repeats_none_of_it(self):
        restrict(self.repo)
        out = self.run_jflow("learn", "demo", "--event", "correction", *PRIVATE)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("restricted memory policy", out.stderr)
        self.assertNotIn("Zebra", out.stdout + out.stderr)
        self.assertEqual(self.log(), "")
        self.jflow("learn", "demo", "--event", "inline", *LESSON)
        self.assertEqual(json.loads(self.log())["event"], "inline")

    def test_inherited_git_variables_cannot_carry_a_correction_past_the_restriction(self):
        sibling = self.repo.parent / (self.repo.name + "-sibling")
        self.addCleanup(shutil.rmtree, sibling)
        shutil.copytree(self.repo, sibling)
        restrict(self.repo)
        logs = [r / ".jflow/demo/run.jsonl" for r in (self.repo, sibling)]
        for named, env in ((self.repo, {"GIT_WORK_TREE": str(sibling)}), (sibling, {"GIT_WORK_TREE": str(self.repo)}),
                           (sibling, {"GIT_DIR": str(self.repo / ".git")}), (sibling, {})):
            with self.subTest(named=named.name, env=list(env)):
                out = subprocess.run([sys.executable, str(SCRIPT), "learn", "demo", "--event", "correction", *PRIVATE,
                                      "--repo", str(named)], capture_output=True, text=True, env=clean_env(env))
                self.assertEqual(out.returncode == 0, not env, out.stderr)  # the last case is the passing control
                self.assertEqual("Zebra" in out.stdout + out.stderr, not env)
                self.assertEqual([p.exists() for p in logs], [False, not env])

    # Row 4, file mode
    def test_record_fix_warns_until_a_learning_follows_the_newest_check(self):
        self.receipt(1, "BROKEN", "- 1. app.py: input -> crash -> ok. Evidence: run, boom")
        self.jflow("record", "demo", "check", *MODEL)
        first = self.run_jflow("record", "demo", "fix", *MODEL)
        self.assertEqual(first.returncode, 0)
        self.assertEqual(len(first.stderr.splitlines()), 1)
        self.assertIn("jflow.py learn", first.stderr)
        self.commit("check-1")
        (self.repo / "app.py").write_text("a = 2\n")
        self.commit("fix")
        self.receipt(2, "BROKEN", "- 1. app.py: input -> crash -> ok. Evidence: run, boom")
        self.jflow("record", "demo", "check", *MODEL)
        self.jflow("learn", "demo", "--event", "fix", *LESSON)
        second = self.run_jflow("record", "demo", "fix", *MODEL)
        self.assertEqual((second.returncode, second.stderr), (0, ""))
        self.assertEqual([r["step"] for r in map(json.loads, self.log().splitlines())],
                         ["check", "fix", "check", "learning", "fix"])

    # Row 5, file mode
    def test_learning_lines_survive_later_records_and_leave_summary_alone(self):
        self.jflow("record", "demo", "spec", *MODEL)
        (self.repo / "app.py").write_text("a = 2\n")
        self.commit("build")
        self.receipt(1, "PROVED", "- none")
        self.jflow("record", "demo", "check", *MODEL)
        before = json.loads(self.jflow("summary", "demo", "--json"))
        self.jflow("learn", "demo", "--event", "correction", *LESSON)
        self.assertEqual(json.loads(self.jflow("summary", "demo", "--json")), before)
        self.jflow("record", "demo", "check", *MODEL)
        self.jflow("record", "demo", "done", *MODEL)
        steps = [r["step"] for r in map(json.loads, self.log().splitlines())]
        self.assertEqual(steps, ["spec", "learning", "check", "done"])


class GitHub(unittest.TestCase):
    for name in ("setUp", "make_repo", "git", "head", "code", "load", "save", "ok", "file", "post", "spec",
                 "run_jflow", "fails", "dead", "calls", "box", "comments", "stage_and_branch"):
        locals()[name] = getattr(tl.LocalMode, name)
    next = tl.tg.GitHubMode.next

    def last(self, number):
        body = self.load()["comments"][str(number)][-1]["body"]
        self.assertTrue(body.startswith("<!-- jflow:record v1 sha="), body)
        return json.loads(body.split("```json\n", 1)[1].split("\n```", 1)[0])

    def learn(self, *args, **kw):
        return self.ok("learn", "#32", "--event", "fix", *LESSON, *args, **kw)

    def pr_open(self):
        self.stage_and_branch()
        self.ok("pr", "#32", "create", "--title", "jflow #32", local=True)
        self.dead(False)
        self.ok("sync", "#32")
        [pull] = [p["number"] for p in self.load()["pulls"] if p["head"] == "jflow/32"]
        return pull

    # Row 2
    def test_learn_posts_on_issue_then_pr_live_and_staged(self):
        self.ok("learn", "#32", "--event", "correction", *LESSON)
        self.assertEqual(self.last(32)["event"], "correction")
        pull = self.pr_open()
        self.learn()
        self.assertEqual(self.last(pull)["step"], "learning")
        self.ok("stage", "#32")
        self.dead()
        self.learn("--ref", "local", local=True)
        self.assertEqual(self.calls(), [])
        self.dead(False)
        self.ok("sync", "#32")
        self.assertEqual(self.last(pull)["ref"], "local")
        self.assertEqual(self.comments(pull), ["jflow:record", "jflow:record"])
        s = self.load()
        s["private"] = False
        self.save(s)
        self.git(self.repo, "config", "jflow.confirmPublicWrites", "true")
        self.assertIn("--confirmed", self.fails("learn", "#32", "--event", "fix", *LESSON))
        self.assertEqual(len(self.load()["comments"][str(pull)]), 2)
        self.learn("--confirmed")
        self.assertEqual(len(self.load()["comments"][str(pull)]), 3)

    # Row 7 of #61
    def test_restricted_correction_is_neither_queued_nor_sent(self):
        self.stage_and_branch()
        restrict(self.repo)
        for local in (True, False):
            with self.subTest(queued=local):
                err = self.fails("learn", "#32", "--event", "correction", *PRIVATE, local=local)
                self.assertIn("restricted memory policy", err)
                self.assertNotIn("Zebra", err)
                self.assertFalse((self.box() / "outbox.jsonl").exists())
                self.assertEqual(self.calls(), [])
        self.learn(local=True)
        self.assertTrue((self.box() / "outbox.jsonl").exists())

    def test_learn_refuses_a_missing_issue(self):
        self.assertIn("no jflow issue", self.fails("learn", "#99", "--event", "fix", *LESSON))

    # Rows 4 and 5, GitHub mode
    def test_staged_fix_nudge_and_learning_records_in_show_summary_next(self):
        self.pr_open()
        self.ok("stage", "#32")
        self.dead()
        sha = self.code()
        self.ok("record", "#32", "build", *MODEL, local=True)
        r1 = self.file("r1.md", tl.tg.receipt(1, sha))
        self.ok("record", "#32", "check", *MODEL, "--file", r1, local=True)
        first = self.run_jflow("record", "#32", "fix", *MODEL, local=True)
        self.assertEqual(first.returncode, 0)
        self.assertIn("jflow.py learn", first.stderr)
        self.learn(local=True)
        second = self.run_jflow("record", "#32", "fix", *MODEL, local=True)
        self.assertEqual((second.returncode, second.stderr), (0, ""))
        self.ok("record", "#32", "check", *MODEL, "--file", r1, local=True)
        self.ok("record", "#32", "done", *MODEL, local=True)
        self.dead(False)
        self.ok("sync", "#32")
        show = self.ok("show", "#32")
        self.assertIn('"step": "learning"', show.split("==> run.jsonl <==", 1)[1])
        self.assertNotIn("learning", self.ok("show", "#32", "--spec"))
        summary = json.loads(self.ok("summary", "#32", "--json"))
        self.assertEqual((summary["checks"], summary["fix_rounds"]), (1, 2))
        self.assertEqual(self.next("#32")["step"], None)


if __name__ == "__main__":
    unittest.main()
