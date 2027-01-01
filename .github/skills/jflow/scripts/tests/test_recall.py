"""jflow.py recall: Proof rows 1 to 5 of #39."""
import hashlib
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
MEMORY = {"ref": "memory/m.md", "kind": "memory", "layer": "repo", "title": "M", "text": "plain"}
LEAKS = ("ebra", "zed", "forged", "docs/a.md", "plain plain", "qqq", "ppp")


def serve(root, *entries):
    (root / "entries.json").write_text(json.dumps({"entries": entries}))
    return {"command": [sys.executable, "-c", "import sys; print(open(sys.argv[1]).read())", str(root / "entries.json")]}


def view(self, status):
    """The lessons --status shows, once both of its outputs say that nothing is credited."""
    s, text = json.loads(raw := status("--json")), status()
    self.assertEqual((s["credit"], s["credit_status"], {x["credit"] for x in s["lessons"]}), (0, "not_evaluated", {0}))
    self.assertNotIn("verified", text + raw)
    self.assertLessEqual({x["state"] for x in s["lessons"] if x["decision"] is None}, {"unknown"})
    self.assertEqual(text.count("no credit is evaluated or awarded"), 1)
    self.assertEqual(text.count("no credit awarded"), [x["decision"] for x in s["lessons"]].count("confirmed"))
    return s["lessons"]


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
        self.assertEqual(json.loads(self.saved.read_text()), {
            "v": 1, "step": "fix", "kinds": ["lesson", "memory"], "query": "defect", "budget": 1500, "repo": str(self.repo.resolve()), "person": None})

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
                    config(self.repo / ".jflow/config.json", {"command": [str(self.repo / {"missing": "none", "nul": "a\0b"}[mode])]})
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
        with mock.patch.object(jflow_recall, "TIMEOUT", 0.2):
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
        return view(self, lambda *form: self.main("recall", "demo", "--status", *form)[0])

    def begin(self):
        config(self.repo / ".jflow/config.json", serve(self.repo, PUBLIC, PRIVATE))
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
        self.assertEqual({x["state"] for x in self.lessons()}, {"unknown"})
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
        self.assertIn("never that a lesson went unused", self.main("recall", "demo", "--status")[0])
        for step, what in (("fix", "superseded"), ("build", "rejected_outdated"), ("build", "no_change")):
            self.decide(step, what, whole)
            self.assertIn((step, what), [(str(x["attempt"])[:-2], x["state"]) for x in self.lessons()])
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
            self.assertEqual({x["state"] for x in self.lessons()}, {"unknown"})
            path.chmod(0o600)
            self.assertEqual(path.read_text(), text)

    def test_batch_decisions_layer_status_and_reminders(self):  # rows 1 and 3 of #79
        config(self.repo / ".jflow/config.json", serve(self.repo, dict(PUBLIC, layer="factory"), MEMORY, PRIVATE))
        (self.run_dir / "receipts/.keep").touch()
        lesson, page, private = self.look()
        self.commit("build")
        good, log = f"{lesson}:used:row:1", self.run_dir / "run.jsonl"

        def batch(step, *items, ok=True):
            before, flags = log.read_text(), [x for i in items for x in (i.split("=") if i[:2] == "--" else ("--decide", i))]
            out, err = self.main("recall", "demo", "--step", step, *flags, ok=ok)
            self.assertTrue(len(out.splitlines()) == ok * len(items) and (ok or log.read_text() == before and not re.search("lrev-|zebra", err)), err)

        def nudges(count, step, *args):
            err = self.main(*args)[1]  # ends with the exit code
            self.assertRegex(err, rf"^jflow: {count} recalled entr[^\n]* demo --step {step} --decide 'REV:no_change\|[^\n]*\n0$" if count else "^0$")
            self.assertNotRegex(err, "lrev-|memory/|ebra|zed")
            count and self.assertEqual([x["attempt"][:-2] for x in self.lessons() if x["decision"] is None].count(step), count)  # the status rows

        nudges(3, "build", "record", "demo", "build", *tlearn.MODEL)
        for bad in (["zebra"], [page], [f"{lesson}:no_change"], ["zebra:no_change"], [f"{page}:used"], [f"{page}:used:"],
                    [f"{page}:no_change:zebra"], [f"{page}:confirmed:row:1"], [f"{page}:retrieved_only"], ["--rev=" + page]):
            batch("build", good, *bad, ok=False)
        batch("build", good)  # a partly posted batch, then the whole one twice
        nudges(2, "build", "record", "demo", "build", *tlearn.MODEL)
        [batch("build", good, f"{page}:no_change", f"{private}:superseded") for _ in range(2)]
        self.assertEqual([(r["attempt"], r["rev"], r["decision"]) for r in self.log() if "rev" in r],
                         [("build-0", *x) for x in ((lesson, "used"), (page, "no_change"), (private, "superseded"))])
        nudges(0, "build", "record", "demo", "build", *tlearn.MODEL)
        self.look("check")
        self.receipt(1, "PROVED", "- none")
        nudges(0, "check", "record", "demo", "check", *tlearn.MODEL)
        nudges(3, "check", "next", "demo")
        for quiet in (["--json"], ["--ask"], ["--config", config(self.repo.parent / "off.json", None)]):
            nudges(0, "check", "next", "demo", *quiet)
        with mock.patch("jflow_feedback.seats", side_effect=RuntimeError):
            nudges(0, "check", "next", "demo")
        batch("check", f"{lesson}:confirmed:row:1", f"{page}:rejected_outdated")
        self.assertEqual([(x["layer"], x["state"]) for x in self.lessons()], [
            ("factory", "used"), ("factory", "confirmed"), ("repo", "no_change"), ("repo", "rejected_outdated"), ("zed-vault", "superseded"), ("zed-vault", "unknown")])
        self.assertIn(f"{page} · repo · memory/m.md · build-0 · no_change\n", self.main("recall", "demo", "--status")[0])
        nudges(1, "check", "next", "demo")
        batch("check", f"{private}:no_change")
        nudges(0, "check", "next", "demo")
        self.look("fix")
        self.main("learn", "demo", "--event", "fix", *tlearn.LESSON)
        nudges(3, "fix", "record", "demo", "fix", *tlearn.MODEL)

    # Row 2 of #62. Each letter is one command, run in order from a fresh build commit.
    def test_a_confirmation_needs_its_own_lookup_and_awards_nothing(self):
        head, rev, other = self.begin()
        receipt, log = self.run_dir / "receipts/check-1.md", self.run_dir / "run.jsonl"
        says = {"U": ("build", "used"), "u": ("check", "used"), "r": ("check", "no_change"),
                "n": ("build", "no_change"), "f": ("fix", "no_change"), "s": ("fix", "superseded")}
        steps = {"S": "spec", "F": "fix", "D": "done", "1": "check", "2": "check", "b": "check"}

        def act(op):
            if op == "2":  # a second check needs a note newer than the first receipt
                self.commit("check-1")
                (self.run_dir / "notes.md").write_text("answered\n")
                self.commit("notes")
            if op in "12b":
                found = ("BROKEN", "- 1. app.py: in -> crash -> ok. Evidence: run, boom") if op == "b" else ("PROVED", "- none")
                self.receipt(1 + (op == "2"), *found)
            if op in steps:
                self.main("record", "demo", steps[op], *tlearn.MODEL)
            elif op in "UurnfsKxo":  # x and o are refused, and o names another lesson
                self.decide(*says.get(op, ("check", "confirmed")), other if op == "o" else rev, evidence, ok=op not in "xo")
            else:  # z leaves an older check record
                {"L": lambda: self.look("check", "--budget", "200"), "l": lambda: self.look("fix", "--budget", "200"),
                 "N": lambda: self.assertIn('"step": "done"', self.main("next", "demo", "--json")[0]),
                 "z": lambda: log.write_text(re.sub(r', "receipt_sha256": "[0-9a-f]{64}"', "", log.read_text()))}[op]()

        for states, runs in (
                ("used", "U1x U1LF1x U1FLx UL1SULx"), ("used check-1", "UL1ND LU1x UL12x UL1o U1LF2x"), ("used build-0", "1uLx"),
                ("used check-2", "UL1KL2"), ("used confirmed check-1", "UL1L2K"), ("used confirmed fix-1", "UL1KllF"), ("check-1", "USL1x"),
                ("used", "UL1K2"), ("unknown", "UL1KS"), ("no_change check-1", "UnL1x"), ("used no_change confirmed", "UfL1K"),
                ("used superseded check-1", "UsL1x"), ("used no_change", "UL1Kr"), ("used confirmed", "cUL1K bUL2K UL1K UL1zKND UL1KND")):
            for ops in runs.split():
                evidence = {"c": "commit:" + head, "b": "check-1#1"}.get(ops[0], "row:1")
                with self.subTest(ops=ops):
                    self.git("reset", "-q", "--hard", head)
                    self.git("clean", "-fdq", ".jflow")
                    list(map(act, ops.lstrip("c")))
                    self.assertEqual([x["decision"] or x["attempt"] or x["state"] for x in self.lessons() if x["rev"] == rev], states.split())
        look, claim, reread, check, confirmed, done = self.log()  # a finished run keeps all that a later evaluation needs
        self.assertEqual([(r["for_step"], rev in str(r["entries"])) for r in (look, reread)], [("build", True), ("check", True)])
        self.assertEqual([[r[k] for k in ("attempt", "decision", "evidence", "sha")] for r in (claim, confirmed)],
                         [["build-0", "used", "row:1", head], ["check-1", "confirmed", "row:1", head]])
        sha = hashlib.sha256((text := receipt.read_bytes())[:-1]).hexdigest()
        self.assertEqual([check[k] for k in ("n", "sha", "receipt_sha256")], [1, head, sha])
        marks = [receipt.write_bytes(b) and self.main("record", "demo", "check", *tlearn.MODEL) and self.log()[-1]["receipt_sha256"]
                 for b in (text, text.replace(b"\n", b"\r\n"), text[:-1], text[:-1] + b" \n", text[:-1] + b"\r",
                           text.replace(b"\n", b"\r", 1))]
        self.assertEqual([marks.index(m) for m in marks], [0, 0, 0, 3, 4, 5])


