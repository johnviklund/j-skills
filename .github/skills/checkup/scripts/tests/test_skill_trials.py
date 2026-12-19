"""Trial reports through the CLI, with isolated fixture repositories."""
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

from env_helper import clean_env

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "skill-trials.py"


class SkillTrialsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.impact = self.root / "impact.md"
        self.a, self.b = self.root / "a", self.root / "b"
        self.a.mkdir()
        self.b.mkdir()

    def rows(self, *rows):
        self.impact.write_text("| Date | Skill | Change | From | Trial until | Outcome |\n"
                               "|---|---|---|---|---|---|\n" + "\n".join(rows))

    def row(self, change="push guard", source="run", outcome="trialing", skill="jflow"):
        return f"| 2026-11-01 | {skill} | {change} | {source} | 3 runs | {outcome} |"

    def tag(self, repo, text):
        path = repo / ".jflow/run/notes.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def scan(self, *args):
        result = subprocess.run([sys.executable, str(SCRIPT), "--impact", str(self.impact),
                                 *args, str(self.a), str(self.b)], capture_output=True, text=True,
                                env=clean_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    def test_saves_across_repos_and_sweep_is_read_only(self):
        self.rows(self.row(), self.row(change="rollback", source="insurance: lost a release"),
                  self.row(outcome="kept"))
        for repo in (self.a, self.b):
            self.tag(repo, "- [saved→skill] 2026-11-01 jflow push guard — stopped a bad push\n")
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(self.scan("--sweep"), [
            "keep · 2026-11-01 · jflow · 2 saves · push guard",
            "insurance · 2026-11-01 · jflow · 0 saves · rollback"])
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_tag_disambiguation(self):
        self.rows(self.row("other"), self.row("Run Routing"))
        for words, counts, warning in [
            ("run routing", [0, 1], None), ("", [0, 0], "matches 2 rows; add words of the change"),
            ("missing", [0, 0], "matches 0 rows; add words of the change")]:
            with self.subTest(words=words):
                self.tag(self.a, f"[saved→skill] 2026-11-01 jflow {words} — stopped it\n")
                out = self.scan("--sweep")
                labels = [line for line in out if not line.startswith("⚠️")]
                for line, count in zip(labels, counts):
                    self.assertIn(f"· {count} save", line)
                if warning:
                    self.assertIn(f"⚠️ tag .jflow/run/notes.md:1 {warning}", out)

    def test_unique_skill_match_and_wrong_keys(self):
        self.rows(self.row(skill="design (new) · jflow"))
        for date, skill, saves in [("2026-11-01", "jflow", 1),
                                   ("2026-11-01", "design", 1),
                                   ("2026-10-31", "jflow", 0),
                                   ("2026-11-01", "checkup", 0)]:
            with self.subTest(date=date, skill=skill):
                self.tag(self.a, f"- [saved→skill] {date} {skill} — stopped it\n")
                self.assertIn(f"· {saves} save", self.scan("--sweep")[-1])

    def worklog(self, after=3, score=4, before=True, repo=None, skill="jflow"):
        entries = []
        for date, count, value in [("2026-10-31", 3 if before else 0, 4),
                                   ("2026-11-02", after, score)]:
            entries.extend(f"## {date} · run-{i}\n- Run: 2 tickets · 1 sessions · "
                           f"{value - 1} review cycles · 1 deviations · 0 findings overturned\n"
                           f"- Skills: {skill}@abc\n" for i in range(count))
        (repo or self.a).joinpath("WORKLOG.md").write_text("\n".join(reversed(entries)))

    def test_jflow_worklog_entries_judge_trials(self):
        entries = [f"## {date} · run-{i} · shipped · model\n- Commits: abc\n- jflow: 4 sessions · "
                   f"{rounds} fix rounds · 5 rows · 0 accepted · {check} · net code +1\n"
                   for date, rounds, check in [("2026-10-31", 2, "check 2 defects"),
                                               ("2026-11-02", 1, "check clean")]
                   for i in range(3)]
        self.a.joinpath("WORKLOG.md").write_text("\n".join(entries))
        self.rows(self.row())
        self.assertIn("numbers better (before 4.0 → after 1.0)", self.scan()[0])

    def test_finished_trial_verdicts(self):
        for score, save, source, expected in [
            (2, False, "run", "✅ 2026-11-01 jflow · push guard · trial complete · kept · numbers better (before 4.0 → after 2.0)"),
            (4, False, "run", "⚠️ 2026-11-01 jflow · push guard · trial complete · 0 saves · numbers not better (before 4.0 → after 4.0) · removal candidate → TODO.md: remove from jflow"),
            (6, True, "run", "✅ 2026-11-01 jflow · push guard · trial complete · kept · 1 save"),
            (6, False, "insurance: release", "✅ 2026-11-01 jflow · push guard · trial complete · kept · insurance: release")]:
            with self.subTest(score=score, save=save, source=source):
                self.rows(self.row(source=source))
                self.worklog(score=score)
                self.tag(self.a, "[saved→skill] 2026-11-01 jflow — stopped it" if save else "")
                self.assertTrue(self.scan()[0].startswith(expected), self.scan())
                self.assertTrue(self.scan("--sweep")[0].startswith(
                    ("keep" if score < 4 or save else "insurance" if "insurance:" in source else "candidate") + " ·"))

    def test_trial_completion_and_missing_evidence(self):
        for count, unit, before, skill, expected in [
            (2, "runs", True, "jflow", []),
            (3, "checkups", True, "jflow", ["open · count checkups by hand"]),
            (3, "runs", False, "jflow", ["numbers unavailable (before n/a → after 4.0)"]),
            (3, "runs", True, "checkup", [])]:
            with self.subTest(count=count, unit=unit, before=before, skill=skill):
                self.rows(self.row().replace("3 runs", f"3 {unit}"))
                self.worklog(after=count, before=before, skill=skill)
                out = self.scan()
                self.assertEqual(len(out), len(expected))
                for needle in expected:
                    self.assertIn(needle, out[0])
                self.assertEqual(len(self.scan("--sweep")), 1)

    def test_worklog_evidence_across_repos(self):
        self.rows(self.row())
        self.worklog(after=2, score=2)
        self.worklog(after=1, score=2, before=False, repo=self.b)
        self.assertIn("numbers better (before 4.0 → after 2.0)", self.scan()[0])

    def test_real_forms_and_numbers_on_every_line(self):
        self.rows(self.row(), self.row(change="rollback"))
        self.impact.write_text("# SKILL-IMPACT — changes to these skills, and what the runs after them showed\n\n"
                               "Mode: autonomous\n\nOne line per change, newest first.\n" + self.impact.read_text())
        self.tag(self.a, "## Execute\n- [durable→memory] Keep evidence\n"
                 "- [saved→skill] 2026-11-01 jflow push guard — stopped it [routed → SKILL-IMPACT 2026-11-02]\n")
        self.worklog(score=6)
        out = self.scan("--sweep")
        self.assertEqual(len(out), 2)
        self.assertTrue(all("· numbers not better (before 4.0 → after 6.0)" in line for line in out))
        self.assertIn("kept · 1 save · numbers not better (before 4.0 → after 6.0)", self.scan()[0])

    def test_date_windows_and_incomplete_worklog_blocks(self):
        self.rows(self.row())
        dates = [f"2026-10-{day}" for day in range(27, 32)] + [f"2026-11-{day:02}" for day in range(1, 7)]
        blocks = [f"## {date} · run\n- Run: {score} review cycles · 0 deviations\n- Skills: jflow@abc\n"
                  for date, score in zip(dates, [20, 15, 9, 6, 3, 99, 1, 2, 3, 10, 14])]
        malformed = "## 2026-10-31 · incomplete\n- Run: 90 review cycles · 0 deviations\n- Skills: jflow@abc\n"
        incomplete = [malformed.replace(part, "") for part in
                      ["2026-10-31", "90 review cycles", "0 deviations", "- Skills: jflow@abc"]]
        for repo, subset in [(self.a, blocks[::2]), (self.b, blocks[1::2])]:
            (repo / "WORKLOG.md").write_text("# WORKLOG\nPreamble\n" + "\n".join(reversed(subset + incomplete)))
        self.assertIn("numbers better (before 6.0 → after 2.0)", self.scan()[0])

    def test_cli_defaults_deduplication_and_path_errors(self):
        self.rows(self.row())
        self.tag(self.a, "[saved→skill] 2026-11-01 jflow — stopped it\n")
        installed = self.root / "skills/checkup/scripts/skill-trials.py"
        installed.parent.mkdir(parents=True)
        installed.write_bytes(SCRIPT.read_bytes())
        impact = self.root / "skills/checkup/SKILL-IMPACT.md"
        impact.parent.mkdir(exist_ok=True)
        impact.write_bytes(self.impact.read_bytes())
        for script, args, code, needle in [
            (SCRIPT, ["--impact", str(self.impact), "--sweep"], 0, "· 1 save ·"),
            (SCRIPT, ["--impact", str(self.impact), "--sweep", str(self.a), str(self.a)], 0, "· 1 save ·"),
            (SCRIPT, ["--impact", str(self.impact), str(self.root / "absent-repo")], 2, "absent-repo"),
            (SCRIPT, ["--impact", str(self.root / "absent-impact")], 2, "absent-impact"),
            (installed, ["--sweep"], 0, "· 1 save ·")]:
            with self.subTest(script=script, args=args):
                result = subprocess.run([sys.executable, str(script), *args], cwd=self.a,
                                        capture_output=True, text=True, env=clean_env())
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertIn(needle, result.stdout if code == 0 else result.stderr)

    def test_report_identifies_each_change(self):
        self.rows(*(self.row(change).replace("2026-11-01", "2026-10-30") for change in
                    ["tests.md: a fixture copies every real form", "Run routing tables override model and effort"]))
        self.worklog()
        out = self.scan()
        for line, words in zip(out, ["tests.md: a fixture copies every real…", "Run routing tables override model and…"]):
            self.assertIn(f"2026-10-30 jflow · {words} · trial complete · 0 saves · numbers unavailable", line)
        self.assertEqual(len(out), 2)
        self.rows(self.row("manual trial").replace("3 runs", "3 checkups"))
        self.assertEqual(self.scan(), ["⚠️ 2026-11-01 jflow · manual trial · open · count checkups by hand"])

    def test_closed_row_saves(self):
        archive = self.impact.with_name("SKILL-IMPACT_ARCHIVE.md")
        for location in ("impact", "archive", "missing"):
            with self.subTest(location=location):
                self.rows(self.row("other"), *([self.row(outcome="kept")] if location == "impact" else []))
                if location == "archive":
                    archive.write_text(self.row(outcome="kept"))
                elif archive.exists():
                    archive.unlink()
                self.tag(self.a, "[saved→skill] 2026-11-01 jflow push guard — stopped it\n")
                warning = ["⚠️ tag .jflow/run/notes.md:1 matches 0 rows; add words of the change"]
                self.assertEqual(self.scan("--sweep"), (warning if location == "missing" else []) +
                                 ["candidate · 2026-11-01 · jflow · 0 saves · other"])

    def test_escaped_pipe_rows(self):
        self.rows(self.row(r"Risk: cheap\|costly\|irreversible"))
        self.impact.with_name("SKILL-IMPACT_ARCHIVE.md").write_text(self.row(r"lint \| tail; git commit", outcome="kept"))
        self.tag(self.a, r"[saved→skill] 2026-11-01 jflow lint \| tail; git commit — stopped it")
        self.assertEqual(self.scan("--sweep"), [r"candidate · 2026-11-01 · jflow · 0 saves · Risk: cheap\|costly\|irreversible"])

    def test_trial_without_after_runs(self):
        self.rows(self.row())
        self.worklog(after=0)
        self.assertTrue(self.scan("--sweep")[0].endswith("numbers unavailable (before 4.0 → after n/a)"))
        self.assertEqual(self.scan(), [])

    def test_finished_multiskill_candidate(self):
        self.rows(self.row(skill="design (new) · jflow"))
        self.worklog()
        self.assertTrue(self.scan()[0].endswith("removal candidate → TODO.md: remove from design"))

    def test_removal_candidate_routing_by_mode(self):
        gh, plain = "removal candidate → todo Backlog issue: remove from jflow", "removal candidate → TODO.md: remove from jflow"
        self.rows(self.row())
        self.worklog()
        self.worklog(repo=self.b)
        subprocess.run(["git", "init", "-q", str(self.a)], check=True, env=clean_env())
        subprocess.run(["git", "-C", str(self.a), "config", "--local", "jflow.mode", "github"], check=True,
                       env=clean_env())
        neutral, no_path = self.root / "neutral", clean_env({"PATH": ""})
        neutral.mkdir()
        for name, cwd, args, env, expected in [
            ("cwd is github repo", self.a, [], None, gh),
            ("first repo github, second file mode", neutral, [self.a, self.b], None, gh),
            ("file-mode first repo from github cwd", self.a, [self.b], None, plain),
            ("--github overrides file-mode first repo", self.a, ["--github", self.b], None, gh),
            ("no git on PATH", self.a, [self.b], no_path, plain),
            ("sweep unchanged", self.a, ["--sweep", self.b], None,
             "candidate · 2026-11-01 · jflow · 0 saves · push guard · numbers not better (before 4.0 → after 4.0)")]:
            with self.subTest(name):
                result = subprocess.run([sys.executable, str(SCRIPT), "--impact", str(self.impact), *map(str, args)],
                                        cwd=cwd, env=env or clean_env(), capture_output=True, text=True)
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                self.assertEqual(result.stdout.splitlines()[0].split(" · ")[-1] if "sweep" not in name
                                 else result.stdout.splitlines()[0], expected)

    def test_change_at_six_word_boundary(self):
        self.rows(self.row("one two three four five six"))
        self.worklog()
        self.assertIn(" · one two three four five six · trial complete", self.scan()[0])

    def test_bad_archive_row_names_location(self):
        self.rows(self.row())
        for cells, row in [(5, self.row().replace(" | run", "")),
                           (7, self.row(change="push | guard"))]:
            with self.subTest(cells=cells):
                self.impact.with_name("SKILL-IMPACT_ARCHIVE.md").write_text("# Archive\n\n" + row)
                result = subprocess.run([sys.executable, str(SCRIPT), "--impact", str(self.impact), str(self.a)],
                                        capture_output=True, text=True, env=clean_env())
                self.assertEqual(result.returncode, 2)
                self.assertIn("SKILL-IMPACT_ARCHIVE.md:3", result.stderr)
                self.assertIn(f"got {cells}", result.stderr)


class IsolationTests(unittest.TestCase):
    def test_inherited_git_and_jflow_env_ignored(self):
        tests_dir = pathlib.Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            hooks_dir, hook_log = root / "hooks", root / "hooks.log"
            hooks_dir.mkdir()
            for hook in ("pre-commit", "commit-msg", "post-commit", "pre-push"):
                p = hooks_dir / hook
                p.write_text(f'#!/bin/sh\necho {hook} >> "{hook_log}"\nexit 1\n')
                p.chmod(0o755)
            gitconfig = root / "global.gitconfig"
            gitconfig.write_text(f"[jflow]\n\tmode = github\n[core]\n\thooksPath = {hooks_dir}\n")
            jflow_cfg = root / "jflow.json"
            jflow_cfg.write_text('{"schema_version": 1, "mode": "github"}\n')
            polluted = {
                **os.environ,
                "PYTHONPATH": str(tests_dir),
                "GIT_DIR": str(root / "missing-git-dir"),
                "GIT_CONFIG_GLOBAL": str(gitconfig),
                "GIT_CONFIG_PARAMETERS": f"'core.hooksPath={hooks_dir}' 'jflow.mode=github'",
                "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": "core.hooksPath",
                "GIT_CONFIG_VALUE_0": str(hooks_dir),
                "JFLOW_CONFIG": str(jflow_cfg),
                "JFLOW_GH_LOCAL": "1",
                "JFLOW_TRUSTED_DECISIONS": str(root / "bad-decisions.jsonl"),
                "GH_REPO": "evil/repo",
            }
            targets = [
                "test_config_scan.ConfigScanTests.test_secret_is_red_when_tracked_and_never_printed",
                "test_corrections.ClaudeTests.test_ClaudeTests_repo_subdirectory",
                "test_memory_layout.MemoryLayoutTests.test_rule_picks_an_ordinary_brain_folder_in_the_active_worktree",
                "test_skill_trials.SkillTrialsTests.test_removal_candidate_routing_by_mode",
            ]
            result = subprocess.run([sys.executable, "-m", "unittest", *targets],
                                    cwd=tests_dir, env=polluted, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertFalse(hook_log.exists(), hook_log.read_text() if hook_log.exists() else "")
