"""jflow.py recall: Proof rows 1 to 5 of #39."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

from env_helper import clean_env
import test_jflow as fixture
import test_learn as tlearn
import test_local as tl

SCRIPT = fixture.SCRIPT
sys.path.insert(0, str(SCRIPT.parent))
SECRET = "sk-ant-" + "a1" * 20
SHA = "0123456789abcdef0123456789abcdef01234567"
# A provider stub: argv[1] picks its behaviour, argv[2] is where it saves the request it read.
STUB = r'''
import json, sys
mode, saved = sys.argv[1], sys.argv[2]
open(saved, "w").write(sys.stdin.read())
if mode == "fail":
    sys.exit(1)
if mode == "garbage":
    sys.exit(print("not json"))
kinds = ["research", "raw", "lesson", "memory", "preference"] * 3
sha = "0123456789abcdef0123456789abcdef01234567"
refs = {"sha": [sha, f"docs/{sha}.md"]}
print(json.dumps({"entries": [{"ref": refs.get(mode, [f"docs/{k}.md#part-{i}"] * 2)[i % 2], "kind": k,
                               "layer": ("factory", "repo", "upstream")[i % 3], "title": f"{k} {i}",
                               "text": "body " * 400} for i, k in enumerate(kinds)]}))
'''


def provider(test, root, mode="ok"):
    stub = root / "stub.py"
    stub.write_text(STUB)
    test.saved = root / "request.json"
    return {"command": [sys.executable, str(stub), mode, str(test.saved)]}


def config(path, knowledge):
    path.write_text(json.dumps({"schema_version": 1, "knowledge": knowledge}))
    return str(path)


class FileMode(unittest.TestCase):
    setUp, tearDown = fixture.RunRecord.setUp, fixture.RunRecord.tearDown
    git, commit, jflow, receipt = (fixture.RunRecord.git, fixture.RunRecord.commit, fixture.RunRecord.jflow,
                                   fixture.RunRecord.receipt)

    def run_jflow(self, *args, repo=None):
        return subprocess.run([sys.executable, str(SCRIPT), *args, "--repo", str(repo or self.repo)],
                              capture_output=True, text=True, env=clean_env())

    def knows(self, mode="ok", repo=None):
        repo = repo or self.repo
        config(repo / ".jflow/config.json", provider(self, repo, mode))

    def log(self, slug="demo", repo=None):
        p = (repo or self.repo) / ".jflow" / slug / "run.jsonl"
        return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []

    # Row 1
    def test_each_step_gets_its_kinds_and_budget_and_one_record(self):
        self.knows()
        outs = {s: self.jflow("recall", "demo", "--step", s, "--query", "jflow") for s in ("spec", "build", "check")}
        fix = json.loads(self.jflow("recall", "demo", "--step", "fix", "--query", "defect", "--json"))
        self.assertTrue(outs["spec"].split("\n## ", 1)[1].startswith("preference"))
        for s in ("build", "check"):
            self.assertNotRegex(outs[s], r"(?m)^(research|raw|preference) ·")
        self.assertEqual({e["kind"] for e in fix["entries"]}, {"lesson", "memory"})
        recs = self.log()
        self.assertEqual([(r["step"], r["for_step"]) for r in recs],
                         [("retrieval", s) for s in ("spec", "build", "check", "fix")])
        self.assertEqual([r["budget"] for r in recs], [4000, 1500, 1500, 1500])
        for r in recs:
            self.assertEqual(r["tokens"], sum(e["tokens"] for e in r["entries"]))
            self.assertLessEqual(r["tokens"], r["budget"])
            self.assertEqual(set(r["entries"][0]), {"ref", "kind", "layer", "tokens"})
            self.assertEqual(r["status"], "ok")
        self.assertEqual({e["layer"] for e in recs[0]["entries"]}, {"factory", "repo", "upstream"})
        self.assertEqual(recs[0]["tokens"], 4000)  # the last entry is cut to fit exactly
        self.assertEqual([e["ref"] for e in fix["entries"]], [e["ref"] for e in recs[3]["entries"]])
        self.assertNotIn("body body", (self.run_dir / "run.jsonl").read_text())
        request = json.loads(self.saved.read_text())
        self.assertEqual(request, {"v": 1, "step": "fix", "kinds": ["lesson", "memory"], "query": "defect",
                                   "budget": 1500, "repo": str(self.repo.resolve()), "person": None})

    def test_budget_flag_and_config_budgets_override_the_default(self):
        k = provider(self, self.repo)
        config(self.repo / ".jflow/config.json", dict(k, budgets={"build": 600}, person="bo"))
        self.jflow("recall", "demo", "--step", "build", "--query", "q")
        self.jflow("recall", "demo", "--step", "spec", "--query", "q", "--budget", "50")
        self.assertEqual([(r["budget"], r["tokens"]) for r in self.log()], [(600, 600), (50, 50)])
        self.assertEqual((self.log()[1]["person"], "person" in self.log()[0]), ("bo", False))

    # Row 2
    def test_no_knowledge_or_null_override_is_silent_and_bad_config_fails(self):
        self.assertEqual(self.jflow("recall", "demo", "--step", "spec", "--query", "x"), "")
        self.jflow("seat", "spec")
        self.knows()
        off = config(self.repo.parent / "off.json", None)
        self.assertEqual(self.jflow("recall", "demo", "--step", "spec", "--query", "x", "--config", off), "")
        self.assertEqual(self.log(), [])
        good = provider(self, self.repo)["command"]
        for bad in ({"command": good, "extra": 1}, {"command": "stub.py"}, {"command": []},
                    {"command": good, "budgets": {"spec": 0}}, {"command": good, "budgets": {"done": 5}},
                    {"command": good, "person": "a\nb"}, "on"):
            with self.subTest(bad=bad):
                config(self.repo / ".jflow/config.json", bad)
                for args in (("recall", "demo", "--step", "spec", "--query", "x"), ("seat", "spec")):
                    out = self.run_jflow(*args)
                    self.assertNotEqual(out.returncode, 0)
                    self.assertIn("knowledge", out.stderr)
                self.assertEqual(self.log(), [])

    # Row 4
    def test_secrets_and_bad_input_are_refused_and_providers_fail_softly(self):
        deep = Path(self.tmp.name) / ("d" * 45) / "repo"
        deep.mkdir(parents=True)
        for args in (("init", "-q"), ("-c", "user.email=t@x", "-c", "user.name=t", "commit", "-q", "--allow-empty",
                                      "-m", "base")):
            subprocess.run(["git", "-C", str(deep), *args], check=True, capture_output=True, env=clean_env())
        (deep / ".jflow").mkdir()
        self.knows("sha", repo=deep)
        for extra, says in ((["--query", "leak " + SECRET], "secret-like"),
                            (["--query", "q", "--person", SECRET], "secret-like"),
                            (["--query", "two\nlines"], "one non-empty line"),
                            (["--query", "q", "--person", "bo", "--step", "build"], "only with --step spec"),
                            (["--query", "q", "--budget", "0"], "positive")):
            with self.subTest(extra=extra[:2]):
                out = self.run_jflow("recall", "demo", "--step", "spec", *extra, repo=deep)
                self.assertNotEqual(out.returncode, 0)
                self.assertIn(says, out.stderr)
                self.assertNotIn(SECRET, out.stdout + out.stderr)
                self.assertEqual(self.log(repo=deep), [])
        out = self.run_jflow("recall", "demo", "--step", "build", "--query", "q", repo=deep)
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.assertEqual({e["ref"] for e in self.log(repo=deep)[0]["entries"]}, {SHA, f"docs/{SHA}.md"})
        for mode in ("fail", "garbage", "missing", "nul"):
            with self.subTest(mode=mode):
                self.knows(mode)
                if mode in ("missing", "nul"):
                    name = "no-such-provider" if mode == "missing" else "provider\0name"
                    config(self.repo / ".jflow/config.json", {"command": [str(self.repo / name)]})
                out = self.run_jflow("recall", "demo", "--step", "check", "--query", "q", "--json")
                self.assertEqual((out.returncode, out.stdout), (0, ""))
                self.assertEqual(len(out.stderr.splitlines()), 1)
                self.assertIn("knowledge provider failed", out.stderr)
                r = self.log()[-1]
                self.assertEqual((r["status"], r["entries"], r["tokens"]), ("error", [], 0))
                self.assertTrue(r["error"])

    def test_secret_like_entry_refs_are_dropped(self):
        stub = self.repo / "leaky.py"
        stub.write_text("import json\nprint(json.dumps({'entries': [{'ref': %r, 'kind': 'lesson', 'layer': 'repo',"
                        " 'title': 't', 'text': 'x'}, {'ref': 'a.md#b', 'kind': 'lesson', 'layer': 'repo',"
                        " 'title': 't', 'text': 'y'}]}))\n" % ("notes/" + SECRET))
        config(self.repo / ".jflow/config.json", {"command": [sys.executable, str(stub)]})
        out = self.run_jflow("recall", "demo", "--step", "fix", "--query", "q")
        self.assertIn("dropped 1", out.stderr)
        self.assertNotIn(SECRET, out.stdout + (self.run_dir / "run.jsonl").read_text())
        self.assertEqual([e["ref"] for e in self.log()[0]["entries"]], ["a.md#b"])

    def test_a_slow_provider_times_out_softly(self):
        import jflow_recall
        self.addCleanup(setattr, jflow_recall, "TIMEOUT", jflow_recall.TIMEOUT)
        jflow_recall.TIMEOUT = 0.2
        got = jflow_recall.ask([sys.executable, "-c", "import time; time.sleep(5)"], {}, self.repo)
        self.assertEqual(got, (None, "timed out after 0.2 s"))

    # Row 5, file mode
    def test_records_survive_a_later_spec_and_leave_the_fix_nudge(self):
        self.knows()
        early = self.repo / ".jflow/early"
        self.jflow("recall", "early", "--step", "spec", "--query", "q")
        (early / "spec.md").write_text((self.run_dir / "spec.md").read_text())
        self.jflow("record", "early", "spec", *tlearn.MODEL)
        self.assertEqual([r["step"] for r in self.log("early")], ["retrieval", "spec"])
        self.receipt(1, "BROKEN", "- 1. app.py: input -> crash -> ok. Evidence: run, boom")
        self.jflow("record", "demo", "check", *tlearn.MODEL)
        self.jflow("recall", "demo", "--step", "fix", "--query", "q")
        fix = self.run_jflow("record", "demo", "fix", *tlearn.MODEL)
        self.assertIn("jflow.py learn", fix.stderr)
        self.assertEqual([r["step"] for r in self.log()], ["check", "retrieval", "fix"])


class GitHub(unittest.TestCase):
    for name in ("setUp", "make_repo", "git", "head", "code", "load", "save", "ok", "file", "post", "spec",
                 "run_jflow", "fails", "dead", "calls", "comments", "stage_and_branch"):
        locals()[name] = getattr(tl.LocalMode, name)
    last, pr_open, next = tlearn.GitHub.last, tlearn.GitHub.pr_open, tlearn.GitHub.next

    def recall(self, step, *extra, **kw):
        return self.ok("recall", "#32", "--step", step, "--query", "q", "--config", self.cfg, *extra, **kw)

    # Rows 3 and 5, GitHub mode
    def test_recall_posts_on_issue_then_pr_live_and_staged(self):
        s = self.load()
        s["issues"]["32"]["assignees"] = [{"login": "alice"}]
        self.save(s)
        self.cfg = config(self.tmp / "k.json", provider(self, self.tmp))
        before = (json.loads(self.ok("summary", "#32", "--json")), self.next("#32"))
        self.recall("spec")
        self.assertEqual(json.loads(self.saved.read_text())["person"], "alice")
        self.assertEqual((self.last(32)["for_step"], self.last(32)["person"]), ("spec", "alice"))
        self.assertEqual((json.loads(self.ok("summary", "#32", "--json")), self.next("#32")), before)
        pull = self.pr_open()
        self.recall("build")
        self.assertEqual(self.last(pull)["for_step"], "build")
        self.ok("stage", "#32")
        self.dead()
        self.recall("spec", local=True)
        self.assertEqual(json.loads(self.saved.read_text())["person"], "alice")
        self.recall("check", local=True)
        self.assertEqual(self.calls(), [])
        self.dead(False)
        self.ok("sync", "#32")
        self.assertEqual(self.last(pull)["for_step"], "check")
        self.assertEqual(self.comments(pull), ["jflow:record"] * 3)
        show = self.ok("show", "#32")
        self.assertEqual(show.split("==> run.jsonl <==", 1)[1].count('"step": "retrieval"'), 4)
        self.assertNotIn("retrieval", self.ok("show", "#32", "--spec"))
        s = self.load()
        s["private"] = False
        self.save(s)
        self.git(self.repo, "config", "jflow.confirmPublicWrites", "true")
        self.saved.unlink()
        self.assertIn("--confirmed", self.fails("recall", "#32", "--step", "build", "--query", "q", "--config", self.cfg))
        self.assertEqual((len(self.load()["comments"][str(pull)]), self.saved.exists()), (3, False))
        self.recall("build", "--confirmed")
        self.assertEqual(len(self.load()["comments"][str(pull)]), 4)


if __name__ == "__main__":
    unittest.main()