class GitHub(unittest.TestCase):
    for name in ("setUp", "make_repo", "git", "head", "code", "load", "save", "ok", "file", "post", "spec",
                 "run_jflow", "fails", "dead", "calls", "box", "comments", "stage_and_branch"):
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
        self.assertEqual(self.ok("show", "#32").split("==> run.jsonl <==", 1)[1].count('"step": "retrieval"'), 4)
        self.assertNotIn("retrieval", self.ok("show", "#32", "--spec"))
        self.save(dict(self.load(), private=False))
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
        posted = self.load()["comments"][str(pull)][-2]["body"].split(" -->\n", 1)[1].removesuffix("\n")
        self.assertEqual(self.last(pull)["receipt_sha256"], hashlib.sha256(posted.encode()).hexdigest())
        self.ok("stage", "#32")
        self.ok("recall", "#32", "--step", "check", "--decide", "confirmed", *used[6:], "row:1", local=True)
        self.save(dict(self.load(), posts=0, lose_post=1))
        for sync, now in ((None, True), (self.fails, True), (self.ok, False)):  # staged, interrupted, live
            sync and sync("sync", "#32")
            shown = view(self, lambda *form: self.ok("recall", url, "--status", *form, local=now))
            self.assertEqual([x["state"] for x in shown], ["used", "confirmed", "unknown"])  # the spec step never answered
        self.assertEqual([w for w in LEAKS if w in json.dumps(self.load()["comments"]) + before], [])

    def test_staged_batch_decisions_sync_once_and_remind_neutrally(self):  # rows 2 and 3 of #79
        pull = self.pr_open()
        self.ok("stage", "#32")
        know = ("--config", config(self.tmp / "k.json", serve(self.tmp, dict(PUBLIC, layer="factory"), MEMORY, PRIVATE)))
        look = ("recall", "#32", "--step", "build", "--query", "qqq", "--json", *know)
        revs = [e["rev"] for e in json.loads(self.ok(*look, local=True))["entries"]]
        batch = [*look[:4], *(x for r, d in zip(revs, ("used:row:1", "no_change", "superseded")) for x in ("--decide", f"{r}:{d}"))]
        build, note = ("record", "#32", "build", *tlearn.MODEL, *know), ("note", "#32", "--file", self.file("n.md", "same note\n"))
        self.ok(*note, local=True)
        err = self.run_jflow(*build, local=True).stderr
        self.assertRegex(err, r"^jflow: 3 recalled entries [^\n]* '#32' --step build --decide 'REV:no_change\|[^\n]*\n$")
        self.ok(*batch, local=True)
        for fault, post in (("fail_post", 5), ("lose_post", 1)):  # the sync stops inside the batch, then the step or a live session retries
            self.save({**self.load(), "posts": 0, "fail_post": None, fault: post})
            self.fails("sync", "#32")
            for local in (True, False):
                self.assertEqual(len(self.ok(*batch, local=local).splitlines()), 3)
                self.assertEqual(self.run_jflow(*build, local=True).stderr, "")
        self.ok(*note, local=True)  # queued again after the sync that sent it: a second note
        self.assertEqual(self.ok("show", "#32", local=True).count("same note"), 2)
        snap, outbox, learn = self.box() / "snapshot.json", self.box() / "outbox.jsonl", ("learn", "#32", "--event", "inline", *tlearn.LESSON)
        kept, left = snap.read_text(), outbox.read_text()
        for command, text, queue in ((learn, kept, ""), (batch, "[]", left), (look, "{}", left),
                                     (("usage", "#32", "--step", "build", "--lane", "x"), "", left), (learn, "{broken", left)):
            [p.write_text(x) for p, x in ((snap, text), (outbox, queue))]  # first: all that the snapshot kept was sent or discarded
            self.assertRegex(self.fails(*command, local=True), r"^no [^\n]*snapshot in [^\n]*: run jflow.py stage [^\n]*\n$")
            self.assertEqual(outbox.read_text(), queue)
        for command, local in ((("sync", "#32"), False), (("stage", "#32"), False), (learn, True), (("sync", "#32"), False)):
            self.ok(*command, local=local)
        self.assertEqual([p.name for p in self.box().iterdir()], ["outbox.jsonl"])
        bodies = json.dumps(self.load()["comments"][str(pull)])
        self.assertEqual([bodies.count(x) for x in (*(f'\\"rev\\": \\"{r}\\", \\"decision' for r in revs), "stale key", "same note")], [1, 1, 1, 1, 2])
        self.assertEqual([w for w in (*LEAKS, "memory/") if w in bodies + err], [])


if __name__ == "__main__":
    unittest.main()
