import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from env_helper import clean_env

SCRIPT = Path(__file__).resolve().parents[1] / "jflow.py"

SPEC = """# demo
Status: ready
Base: {base}
A run with `Status: done` stops.

## Problem
A fixture run.

## Goals
1. Prove the run.

## Non-goals
- none

## Constraints
- Gate: none.

## Proof
| # | Claim | Surface | Check | Pass signal | Kind | Base |
|---|---|---|---|---|---|---|
| 1 | a | cli | x | y | new | red |
| 2 | b | cli | x | y | keep | green |

## Human checks
- none
"""

def ask_line(n):
    return n["blocker"].splitlines()[0][3:]


RECEIPT = """# check-{n} @ {sha} · GPT-6.1 Sol · high
| # | Verdict | Evidence |
|---|---|---|
| 1 | {v1} | `cmd` -> ok |
| 2 | PROVED | `cmd` -> ok |

## Defects
{defects}

## Maybes
- <none>
"""


class RunRecord(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        self.git("init", "-q")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        (self.repo / "app.py").write_text("a = 1\n")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        base = self.git("rev-parse", "HEAD")
        self.run_dir = self.repo / ".jflow" / "demo"
        (self.run_dir / "receipts").mkdir(parents=True)
        (self.run_dir / "spec.md").write_text(SPEC.format(base=base))
        self.commit("spec")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True,
                              capture_output=True, text=True, env=clean_env()).stdout.strip()

    def commit(self, msg):
        self.git("add", "-A")
        self.git("commit", "-qm", msg)

    def jflow(self, *args):
        out = subprocess.run([sys.executable, str(SCRIPT), *args, "--repo", str(self.repo)],
                             capture_output=True, text=True, env=clean_env())
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.strip()

    def receipt(self, n, v1, defects, sha=None):
        sha = sha or self.git("rev-parse", "HEAD")
        (self.run_dir / "receipts" / f"check-{n}.md").write_text(RECEIPT.format(n=n, v1=v1, defects=defects, sha=sha))

    def test_budget_uses_repo_numbers_even_when_checker_only_warns(self):
        base = (self.run_dir / "spec.md").read_text().split("Base: ")[1].splitlines()[0]
        # This repo counts only Python cases. Its checker warns on stderr and exits zero.
        checker = self.repo / "budget.py"
        checker.write_text("""import subprocess, sys
diff = subprocess.check_output(["git", "diff", "--numstat", sys.argv[1], "HEAD", "--", "cases/*.py"], text=True)
net = sum(int(a) - int(d) for a, d, _ in (line.split("\t") for line in diff.splitlines()))
if net > 5:
    print("warning: over budget", file=sys.stderr)
print(net, 5)
""")
        (self.repo / "cases").mkdir()
        log = self.run_dir / "run.jsonl"
        for step, growth in [("build", 6), ("build", 4), ("fix", 7), ("fix", 5)]:
            with self.subTest(step=step, growth=growth):
                (self.repo / "cases/test.py").write_text("assert True\n" * growth)
                self.commit(step)
                check = subprocess.run([sys.executable, checker, base], cwd=self.repo, capture_output=True,
                                       text=True, check=True, env=clean_env())
                before = log.read_text() if log.exists() else ""
                result = subprocess.run([sys.executable, SCRIPT, "record", "demo", step, "--model", "m",
                                         "--effort", "high", "--test-budget", *check.stdout.split()],
                                        cwd=self.repo, capture_output=True, text=True, env=clean_env())
                if growth > 5:
                    self.assertIn("warning", check.stderr)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("test budget exceeded", result.stderr)
                    self.assertEqual(log.read_text() if log.exists() else "", before)
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(json.loads(result.stdout)["test_budget"], {"net": growth, "limit": 5})

    def test_full_run_counts_sessions_rounds_checks_and_lines(self):
        self.jflow("record", "demo", "spec", "--model", "opus", "--effort", "high")
        (self.repo / "app.py").write_text("a = 1\nb = 2\nc = 3\n")
        (self.repo / "tests").mkdir()
        (self.repo / "tests" / "test_app.py").write_text("assert True\n")
        (self.repo / "README.md").write_text("# demo\n")
        self.commit("build")
        self.jflow("record", "demo", "build", "--model", "opus", "--effort", "high")
        self.receipt(1, "BROKEN", "- 1. app.py: input -> crash -> ok. Evidence: run, boom")
        check = json.loads(self.jflow("record", "demo", "check", "--model", "sol", "--effort", "high"))
        self.assertEqual((check["n"], check["rows"], check["defects"], check["maybes"]),
                         (1, {"BROKEN": 1, "PROVED": 1}, 1, 0))
        fix = json.loads(self.jflow("record", "demo", "fix", "--model", "opus", "--effort", "high"))
        self.assertEqual((fix["n"], fix["session"]), (1, "builder"))
        self.commit("check-1")
        (self.run_dir / "notes.md").write_text("Fix: the finding was wrong.\n")
        self.commit("fix")
        self.receipt(2, "PROVED", "- 1. app.py, carried from check-1: input -> crash -> ok. Evidence: run, boom")
        self.jflow("record", "demo", "check", "--model", "sol", "--effort", "high")
        done = self.jflow("record", "demo", "done", "--model", "opus", "--effort", "high")
        self.assertEqual(done, "jflow: 4 sessions · 1 fix rounds · 2 rows · 0 accepted · check 1 defects"
                               " · net code +2 · tests +1 · docs +1")
        summary = json.loads(self.jflow("summary", "demo", "--json"))
        self.assertIs(summary["first_check_clean"], False)
        self.assertEqual(summary["checks"], 2)

    def test_summary_without_records_and_with_foreign_lines(self):
        (self.run_dir / "run.jsonl").write_text(json.dumps({"v": 1, "step": "decision", "by": "jev"}) + "\n")
        self.assertEqual(self.jflow("summary", "demo"), "jflow: ? sessions · 0 fix rounds · 2 rows · 0 accepted"
                                                        " · check clean · net code +0 · tests +0 · docs +0")

    def test_finished_run_ends_at_the_done_commit(self):
        spec = self.run_dir / "spec.md"
        (self.repo / "app.py").write_text("a = 1\nb = 2\n")
        self.commit("build")
        spec.write_text(spec.read_text().replace("Status: ready", "Status: done"))
        self.commit("done")
        (self.repo / "later.py").write_text("x = 1\ny = 2\n")
        self.commit("later work")
        self.assertEqual(json.loads(self.jflow("summary", "demo", "--json"))["net_code"], 1)

    def test_unrecorded_steps_and_fixes_come_from_git(self):
        (self.repo / "app.py").write_text("a = 2\n")
        self.commit("build, not recorded")
        self.receipt(1, "BROKEN", "- 1. app.py: input -> crash -> ok. Evidence: run, boom", self.git("rev-parse", "HEAD"))
        self.jflow("record", "demo", "check", "--model", "sol", "--effort", "high")
        self.commit("check-1")
        (self.repo / "app.py").write_text("a = 3\n")
        self.commit("fix, not recorded")
        self.receipt(2, "PROVED", "- none", self.git("rev-parse", "HEAD"))
        self.jflow("record", "demo", "check", "--model", "sol", "--effort", "high")
        self.commit("check-2")
        s = json.loads(self.jflow("summary", "demo", "--json"))
        self.assertEqual((s["sessions"], s["fix_rounds"], s["checks"]), (4, 1, 2))

    def test_summary_doc_only_trailing_commit_rule(self):
        start = self.git("rev-parse", "HEAD")

        def reset():
            self.git("reset", "-q", "--hard", start)
            self.git("clean", "-fdq")
            (self.run_dir / "receipts").mkdir(exist_ok=True)

        def write_commit(files, msg):
            for rel, text in files.items():
                p = self.repo / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text)
            self.commit(msg)

        def check(idx, v1, defects="- none", sha=None):
            self.receipt(idx, v1, defects, sha)
            self.jflow("record", "demo", "check", "--model", "sol", "--effort", "high")
            self.commit(f"check-{idx}")

        # Proof rows 1 (file mode) and 5: clean check-1 + DESIGN.md -> fix_rounds 0, docs > 0, next still asks check-2.
        write_commit({"app.py": "a = 2\n"}, "build")
        check(1, "PROVED")
        write_commit({"DESIGN.md": "# Design\nUpdated.\n"}, "docs")
        self.assertEqual((self.next()["step"], self.next()["n"]), ("check", 2))
        s = json.loads(self.jflow("summary", "demo", "--json"))
        self.assertEqual((s["fix_rounds"], s["docs"] > 0), (0, True))
        done = self.jflow("record", "demo", "done", "--model", "opus", "--effort", "high")
        self.assertIn("0 fix rounds", done)
        self.assertIn("docs +2", done)

        # ACCEPTED row verdict is also clean.
        reset()
        write_commit({"app.py": "a = 2\n"}, "build")
        sha = self.git("rev-parse", "HEAD")
        spec = self.run_dir / "spec.md"
        spec.write_text(spec.read_text() + f'\n## Accepted\n- Row 1 · ok · "fine" · 2026-12-07 · {sha}\n')
        self.commit("accept")
        check(1, "ACCEPTED", sha=sha)
        write_commit({"DESIGN.md": "# Design\nAccepted.\n"}, "docs")
        s = json.loads(self.jflow("summary", "demo", "--json"))
        self.assertEqual((s["fix_rounds"], s["docs"] > 0), (0, True))

        # Proof row 2: multi-check run with real fix + clean check-2 + DESIGN.md -> checks 2, fix_rounds 1, docs > 0.
        reset()
        write_commit({"app.py": "a = 2\n"}, "build")
        check(1, "BROKEN", "- 1. [use] app.py: x -> crash -> ok. Evidence: run")
        write_commit({"app.py": "a = 3\n"}, "fix")
        check(2, "PROVED")
        write_commit({"DESIGN.md": "# Design\nUpdated.\n"}, "docs")
        s = json.loads(self.jflow("summary", "demo", "--json"))
        self.assertEqual((s["checks"], s["fix_rounds"], s["docs"] > 0), (2, 1, True))
        self.assertIn("1 fix rounds", self.jflow("record", "demo", "done", "--model", "opus", "--effort", "high"))
        done_rec = json.loads((self.run_dir / "run.jsonl").read_text().splitlines()[-1])["summary"]
        self.assertEqual((done_rec["checks"], done_rec["fix_rounds"], done_rec["docs"] > 0), (2, 1, True))

        # Proof row 3: any non-doc file in trailing span after clean check-1 still counts as fix_rounds 1.
        for label, files in [("doc+code", {"DESIGN.md": "# d\n", "app.py": "a = 9\n"}),
                             ("config", {".jflow/config.json": '{"schema_version": 1}\n'}),
                             ("test-md", {"tests/fixture.md": "# fixture\n"})]:
            with self.subTest(trailing=label):
                reset()
                write_commit({"app.py": "a = 2\n"}, "build")
                check(1, "PROVED")
                write_commit(files, label)
                self.assertEqual(json.loads(self.jflow("summary", "demo", "--json"))["fix_rounds"], 1)

        # Proof row 4: doc-only commit after non-clean final check or between checks still counts.
        cases = [
            ("defect", [("PROVED", "- 1. [use] app.py: x -> y -> z. Evidence: run")], {"DESIGN.md": "# d\n"}, 1),
            ("waiting", [("WAITING", "- none")], {"DESIGN.md": "# d\n"}, 1),
            ("carried", [("BROKEN", "- 1. [use] app.py: x -> y -> z. Evidence: run"),
                         ("PROVED", "- 1. [use] app.py (carried from check-1): x -> y -> z. Evidence: run")],
             {"DESIGN.md": "# d\n"}, 2),
            ("between-checks", [("PROVED", "- none"), ("PROVED", "- none")], None, 1),
        ]
        for label, checks_spec, trailing, expected in cases:
            with self.subTest(case=label):
                reset()
                write_commit({"app.py": "a = 2\n"}, "build")
                for idx, (v1, defects) in enumerate(checks_spec, 1):
                    if idx == 2:
                        write_commit({"DESIGN.md": "# between\n"} if label == "between-checks" else {"app.py": "a = 3\n"}, "mid")
                    check(idx, v1, defects)
                if trailing:
                    write_commit(trailing, "docs")
                self.assertEqual(json.loads(self.jflow("summary", "demo", "--json"))["fix_rounds"], expected)

    def test_build_is_a_fresh_session_whatever_the_flag_says(self):
        build = json.loads(self.jflow("record", "demo", "build", "--model", "sol", "--effort", "high",
                                      "--session", "builder"))
        self.assertEqual(build["session"], "fresh")
        restart = json.loads(self.jflow("record", "demo", "fix", "--model", "sol", "--effort", "high",
                                        "--session", "fresh"))
        self.assertEqual(restart["session"], "fresh")

    def test_line_printed_at_done_matches_the_summary_after_the_done_commit(self):
        self.jflow("record", "demo", "spec", "--model", "opus", "--effort", "high")
        (self.repo / "app.py").write_text("a = 1\nb = 2\n")
        self.commit("build")
        spec = self.run_dir / "spec.md"
        spec.write_text(spec.read_text().replace("Status: ready", "Status: done"))
        printed = self.jflow("record", "demo", "done", "--model", "opus", "--effort", "high")
        (self.repo / "WORKLOG.md").write_text("# log\n- " + printed + "\n")
        self.commit("done")
        self.assertEqual(self.jflow("summary", "demo"), printed)

    def test_recording_a_check_again_replaces_its_line(self):
        self.receipt(1, "BLOCKED", "- none")
        self.jflow("record", "demo", "check", "--model", "sol", "--effort", "high")
        self.receipt(1, "PROVED", "- none")
        self.jflow("record", "demo", "check", "--model", "sol", "--effort", "high")
        checks = [r for r in map(json.loads, (self.run_dir / "run.jsonl").read_text().splitlines())
                  if r["step"] == "check"]
        self.assertEqual([c["rows"] for c in checks], [{"PROVED": 2}])

    def test_check_without_receipt_fails(self):
        out = subprocess.run([sys.executable, str(SCRIPT), "record", "demo", "check", "--model", "m",
                              "--effort", "high", "--repo", str(self.repo)], capture_output=True, text=True,
                             env=clean_env())
        self.assertNotEqual(out.returncode, 0)
        self.assertFalse((self.run_dir / "run.jsonl").exists())

    def test_task_slug_and_long_repo_paths_are_not_secrets(self):
        slugs = ("task-list", "sk-ui", "sk-onboarding-checklist", "sk-onboarding-checklist-v2")
        for slug in slugs:
            task = self.run_dir.with_name(slug)
            task.mkdir()
            (task / "spec.md").write_text((self.run_dir / "spec.md").read_text())
        for slug, path in [(s, self.repo) for s in slugs] + [("demo", self.repo / ("projects/" * 8))]:
            with self.subTest(slug=slug):
                path.mkdir(parents=True, exist_ok=True)
                self.repo = path
                self.jflow("record", slug, "spec", "--model", "opus", "--effort", "high")
                self.assertIn("jflow:", self.jflow("summary", slug))
                self.assertEqual(json.loads(self.jflow("seat", "build"))["role"], "builder")

    def next(self, *args):
        return json.loads(self.jflow("next", "demo", "--json", *args))

    def state(self, v1, defects="- none", code=False):
        if code:
            (self.repo / "app.py").write_text(self.git("rev-parse", "HEAD") + "\n")
            self.commit("code")
        self.receipt(1, v1, defects, self.git("rev-parse", "HEAD"))
        self.commit("receipt")

    def test_next_follows_every_state(self):
        spec = self.run_dir / "spec.md"
        flow = json.loads((SCRIPT.parents[1] / "flow.json").read_text())["steps"]
        notes = self.run_dir / "notes.md"
        steps = [
            (lambda: None, "build"),
            (lambda: spec.write_text(spec.read_text().replace("ready", "drafting")), "spec"),
            (lambda: spec.write_text(spec.read_text().replace("drafting", "ready")), "build"),
            (lambda: self.state("PROVED", code=True) or (self.run_dir / "receipts/check-1.md").unlink(), "check"),
            (lambda: self.state("BROKEN"), "fix"),
            (lambda: self.state("PROVED", "- 1. app.py: x -> crash -> ok"), "fix"),
            (lambda: self.state("BLOCKED"), "human"),
            (lambda: self.state("UNREACHABLE"), "human"),
            (lambda: self.state("WAITING"), "human"),  # Gate: none stops safely instead of running live
            (lambda: (spec.write_text(spec.read_text().replace("- Gate: none.", "- Gate: deploy.")),
                      self.commit("add gate"), (self.repo / "app.py").write_text("a = 4\n"), self.commit("code2"),
                      self.receipt(2, "WAITING", "- none"),
                      notes.write_text('Yes: gate · "go" · 2026-11-09\n')), "live"),
            (lambda: notes.write_text('Yes: gate · "go" · 2026-11-09\nLive done: 2026-11-09\n'), "check"),
            (lambda: self.receipt(3, "PROVED", "- none"), "done"),
            (lambda: notes.write_text("only .jflow changed\n"), "done"),
            (lambda: (self.repo / "app.py").write_text("a = 9\n"), "check"),
            (lambda: spec.write_text(spec.read_text().replace("ready", "done")), None),
        ]
        for change, expected in steps:
            change()
            self.git("add", "-A")
            self.git("commit", "-qm", "state", "--allow-empty")
            with self.subTest(expected=expected):
                n = self.next()
                self.assertEqual(set(n), {"schema_version", "slug", "step", "n", "role", "model", "command",
                                          "session", "blocker", "why"})
                self.assertEqual(n["step"], expected)
                if expected in flow:
                    seat = json.loads(self.jflow("seat", expected))
                    self.assertEqual(n["model"], {k: seat[k] for k in ("model", "vendor", "effort")})
                    self.assertEqual((n["role"], n["session"]), (flow[expected]["role"], flow[expected]["session"]))
                self.assertEqual(n["n"], {"check": len(list(self.run_dir.glob("receipts/*"))) + 1, "fix": 1}.get(expected))
                self.assertEqual(bool(n["blocker"]), expected == "human")
                if expected == "fix":
                    self.assertEqual(n["command"], "Fix .jflow/demo/receipts/check-1.md, then print the card.")
                    card = self.jflow("next", "demo").splitlines()
                    self.assertEqual(card, ["Next: send this in the builder session (claude-opus-5-5 · medium):", "",
                                            "```text", n["command"], "```"])
        self.assertIsNone(self.next()["command"])
        self.assertEqual(json.loads(self.jflow("next", "nothing-yet", "--json"))["step"], "spec")

    def test_next_routes_edge_defects_to_the_human(self):
        for tag, v1, expected in [("[edge] ", "PROVED", "human"), ("[use] ", "PROVED", "fix"),
                                  ("[edge] ", "BROKEN", "fix"), ("", "PROVED", "fix")]:
            self.state(v1, f"- 1. {tag}app.py: x -> crash -> ok", code=True)
            n = self.next()
            self.assertEqual(n["step"], expected, (tag, v1))
            if expected == "human":
                self.assertIn("defect 1", n["blocker"].splitlines()[0])
                self.assertIn("➡️ A. Accept them", n["blocker"])
        (self.run_dir / "notes.md").write_text("Checks allowed: 0\n")  # a cap set below the checks used
        self.state("PROVED", "- 1. [edge]\tapp.py: x -> crash -> ok", code=True)
        self.assertIn("**B. Fix them**: I fix them and raise the check limit.", self.next()["blocker"])

    def test_next_sends_rows_broken_only_by_edge_defects_to_the_human(self):
        edge, use = "- 1. [edge] app.py: x -> crash -> ok", "\n- 2. [use] app.py: y -> crash -> ok"
        for cited, defects, expected in [("defect 1", edge, "human"), ("defect 1, defect 2", edge + use, "fix"),
                                         ("`cmd` -> fails", edge, "fix")]:
            self.state("BROKEN", defects, code=True)
            path = self.run_dir / "receipts/check-1.md"
            path.write_text(path.read_text().replace("| 1 | BROKEN | `cmd` -> ok |", f"| 1 | BROKEN | {cited} |"))
            self.commit("receipt")
            self.assertEqual(self.next()["step"], expected, cited)
        self.state("BROKEN", edge, code=True)
        path.write_text(path.read_text().replace("| 1 | BROKEN | `cmd` -> ok |", "| 1 | BROKEN | defect 1 |"))
        self.commit("receipt")
        with (self.run_dir / "spec.md").open("a") as f:  # accepting the defect clears the row it broke
            f.write(f'\n## Accepted\n- Defect 1 · odd input · "accept" · 2026-11-25 · {self.git("rev-parse", "HEAD~2")}\n')
        self.commit("accept")
        self.assertEqual(self.next()["step"], "done")

    def test_next_asks_about_unproved_rows_before_edge_defects(self):
        self.state("BLOCKED", "- 1. [edge] app.py: x -> crash -> ok", code=True)
        n = self.next()
        self.assertEqual(n["step"], "human")
        # The row's own reason from the receipt, so the human sees what is missing.
        self.assertIn("- Row 1, BLOCKED: `cmd` -> ok", n["blocker"])
        self.assertIn("I add them and the [edge] defects under ## Accepted.", n["blocker"])
        self.assertTrue(ask_line(n).startswith("Check-1 could not prove 1 row,"), ask_line(n))

    def test_next_stops_at_the_check_cap(self):
        for k in range(1, 4):
            (self.repo / "app.py").write_text(f"a = {k + 1}\n")
            self.commit("code")
            self.receipt(k, "BROKEN", "- none", self.git("rev-parse", "HEAD"))
            self.commit("receipt")
        self.receipt(4, "BROKEN", "- none", self.git("rev-parse", "HEAD"))
        self.commit("rerun only")
        self.assertIn("3 checks used of 3", self.next()["blocker"])
        ask = self.jflow("next", "demo", "--ask").splitlines()
        self.assertIn("went from 1 to 1", ask[0])
        self.assertIn("Checker view (.jflow/demo/receipts/check-4.md): 1 | BROKEN | `cmd` -> ok", ask)
        self.assertNotIn("(recommended)", "\n".join(ask))
        draft = json.loads(self.jflow("next", "demo", "--json", "--meta"))
        for letter, reason in [("C", "Three fixes failed on the same input. Rethink the parser."),
                               ("B", "A single bounds check prevents the crash.")]:
            ranked = json.loads(self.jflow("next", "demo", "--json", "--meta", "--recommend", letter, reason))
            self.assertEqual(ranked["meta"], draft["meta"])
            self.assertEqual(ranked["role"], "human")
            question = ranked["blocker"]
            self.assertIn(reason, question)
            self.assertEqual(question.count("(recommended)"), 1)
            self.assertTrue(question.split("**", 2)[1].startswith(f"➡️ {letter}."))
            for choice in ("A. Accept", "B. One more check", "C. Step back"):
                self.assertIn(choice + "**", question)
        self.assertEqual(self.next()["blocker"], draft["blocker"])
        (self.run_dir / "receipts/check-3.md").write_text(
            (self.run_dir / "receipts/check-3.md").read_text().replace("- none", "- 1. app.py: x -> crash -> ok"))
        self.commit("closing")
        ask = self.jflow("next", "demo", "--ask")
        self.assertIn("went from 2 to 1", ask)
        self.assertNotIn("(recommended)", ask)
        self.assertTrue(ask.endswith("\n\nReply A, B or C."), ask)
        (self.run_dir / "notes.md").write_text("Checks allowed: 2\n")
        self.commit("allow")
        self.assertIn("3 checks used of 2", self.next()["blocker"])
        self.assertIn("I raise the limit", self.next()["blocker"])
        with (self.run_dir / "notes.md").open("a") as notes:
            notes.write("Checks allowed: 5\n")
        self.commit("allow more")
        self.assertEqual(self.next()["step"], "fix")

    def test_cap_allows_explained_acceptance_without_recording_it(self):
        (self.run_dir / "notes.md").write_text("Checks allowed: 1\n")
        self.state("BROKEN", "- 1. [edge] optional color missing on a legacy terminal", code=True)
        reason = "Only color is missing. The text remains readable on every terminal."
        ask = self.jflow("next", "demo", "--ask", "--recommend", "A", reason)
        self.assertIn(reason + "\n\n**➡️ A. Accept** (recommended)", ask)
        self.assertEqual(self.next()["step"], "human")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_next_closes_on_acceptance_after_live_changes_at_the_cap(self):
        (self.repo / "app.py").write_text("a = 2\n")
        self.commit("build")
        (self.run_dir / "notes.md").write_text("Checks allowed: 1\n")
        self.receipt(1, "WAITING", "- none")
        self.commit("check-1")
        (self.repo / "report.md").write_text("live verdict\n")
        self.commit("live")
        draft = self.next()["blocker"]
        self.assertIn("1 checks used of 1 and check is next", draft)
        self.assertIn("also accepts the unchecked changes", draft)
        self.assertNotIn("(recommended)", draft)
        ask = self.jflow("next", "demo", "--ask", "--recommend", "B", "Verify the live changes.")
        self.assertIn("➡️ B. One more check", ask)
        self.assertNotIn("and fix", ask)
        sha = self.git("rev-parse", "HEAD~2")  # the receipt's header sha
        with (self.run_dir / "spec.md").open("a") as spec:
            spec.write(f"\n## Accepted\n- Row 2 · not the open row · {sha}\n")
        self.commit("accept another row")
        self.assertIn("1 checks used of 1", self.next()["blocker"])
        with (self.run_dir / "spec.md").open("a") as spec:
            spec.write(f"- Row 1 · waiting after the live steps · {sha}\n")
        self.commit("accept what is open")
        self.assertEqual(self.next()["step"], "done")
        (self.run_dir / "notes.md").write_text("Checks allowed: 2\n")
        self.commit("allow")
        self.assertEqual(self.next()["step"], "check")

    def test_next_vendor_override_and_bad_slug(self):
        (self.repo / "app.py").write_text("a = 2\n")
        self.commit("build")
        self.assertEqual(self.next("--builder-vendor", "openai")["model"]["vendor"], "anthropic")
        out = subprocess.run([sys.executable, str(SCRIPT), "next", "../x", "--repo", str(self.repo)],
                             capture_output=True, text=True, env=clean_env())
        self.assertEqual((out.returncode, "bad slug" in out.stderr), (1, True))
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_next_accepts_only_the_named_item_at_its_check(self):
        self.state("BROKEN", "- 1. app.py: x -> crash -> ok", code=True)
        sha, spec = self.git("rev-parse", "HEAD~1"), (self.run_dir / "spec.md").read_text()
        both = f"Row 1 · 254 of 300 · {sha}\n- Defect 1 · crash · {sha}"
        for lines, check2, expected in [(both, "", "done"), (both.replace(sha, "abcdef1"), "", "fix"),
                                        (f'Defect 1 · "Accept Row 1; Row 2 must be fixed" · {sha}', "", "fix"),
                                        (both, "carried from check-1", "done"), (both, "0 of 300", "fix")]:
            (self.run_dir / "receipts/check-2.md").unlink(missing_ok=True)
            (self.run_dir / "spec.md").write_text(f"{spec}\n## Accepted\n- {lines}\n")
            self.commit("accept")
            with open(self.run_dir / "receipts/check-1.md", "a") as receipt:
                receipt.write("\nedited after the acceptance\n")
            self.commit("edit receipt")
            if check2:  # a later check at the same code, after the acceptance
                self.receipt(2, "BROKEN", f"- 1. app.py: x -> crash -> ok, {check2}", sha)
                text = (self.run_dir / "receipts/check-2.md").read_text()
                (self.run_dir / "receipts/check-2.md").write_text(text.replace("`cmd` -> ok", check2, 1))
                self.commit("check-2")
            self.assertEqual(self.next()["step"], expected, (lines, check2))

    def test_next_stops_at_each_wait_point_until_its_yes(self):
        spec, notes, path, start = self.run_dir / "spec.md", self.run_dir / "notes.md", self.run_dir / "receipts/check-1.md", self.git("rev-parse", "HEAD")
        gate, ask, checks = "- Gate: publish the release to npm.", "- Ask first: the config.json shape", ["## Human checks", "- try it on the laptop"]
        cases = [  # spec lines, receipt row 1 and maybe, notes: expected step and session, text the blocker names
            ([ask], None, "", ("build", "fresh"), None),
            ([ask], None, "## Approach\nYes: gate\nYes: done\n- the human said Yes: approach\n", ("human", None), ask[14:]),
            ([ask], None, "## Approach\nYes: approach · \"go\" · 2026-11-09\n", ("build", "builder"), None),
            ([gate], ("WAITING", "none"), "", ("human", None), gate[8:-1]),
            ([gate], ("WAITING", "none"), "Yes: gate · \"go\" · 2026-11-09\n", ("live", "builder"), None),
            (checks, ("PROVED", "none"), "", ("human", None), "Human check: try it on the laptop"),
            ([], ("PROVED", "None of the Windows flows ran."), "", ("human", None), "Maybe: None of the Windows"),
            (checks, ("PROVED", "slow on big repos"), "Yes: done · \"ok\" · 2026-11-09\n", ("done", "builder"), None)]
        for lines, receipt, text, expected, named in cases:
            self.git("reset", "-q", "--hard", start)
            (self.run_dir / "receipts").mkdir(exist_ok=True)
            spec.write_text(spec.read_text().replace("## Human checks\n- none", "").replace("- Gate: none.\n", "") + "\n".join(lines) + "\n")
            notes.write_text(text)
            if receipt:
                self.state(receipt[0], code=True)
                path.write_text(path.read_text().replace("- <none>", f"- {receipt[1]}"))
            self.commit("state")
            self.assertEqual(((n := self.next())["step"], n["session"]), expected, (lines, receipt, text))
            if named:
                self.assertIn(named, n["blocker"])
                # pr-mode-autopilot goal 3, check-1 defect 1: a stop after a receipt quotes the checker.
                self.assertEqual("Checker view (.jflow/demo/receipts/" in n["blocker"], bool(receipt), n["blocker"])
                self.assertEqual((n["role"], n["model"], n["command"]), ("human", None, None))
                # Any session's card sends the human to the builder session with one message, no options.
                card = self.jflow("next", "demo")
                self.assertTrue(card.startswith(f"Next: you decide. {ask_line(n)} Send this in the builder session"), card)
                self.assertTrue(card.endswith("```text\njflow demo\n```"), card)
                self.assertNotIn("A.", card)
                # The builder session asks the question itself; the human replies there.
                ask = self.jflow("next", "demo", "--ask")
                self.assertEqual(ask, n["blocker"])
                self.assertIn("\n\n**➡️ A. ", ask)
                self.assertTrue(ask.endswith("\n\nReply A or B."), ask)
                self.assertNotIn("```", ask)

    def test_next_types_wait_points_and_edits_waits_for_its_own_yes(self):
        spec, notes, start = self.run_dir / "spec.md", self.run_dir / "notes.md", self.git("rev-parse", "HEAD")
        edits = "## Proposed edits\n- PRODUCT.md: mark Prove the run reached\n- TODO.md: drop the demo line\n"
        ydone, yedits = 'Yes: done · "ok" · 2026-11-24\n', 'Yes: edits · "yes" · 2026-11-24\n'
        human = ("## Human checks\n- none", "## Human checks\n- try it on the laptop")
        edge = "- 1. [edge] app.py: odd -> y -> z. Evidence: run"
        cases = [  # spec edit, receipt (row 1, defects) or None, notes: expected step and wait_point
            (("- Gate: none.", "- Gate: none.\n- Ask first: schema."), None, "## Approach\n- v1\n", "human", "approach"),
            (("- Gate: none.", "- Gate: publish."), ("WAITING", "- none"), "", "human", "gate"),
            (human, ("PROVED", "- none"), edits, "human", "done"),
            (human, ("PROVED", "- none"), edits + ydone, "human", "edits"),
            (human, ("PROVED", "- none"), edits + yedits, "human", "done"),
            (human, ("PROVED", "- none"), edits + ydone + yedits, "done", None),
            (None, ("PROVED", "- none"), edits, "human", "edits"),
            (None, ("PROVED", "- none"), edits + yedits, "done", None),
            (None, ("BROKEN", "- none"), "Checks allowed: 1\n", "human", None),
            (None, ("BLOCKED", "- none"), "", "human", None),
            (None, ("PROVED", edge), "", "human", None),
            (None, None, "", "build", None)]
        for edit, receipt, text, step, wp in cases:
            self.git("reset", "-q", "--hard", start)
            (self.run_dir / "receipts").mkdir(exist_ok=True)
            if edit:
                spec.write_text(spec.read_text().replace(*edit))
            notes.write_text(text)
            self.commit("state")
            if receipt:
                self.state(*receipt, code=True)
            n = self.next()
            self.assertEqual((n["step"], n.get("wait_point")), (step, wp), (edit, receipt, text))
            self.assertEqual("wait_point" in n, bool(wp))
            if wp == "edits":
                self.assertIn("- PRODUCT.md: mark Prove the run reached\n- TODO.md: drop the demo line", n["blocker"])
                self.assertEqual((n["role"], n["session"]), ("human", None))
            if step == "done":
                self.assertEqual(n["session"], "builder")
        # A mid-run re-spec voids earlier Proposed edits and Yes: edits: they neither stop nor clear.
        self.git("reset", "-q", "--hard", start)
        notes.write_text(edits + yedits)
        self.commit("edits approved")
        self.state("PROVED", code=True)
        self.assertEqual(self.next()["step"], "done")
        spec.write_text(spec.read_text().replace("1. Prove the run.", "1. Prove the revised run."))
        self.commit("respec")
        (self.repo / "app.py").write_text("a = 30\n")
        self.commit("build v2")
        self.receipt(2, "PROVED", "- none")
        self.commit("check-2")
        self.assertNotIn("wait_point", n := self.next())
        self.assertEqual(n["step"], "done")
        # Another yes appended under the old proposal leaves it old.
        with notes.open("a") as f:
            f.write(ydone)
        self.commit("yes done after respec")
        self.assertEqual(self.next()["step"], "done")
        # The same edits posted again in a fresh section need a fresh yes.
        with notes.open("a") as f:
            f.write("\n" + edits)
        self.commit("repost")
        self.assertEqual(self.next().get("wait_point"), "edits")
        self.git("reset", "-q", "--hard", "HEAD^")
        # An old proposal line copied into another section is no new proposal.
        with notes.open("a") as f:
            f.write("\n## Deferred\n- PRODUCT.md: mark Prove the run reached\n")
        self.commit("deferred note")
        self.assertEqual(((n := self.next())["step"], n.get("wait_point")), ("done", None))
        # A proposal revised under its old heading and old yes waits, and shows every edit, kept ones too.
        notes.write_text(edits.replace("drop", "keep") + yedits)
        self.commit("new edits")
        self.assertEqual((n := self.next()).get("wait_point"), "edits")
        self.assertIn("- PRODUCT.md: mark Prove the run reached\n- TODO.md: keep the demo line", n["blocker"])
        # Only a committed yes counts.
        with notes.open("a") as f:
            f.write('Yes: edits · "go" · 2026-11-25\n')
        self.assertEqual(self.next().get("wait_point"), "edits")
        self.commit("fresh yes")
        self.assertEqual((n := self.next())["step"], "done")
        self.assertNotIn("wait_point", n)

    def test_next_mid_run_respec_resets_routing_cap_trend_and_approvals(self):
        spec, notes = self.run_dir / "spec.md", self.run_dir / "notes.md"
        spec.write_text(spec.read_text().replace("- Gate: none.", "- Gate: publish.\n- Ask first: schema."))
        notes.write_text('## Approach\n- v1\nYes: approach · "ok" · 2026-11-22\nYes: gate · "ok" · 2026-11-22\n')
        self.commit("spec with gate")
        self.state("WAITING", code=True)
        self.assertEqual(self.next()["step"], "live")
        # Mid-run re-spec (non-Accepted edit): routes to build (not live), invalidates Yes: approach & Yes: gate.
        spec.write_text(spec.read_text().replace("1. Prove the run.", "1. Prove the revised run."))
        self.commit("mid-run respec")
        n = self.next()
        self.assertEqual(n["step"], "human")
        self.assertIn("Approve the approach", n["blocker"])
        with notes.open("a") as f:
            f.write('Yes: approach · "ok v2" · 2026-11-23\n')
        self.commit("fresh approach yes")
        self.assertEqual(self.next()["step"], "build")
        (self.repo / "app.py").write_text("a = 10\n")
        self.commit("build v2")
        self.assertEqual((self.next()["step"], self.next()["n"]), ("check", 2))
        self.receipt(2, "WAITING", "- none")
        self.commit("check-2")
        n = self.next()
        self.assertEqual(n["step"], "human")
        self.assertIn("the live gate", n["blocker"])
        with notes.open("a") as f:
            f.write('Yes: gate · "go v2" · 2026-11-23\n')
        self.commit("fresh gate yes")
        self.assertEqual(self.next()["step"], "live")

    def test_next_mid_run_respec_resets_check_cap_and_defect_trend(self):
        spec, notes = self.run_dir / "spec.md", self.run_dir / "notes.md"
        for k in range(1, 4):
            (self.repo / "app.py").write_text(f"a = {k + 1}\n")
            self.commit(f"code {k}")
            self.receipt(k, "BROKEN", "- 1. [use] app.py: x -> y -> z. Evidence: run\n- 2. [use] app.py: p -> q -> r. Evidence: run")
            self.commit(f"check-{k}")
        notes.write_text("Checks allowed: 2\n")
        self.commit("prior cap")
        self.assertIn("3 checks used of 2", self.next()["blocker"])
        # Mid-run re-spec resets budget to 3 and clears trend against check-3.
        spec.write_text(spec.read_text().replace("1. Prove the run.", "1. Prove the new scope."))
        self.commit("respec")
        self.assertEqual(self.next()["step"], "build")
        (self.repo / "app.py").write_text("a = 20\n")
        self.commit("build after respec")
        self.receipt(4, "BROKEN", "- none")
        self.commit("check-4")
        self.assertEqual((self.next()["step"], self.next()["n"]), ("fix", 4))
        with notes.open("a") as f:
            f.write("Checks allowed: 1\n")
        self.commit("lower cap after respec")
        blocker = self.next()["blocker"]
        self.assertIn("1 checks used of 1", blocker)
        self.assertNotIn("went from", blocker)
        self.assertNotIn("(recommended)", blocker)

    def test_next_carried_newest_sha_accepted_row_on_late_and_twice_carried_escalation(self):
        spec, notes = self.run_dir / "spec.md", self.run_dir / "notes.md"
        # 1) Newest-sha acceptance of a carried defect closes it.
        (self.repo / "app.py").write_text("a = 2\n")
        self.commit("code 1")
        sha1 = self.git("rev-parse", "HEAD")
        self.receipt(1, "PROVED", "- 1. [use] app.py: x -> bad -> ok. Evidence: run", sha1)
        self.commit("check-1")
        (self.repo / "app.py").write_text("a = 3\n")
        self.commit("code 2")
        sha2 = self.git("rev-parse", "HEAD")
        self.receipt(2, "PROVED", "- 1. [use] app.py (carried from check-1): x -> bad -> ok. Evidence: run", sha2)
        self.commit("check-2")
        self.assertEqual(self.next()["step"], "fix")
        # 2) Twice-carried [use] defect escalates to human instead of looping fix.
        notes.write_text("Dispute: intentional behavior.\n")
        self.commit("rebuttal")
        self.receipt(3, "PROVED", "- 1. [use] app.py (carried from check-1): x -> bad -> ok. Evidence: run", sha2)
        self.commit("check-3")
        n = self.next()
        self.assertEqual(n["step"], "human")
        self.assertIn("defect 1 carried unchanged across two checks", n["blocker"])
        self.assertIn("➡️ A. Accept", n["blocker"])
        # Non-carried defect or BROKEN row still routes to fix.
        self.receipt(3, "BROKEN", "- 1. [use] app.py (carried from check-1): x -> bad -> ok. Evidence: run", sha2)
        self.commit("check-3 broken")
        self.assertEqual(self.next()["step"], "fix")
        self.receipt(3, "PROVED", "- 1. [use] app.py (carried from check-2): x -> bad -> ok. Evidence: run", sha2)
        self.commit("check-3 carried from check-2")
        self.assertEqual(self.next()["step"], "human")
        # Accepting with newest sha closes the carried defect.
        with spec.open("a") as f:
            f.write(f'\n## Accepted\n- Defect 1 · disputed · "accept it" · 2026-11-23 · {sha2}\n')
        self.commit("accept newest sha")
        self.assertEqual(self.next()["step"], "done")

    def test_next_treats_accepted_rows_as_closed_in_late_checks(self):
        spec, notes = self.run_dir / "spec.md", self.run_dir / "notes.md"
        (self.repo / "app.py").write_text("a = 2\n")
        self.commit("code 1")
        sha1 = self.git("rev-parse", "HEAD")
        self.receipt(1, "WAITING", "- none", sha1)
        self.commit("check-1")
        with spec.open("a") as f:
            f.write(f'\n## Accepted\n- Row 1 · ok · "fine" · 2026-11-23 · {sha1}\n')
        self.commit("accept row 1")
        (self.repo / "app.py").write_text("a = 3\n")
        self.commit("code 2")
        sha2 = self.git("rev-parse", "HEAD")
        notes.write_text("Checks allowed: 2\n")
        (self.run_dir / "receipts/check-2.md").write_text(
            f"# check-2 @ {sha2} · GPT-6.1 Sol · high\n| # | Verdict | Evidence |\n|---|---|\n"
            f"| 1 | ACCEPTED | accepted in check-1 |\n| 2 | WAITING | `cmd` -> wait |\n\n## Defects\n- none\n\n## Maybes\n- <none>\n")
        self.commit("check-2")
        (self.repo / "app.py").write_text("a = 4\n")
        self.commit("late code")
        self.assertIn("2 checks used of 2 and check is next", self.next()["blocker"])
        with spec.open("a") as f:
            f.write(f'- Row 2 · wait · "fine" · 2026-11-23 · {sha2}\n')
        self.commit("accept row 2")
        self.assertEqual(self.next()["step"], "done")

    def test_next_routes_blocked_check_to_rerun_only_with_matching_yes_supply(self):
        notes = self.run_dir / "notes.md"
        (self.repo / "app.py").write_text("a = 2\n")
        self.commit("code 1")
        sha1 = self.git("rev-parse", "HEAD")
        self.receipt(1, "BLOCKED", "- none", sha1)
        self.commit("check-1")
        self.assertEqual(self.next()["step"], "human")
        # An unrelated notes.md commit stays stopped on the BLOCKED question.
        notes.write_text("Checks allowed: 1\nStarted local service.\n")
        self.commit("unrelated note")
        n = self.next()
        self.assertEqual(n["step"], "human")
        self.assertIn("could not prove", n["blocker"])
        # Supplying Yes: supply check-1 routes to check-2 with no code change and without tripping the check cap.
        with notes.open("a") as f:
            f.write('Yes: supply check-1 · "token set" · 2026-11-30\n')
        self.commit("supply check-1")
        n = self.next()
        self.assertEqual((n["step"], n["n"], n["blocker"]), ("check", 2, None))
        # A subsequent BLOCKED check-2 does not match Yes: supply check-1.
        self.receipt(2, "BLOCKED", "- none", sha1)
        self.commit("check-2")
        self.assertEqual(self.next()["step"], "human")
        # Word boundary: Yes: supply check-10 does not match check-1, and check-1 does not match check-10.
        self.receipt(10, "BLOCKED", "- none", sha1)
        self.commit("check-10")
        self.assertEqual(self.next()["step"], "human")
        with notes.open("a") as f:
            f.write('Yes: supply check-10 · "env fixed" · 2026-11-30\n')
        self.commit("supply check-10")
        n = self.next()
        self.assertEqual((n["step"], n["n"], n["blocker"]), ("check", 4, None))

    def _make_dated_run(self, name, start_ts, end_ts=None):
        repo = Path(self.tmp.name) / name
        repo.mkdir()
        def g(*args, ts=None):
            extra = {"GIT_AUTHOR_DATE": ts, "GIT_COMMITTER_DATE": ts} if ts else None
            return subprocess.run(["git", "-C", str(repo), *args], check=True,
                                  capture_output=True, text=True, env=clean_env(extra)).stdout.strip()
        g("init", "-q")
        g("config", "user.email", "t@example.com")
        g("config", "user.name", "t")
        (repo / "app.py").write_text("a = 1\n")
        g("add", ".")
        g("commit", "-qm", "base", ts=start_ts)
        base = g("rev-parse", "HEAD")
        run_dir = repo / ".jflow/demo"
        (run_dir / "receipts").mkdir(parents=True)
        (run_dir / "spec.md").write_text(SPEC.format(base=base))
        g("add", "-A")
        g("commit", "-qm", "spec", ts=start_ts)
        if end_ts is not None:
            spec = run_dir / "spec.md"
            spec.write_text(spec.read_text().replace("Status: ready", "Status: done"))
            g("add", "-A")
            g("commit", "-qm", "done", ts=end_ts)
        return repo

    def _git_ci_wrapper_env(self, start_ci=None, end_ci=None):
        real_git = shutil.which("git")
        bin_dir = Path(self.tmp.name) / "fake-git-bin"
        bin_dir.mkdir(exist_ok=True)
        wrapper = bin_dir / "git"
        wrapper.write_text(
            f"#!{sys.executable}\n"
            "import os, sys\n"
            f"real = {real_git!r}\n"
            "args = sys.argv[1:]\n"
            "if '--format=%cI' in args:\n"
            "    val = os.environ.get('FAKE_START_CI') if '--reverse' in args else os.environ.get('FAKE_END_CI')\n"
            "    if val is not None:\n"
            "        print(val)\n"
            "        sys.exit(0)\n"
            "os.execv(real, [real, *args])\n"
        )
        wrapper.chmod(0o755)
        extra = {"PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}
        if start_ci is not None:
            extra["FAKE_START_CI"] = start_ci
        if end_ci is not None:
            extra["FAKE_END_CI"] = end_ci
        return clean_env(extra)

    def test_summary_parses_utc_and_offset_timestamps(self):
        # Proof rows 1 and 2: completed and in-progress runs across Z, +00:00, +02:00 and literal %cI strings.
        for label, s_ts, e_ts in (
                ("Z", "2026-01-01T10:00:00Z", "2026-01-01T12:30:00Z"),
                ("+00:00", "2026-01-01T10:00:00+00:00", "2026-01-01T12:30:00+00:00"),
                ("+02:00", "2026-01-01T12:00:00+02:00", "2026-01-01T14:30:00+02:00")):
            with self.subTest(completed=label):
                repo = self._make_dated_run(f"done-{label}", s_ts, e_ts)
                out = subprocess.run([sys.executable, str(SCRIPT), "summary", "demo", "--json", "--repo", str(repo)],
                                     capture_output=True, text=True, env=clean_env())
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertEqual(json.loads(out.stdout)["hours_spec_to_end"], 2.5)
        done_repo = self._make_dated_run("done-wrap", "2026-01-01T10:00:00+00:00", "2026-01-01T12:30:00+00:00")
        for label, s_ci, e_ci in (
                ("literal-Z", "2026-01-01T10:00:00Z", "2026-01-01T12:30:00Z"),
                ("literal-+00:00", "2026-01-01T10:00:00+00:00", "2026-01-01T12:30:00+00:00"),
                ("mixed-Z-offset", "2026-01-01T10:00:00Z", "2026-01-01T14:30:00+02:00")):
            with self.subTest(wrapped_completed=label):
                out = subprocess.run([sys.executable, str(SCRIPT), "summary", "demo", "--json", "--repo", str(done_repo)],
                                     capture_output=True, text=True, env=self._git_ci_wrapper_env(s_ci, e_ci))
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertEqual(json.loads(out.stdout)["hours_spec_to_end"], 2.5)
        anchor = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=2, minutes=30)).replace(microsecond=0)
        in_prog = [
            ("Z", anchor.strftime("%Y-%m-%dT%H:%M:%SZ"), False),
            ("+00:00", anchor.isoformat(), False),
            ("+02:00", anchor.astimezone(dt.timezone(dt.timedelta(hours=2))).isoformat(), False),
            ("literal-Z", anchor.strftime("%Y-%m-%dT%H:%M:%SZ"), True),
            ("literal-+00:00", anchor.isoformat(), True),
        ]
        ready_repo = self._make_dated_run("ready-wrap", anchor.isoformat())
        hours_seen = []
        for label, ts, wrapped in in_prog:
            with self.subTest(in_progress=label):
                repo = ready_repo if wrapped else self._make_dated_run(f"ready-{label}", ts)
                env = self._git_ci_wrapper_env(start_ci=ts) if wrapped else clean_env()
                out = subprocess.run([sys.executable, str(SCRIPT), "summary", "demo", "--json", "--repo", str(repo)],
                                     capture_output=True, text=True, env=env)
                self.assertEqual(out.returncode, 0, out.stderr)
                h = json.loads(out.stdout)["hours_spec_to_end"]
                self.assertIsInstance(h, float)
                self.assertAlmostEqual(h, 2.5, delta=0.1)
                hours_seen.append(h)
        self.assertLessEqual(max(hours_seen) - min(hours_seen), 0.1)

    def test_summary_rejects_malformed_timestamps_on_both_reads(self):
        # Proof row 4: malformed dates fail visibly with a parse error and no JSON on start and end reads.
        repo = self._make_dated_run("bad-ts", "2026-01-01T12:00:00+02:00", "2026-01-01T14:30:00+02:00")
        good = subprocess.run([sys.executable, str(SCRIPT), "summary", "demo", "--json", "--repo", str(repo)],
                              capture_output=True, text=True, env=clean_env())
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual(json.loads(good.stdout)["hours_spec_to_end"], 2.5)
        bad_values = ("not-a-date", "2026-01-01T10:00:00ZZ", "2026-01-01T10:00:00+00:00Z", "2026-01-01T10:00:00z")
        for read in ("start", "end"):
            for bad in bad_values:
                with self.subTest(read=read, value=bad):
                    env = (self._git_ci_wrapper_env(start_ci=bad, end_ci="2026-01-01T12:30:00Z") if read == "start"
                           else self._git_ci_wrapper_env(start_ci="2026-01-01T10:00:00Z", end_ci=bad))
                    out = subprocess.run([sys.executable, str(SCRIPT), "summary", "demo", "--json", "--repo", str(repo)],
                                         capture_output=True, text=True, env=env)
                    self.assertNotEqual(out.returncode, 0)
                    self.assertEqual(out.stdout.strip(), "")
                    self.assertIn("Invalid isoformat string", out.stderr)

if __name__ == "__main__":
    unittest.main()
