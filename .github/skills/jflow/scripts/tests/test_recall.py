"""jflow.py recall: Proof rows 1 to 5 of #39."""
import json
import re
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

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


PRIVATE = {"ref": "/srv/zed/notes/zebra.md", "kind": "lesson", "layer": "zed-vault", "title": "Zebra title",
           "text": "Zebra text " * 40, "rev": "forged", "cut": "forged"}
PUBLIC = {"ref": "docs/a.md", "kind": "lesson", "layer": "repo", "title": "A", "text": "plain " * 100}
LEAKS = ("ebra", "zed", "forged", "docs/a.md", "plain plain", "qqq", "ppp")


def serve(root, *entries):
    (root / "entries.json").write_text(json.dumps({"entries": entries}))
    return {"command": [sys.executable, "-c", "import sys; print(open(sys.argv[1]).read())", str(root / "entries.json")]}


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
            self.assertEqual(set(r["entries"][0]), {"ref", "kind", "layer", "tokens", "rev", "cut"})
            self.assertEqual(r["status"], "ok")
        self.assertEqual({e["layer"] for e in recs[0]["entries"]}, {"factory", "repo", "upstream"})
        self.assertEqual(recs[0]["tokens"], 4000)  # the last entry is cut to fit exactly
        self.assertEqual([e["rev"] for e in fix["entries"]], [e["ref"] for e in recs[3]["entries"]])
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
        self.assertEqual((json.loads(self.saved.read_text())["person"], "person" in self.log()[1]), ("bo", False))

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
        self.assertTrue(SHA in out.stdout and f"docs/{SHA}.md" in out.stdout and self.log(repo=deep)[0]["entries"])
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
        self.assertEqual((len(self.log()[0]["entries"]), "a.md#b" in out.stdout), (1, True))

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

    def main(self, *args, ok=True):
        import jflow  # in this process: much faster than a new one
        env = mock.patch.dict("os.environ", clean_env(), clear=True)
        with env, redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            try:
                code = jflow.main([*args, "--repo", str(self.repo)])
            except SystemExit as stop:
                code = stop.code
        self.assertEqual(not code, ok, (code, err.getvalue()))
        return out.getvalue(), err.getvalue() + str(code)

    def look(self, step="build", *extra):
        out = self.main("recall", "demo", "--step", step, "--query", "qqq", "--json", *extra)[0]
        return [e["rev"] for e in json.loads(out)["entries"]]

    def decide(self, step, what, rev, *evidence, ok=True):
        before = self.log()
        out, err = self.main("recall", "demo", "--step", step, "--decide", what, "--rev", rev,
                             *(("--evidence", *evidence) if evidence else ()), ok=ok)
        self.assertTrue(ok or (self.log(), out) == (before, "") and not any(v in err for v in (rev, *evidence)), err)
        return err

    def lessons(self):
        return json.loads(self.main("recall", "demo", "--status", "--json")[0])["lessons"]

    def begin(self):
        config(self.repo / ".jflow/config.json", serve(self.repo, PUBLIC, PRIVATE))
        with (self.run_dir / "spec.md").open("a") as f:
            f.write(f"\n## Accepted\n- Row 1 · a miss · \"fine\" · 2026-12-30 · {self.git('rev-parse', 'HEAD')}\n")
        (self.run_dir / "receipts/.keep").touch()
        revs = self.look("build", "--budget", "200")
        self.commit("build")
        return (self.git("rev-parse", "HEAD"), *revs)

    def test_a_decision_names_one_revision_and_real_evidence(self):  # rows 1, 3 and 4 of #62
        head, whole, cut = self.begin()
        self.assertEqual([e["cut"] for e in self.log()[0]["entries"]], [False, True])
        seen = {whole, cut, *self.look("build", "--budget", "190")}
        for change in ({"title": "B"}, {"text": "other"}):
            serve(self.repo, dict(PUBLIC, **change))
            seen.update(self.look())
        self.assertRegex(" ".join(seen), r"^(lrev-[0-9a-f]{16} ?){5}$")
        self.assertEqual({(x["state"], x["credit"]) for x in self.lessons()}, {("retrieved_only", 0)})
        for step, what, *evidence in (("check", "used", "row:1"), ("build", "used"), ("build", "confirmed", "row:1")):
            self.decide(step, what, whole, *evidence, ok=False)  # the first has no check record yet
        self.receipt(1, "BROKEN", "- 1. app.py: input -> crash -> ok. Evidence: run, boom")
        self.jflow("record", "demo", "check", *tlearn.MODEL)
        for rev in ("lrev-" + "0" * 16, "zebra-" + SECRET):
            self.assertIn("--rev", self.decide("build", "used", rev, "row:1", ok=False))
        for bad in ("row:3", "row:01", "check-1#2", "check-2#1", "commit:" + SHA, "zebra " + SECRET,
                    "commit:" + self.git("rev-list", "--max-parents=0", "HEAD")):
            self.assertIn("--evidence", self.decide("build", "used", whole, bad, ok=False))
        for evidence in ("row:1", "check-1#1", "commit:" + head[:8], "commit:" + head):  # the last is a retry
            self.decide("build", "used", whole, evidence)
        self.assertEqual([(r["step"], r["attempt"], r["evidence"], r["entries"]) for r in self.log() if "rev" in r],
                         [("retrieval", "build-0", e, []) for e in ("row:1", "check-1#1", "commit:" + head)])
        self.assertRegex(self.main("recall", "demo", "--status")[0], r"(?s)never that a lesson went unused.*not enough")
        for step, what in (("fix", "superseded"), ("build", "rejected_outdated"), ("build", "retrieved_only")):
            self.decide(step, what, whole)
            self.assertIn((step, what, 0), [(str(x["attempt"])[:-2], x["state"], x["credit"]) for x in self.lessons()])
        text = (log := self.run_dir / "run.jsonl").read_text()
        self.assertEqual(([w for w in LEAKS if w in text], '"layer": "private"' in text), ([], True))
        path = self.repo / ".git/jflow-recall/slug-demo.json"
        self.assertEqual([p.stat().st_mode & 0o777 for p in (path.parent, path)], [0o700, 0o600])
        saved = json.loads(path.read_text())
        self.assertEqual((set(saved), set(saved["revs"])), ({"key", "revs"}, seen))
        self.assertEqual(saved["revs"][cut], {"ref": PRIVATE["ref"], "kind": "lesson", "layer": "zed-vault", "cut": True})
        old = {"step": "retrieval", "status": "ok", "for_step": "build", "entries": [{"ref": "old.md", "kind": "lesson"}]}
        log.write_text(text + json.dumps(old) + "\n")
        self.assertEqual([x["state"] for x in self.lessons() if x["ref"] == "old.md"], ["unknown"])
        for mode, bad in ((0o600, {}), (0, {}), (0o600, {cut: {}}), (0o600, {cut: dict(saved["revs"][cut], ref=[7])})):
            path.write_text(text := json.dumps(bad and dict(saved, revs={**saved["revs"], **bad})))
            path.chmod(mode)
            self.assertIn("map not saved", self.main("recall", "demo", "--step", "build", "--query", "q")[1])
            self.assertEqual({(x["state"], x["credit"]) for x in self.lessons()}, {("unknown", 0)})
            path.chmod(0o600)
            self.assertEqual(path.read_text(), text)

    # Row 2 of #62. Each letter is one command, run in order from a fresh build commit.
    def test_only_a_check_that_reread_the_lesson_verifies_a_claim(self):
        head, rev, other = self.begin()
        commit, defect = "commit:" + head, "- 1. app.py%s: in -> crash -> ok. Evidence: run, boom"

        def check(op):  # b is a broken check-1, d a check-2 that carries its defect; c and h edit the recorded receipt, q and p quote a verdict
            if op in "2d":  # a second check needs a note newer than the first receipt
                self.commit("check-1")
                (self.run_dir / "notes.md").write_text("answered\n")
                self.commit("notes")
            found = {"b": defect % "", "d": defect % ", carried from check-1"}.get(op, "- none")
            verdict = {"a": "ACCEPTED", "q": "ACCEPTED", "b": "BROKEN", "c": "BROKEN"}.get(op, "PROVED")
            self.receipt(1 + (op in "2d"), verdict, found, self.git("rev-parse", "HEAD")[:7])
            rewrite("receipts/check-1.md", r"\Z", {"q": "```\n| 1 | PROVED | x |\n```\n", "p": "| 1 | BROKEN | x |\n"}.get(op, ""))
            self.main("record", "demo", "check", *tlearn.MODEL)
            rewrite("receipts/check-1.md", *{"c": ("BROKEN", "PROVED"), "h": ("check-1", "check-2")}.get(op, ("", "")))

        def rewrite(name, old, new):
            (path := self.run_dir / name).write_text(re.sub(old, new, path.read_text(), count=1))

        def act(op):
            if op in "UuKxow":  # x and o are refused, o names another lesson and w other evidence
                said = {"U": ("build", "used"), "u": ("check", "used")}.get(op, ("check", "confirmed"))
                self.decide(*said, other if op == "o" else rev, "row:2" if op == "w" else evidence, ok=op not in "xo")
            elif op in "SBFD":
                self.main("record", "demo", {"S": "spec", "B": "build", "F": "fix", "D": "done"}[op], *tlearn.MODEL)
            else:
                {"L": lambda: self.look("check", "--budget", "200"),
                 "s": lambda: rewrite("receipts/check-1.md", r"(?s)BROKEN(.*?)PROVED", r"PROVED\1BROKEN"),  # equal totals
                 "t": lambda: rewrite("receipts/check-1.md", r"\Z", " \t\n"),
                 "z": lambda: rewrite("run.jsonl", r', "receipt_sha256": "[0-9a-f]{64}"', ""),
                 "n": lambda: self.receipt(2, "PROVED", "- none"),  # not recorded yet
                 "M": lambda: self.git("commit", "-q", "--allow-empty", "-m", "later"),
                 "N": lambda: self.assertIn('"step": "done"', self.main("next", "demo", "--json")[0])
                 }.get(op, lambda: check(op))()

        for ops, evidence, proven in (
                ("UL1K", "row:1", 1), ("UL1KNDM", "row:1", 1), ("UL1K", commit, 1), ("bUL2K", "check-1#1", 1),
                ("bULdK", commit, 0), ("ULqK", commit, 0), ("ULpK", commit, 1), *((ops, "row:1", 0) for ops in (
                    "U UL1ND U1xND LU1x UL12x UL1K1 UL1K2 UL1u L1u L1x UL1ow ULbK ULaK UL1MK USL1x UL1KS UL1SULx"
                    " UL1KF UL1KB U1LF2x U1LF1x U1FLx ULhK ULcK ULbsK ULbKs UL1zKND UL1Kn ULqK UL1tK UL1Kt").split())):
            with self.subTest(ops=ops, evidence=evidence[:6]):
                self.git("reset", "-q", "--hard", head)
                self.git("clean", "-fdq", ".jflow")
                list(map(act, ops))
                claims = [x for x in self.lessons() if x["decision"] == "used"]
                at = self.git("rev-parse", "HEAD") if "2" in ops else head
                self.assertEqual([(x["verified_at"], x["credit"], "rule" in x) for x in claims],
                                 [(at, 1, False)] if proven else [(None, 0, True)] * len(claims))
        import jflow_feedback  # record check refuses a repeated row, so only a direct call reaches it
        self.assertFalse(jflow_feedback.passed("row:1", 1, "| 1 | BROKEN | x |\n| 1 | PROVED | x |\n", ""))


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
        self.assertEqual((self.last(32)["for_step"], "person" in self.last(32)), ("spec", False))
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
        self.ok("recall", "#32", "--status")  # read-only: no public-write prompt

    def test_staged_feedback_syncs_once_and_leaks_nothing(self):  # rows 2, 3 and 4 of #62
        pull, url = self.pr_open(), "https://github.com/o/r/issues/32"
        self.ok("stage", "#32")
        self.dead()
        look = ("--query", "qqq", "--config", config(self.tmp / "k.json", serve(self.tmp, PRIVATE)), "--json")
        [entry] = json.loads(self.ok("recall", url, "--step", "spec", "--person", "ppp", *look, local=True))["entries"]
        self.assertEqual((entry["ref"], entry["title"], entry["layer"]), (PRIVATE["ref"], "Zebra title", "zed-vault"))
        used = ("recall", "#32", "--step", "build", "--decide", "used", "--rev", entry["rev"], "--evidence")
        self.ok(*used, "row:1", local=True)
        before = (outbox := self.repo / ".git/jflow/32/outbox.jsonl").read_text()
        self.ok(*used, "row:1", local=True)
        self.assertNotIn("zebra", self.fails(*used, "zebra", local=True))
        self.assertEqual((outbox.read_text(), before.count("retrieval"), self.calls()), (before, 2, []))
        self.dead(False)
        self.save(dict(self.load(), posts=0, lose_post=2))  # GitHub saves the feedback, but its reply is lost
        self.fails("sync", "#32")
        self.ok("sync", "#32")
        self.assertEqual((self.comments(pull), self.last(pull)["status"]), (["jflow:record"] * 2, "feedback"))
        self.assertEqual([p.name for p in (self.repo / ".git/jflow-recall").iterdir()], ["issue-32.json"])
        self.assertNotIn("retrieval", self.ok("show", "#32", "--spec"))
        self.ok("recall", "#32", "--step", "check", *look)
        self.ok("stage", "#32")
        self.ok("record", "#32", "check", *tlearn.MODEL, "--file", self.file("r.md", tl.tg.receipt(1, self.code())), local=True)
        self.ok("sync", "#32")
        body = self.state.read_text().replace(r'\n"', '"')  # GitHub may drop the final newline and return other line ends
        self.state.write_text(body.replace(r"\n", r"\r\n"))
        self.ok("recall", "#32", "--step", "check", "--decide", "confirmed", *used[6:], "row:1")
        self.assertIn(f"verified at {self.head()}", self.ok("recall", url, "--status"))
        self.ok("stage", "#32")
        self.ok("pr", "#32", "push", local=True)
        self.fails("sync", "#32", env={"GITLEAKS_EXIT": "1"})  # stops at the push, so no queued item has "seen"
        for now, before_status in ((True, ()), (False, ()), (False, ("sync", "#32")), (True, ("stage", "#32"))):
            before_status and self.ok(*before_status)
            self.assertEqual("verified at" in self.ok("recall", url, "--status", local=now), bool(before_status))
        self.post(pull, "receipt", tl.tg.receipt(1, self.head()), n=1)  # corrected, but its record is still to come
        self.assertNotIn("verified at", self.ok("recall", url, "--status"))
        self.assertEqual([w for w in LEAKS if w in json.dumps(self.load()["comments"]) + before], [])


if __name__ == "__main__":
    unittest.main()
