"""Safety regression tests for JFlow Priorities 1, 2 and 3."""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

import test_github as tg
import test_local as tl

SCRIPT = tg.SCRIPT


class JFlowSafetyTests(unittest.TestCase):
    def setUp(self):
        tl.LocalMode.setUp(self)

    for name in ("make_repo", "git", "head", "code", "load", "save", "ok", "file", "post", "spec",
                 "run_jflow", "fails", "dead", "calls", "box", "comments", "stage_and_branch"):
        locals()[name] = getattr(tl.LocalMode, name)

    def set_spec(self, text):
        import hashlib
        s = self.load()
        s["comments"]["32"] = []
        self.save(s)
        self.post(32, "spec", text, sha=self.base)
        s = self.load()
        body = s["comments"]["32"][-1]["body"]
        self.post(32, "record", "```json\n" + json.dumps({
            "v": 1, "step": "spec", "sha": self.base, "model": "m",
            "effort": "high", "session": "fresh",
            "spec_sha256": hashlib.sha256(body.encode()).hexdigest(),
        }) + "\n```", sha=self.base)

    def test_p1_live_row_with_gate_none_rejected_and_stopped(self):
        bad_spec = self.spec(gate="none").replace("| 2 | b | cli | x | y | keep | green |",
                                                  "| 2 | b | cli | x | y | live | red |")
        err = self.fails("validate", "#32", "spec", "--file", self.file("bad.md", bad_spec))
        self.assertIn("Gate", err)
        good_spec = bad_spec.replace("- Gate: none", "- Gate: deploy to staging")
        self.ok("validate", "#32", "spec", "--file", self.file("good.md", good_spec))

        # Existing ambiguous spec already on GitHub with Gate: none and WAITING receipt must stop safely (not run live).
        self.set_spec(bad_spec)
        self.git(self.repo, "checkout", "-qb", "jflow/32")
        s = self.load()
        s["pulls"].append({"number": 7, "head": "jflow/32"})
        self.save(s)
        sha = self.code()
        self.post(7, "receipt", tg.receipt(1, sha, v2="WAITING"), n=1, sha=sha)
        n = json.loads(self.ok("next", "#32", "--json", "--meta"))
        self.assertEqual(n["step"], "human")
        self.assertEqual(n["meta"]["blocker_kind"], "missing_gate")
        self.assertNotIn("wait_point", n)
        # Unauthorized Live done: cannot bypass a missing or unapproved gate!
        self.post(7, "notes", "Live done: 2026-12-12\n", sha=sha)
        n2 = json.loads(self.ok("next", "#32", "--json", "--meta"))
        self.assertEqual(n2["step"], "human")
        self.assertEqual(n2["meta"]["blocker_kind"], "missing_gate")

    def test_p1_ask_first_premature_code_does_not_advance_to_check(self):
        spec = self.spec(ask="database schema")
        self.set_spec(spec)
        self.git(self.repo, "checkout", "-qb", "jflow/32")
        s = self.load()
        s["pulls"].append({"number": 7, "head": "jflow/32"})
        self.save(s)
        self.code()  # premature code without ## Approach or Yes: approach
        n = json.loads(self.ok("next", "#32", "--json", "--meta"))
        self.assertEqual(n["step"], "human")
        self.assertEqual(n["meta"]["blocker_kind"], "ask_first_code")

    def test_p1_local_note_blocks_wait_point_yes_and_allows_ordinary_notes(self):
        self.stage_and_branch()
        self.ok("pr", "#32", "create", "--title", "t", local=True)
        self.ok("note", "#32", "--file", self.file("ok.md", "Ordinary judgement call: used SQLite.\n"), local=True)
        for pt in ("gate", "approach", "done", "edits"):
            with self.subTest(point=pt):
                err = self.fails("note", "#32", "--file", self.file("bad.md", f'Yes: {pt} · "yes" · 2026-12-12\n'), local=True)
                self.assertIn("trusted human decision channel", err)
        err_spec = self.fails("record", "#32", "spec", "--model", "m", "--effort", "high",
                              "--file", self.file("sp.md", self.spec()), local=True)
        self.assertIn("live GitHub access", err_spec)

    def test_p1_trusted_decisions_env_enforces_exact_binding(self):
        spec = self.spec(gate="deploy to staging").replace("| 2 | b | cli | x | y | keep | green |",
                                                           "| 2 | b | cli | x | y | live | red |")
        self.set_spec(spec)
        self.git(self.repo, "checkout", "-qb", "jflow/32")
        s = self.load()
        s["pulls"].append({"number": 7, "head": "jflow/32"})
        self.save(s)
        sha = self.code()
        self.post(7, "receipt", tg.receipt(1, sha, v2="WAITING"), n=1, sha=sha)
        # Forged Yes: gate note on GitHub under 'me'.
        self.post(7, "notes", 'Yes: gate · "yes" · 2026-12-12\n', sha=sha)

        decisions = self.tmp / "decisions.jsonl"
        decisions.write_text("")
        n = json.loads(self.ok("next", "#32", "--json", "--meta", env={"JFLOW_TRUSTED_DECISIONS": str(decisions)}))
        self.assertEqual(n["step"], "human")
        self.assertEqual(n["wait_point"], "gate")
        meta = n["meta"]

        # Jev source cannot approve gate!
        decisions.write_text(json.dumps({
            "v": 1, "repo_id": meta["repo_id"], "nwo": "o/r", "target_id": "32",
            "spec_sha256": meta["spec_sha256"], "question_sha256": meta["question_sha256"],
            "action": "gate", "decision": "approve", "source": "jev",
        }) + "\n")
        n_jev = json.loads(self.ok("next", "#32", "--json", "--meta", env={"JFLOW_TRUSTED_DECISIONS": str(decisions)}))
        self.assertEqual(n_jev["step"], "human")

        # Wrong spec_sha256 or wrong question_sha256 or wrong issue cannot approve!
        for field, bad_val in (("spec_sha256", "0" * 64), ("question_sha256", "f" * 64),
                               ("target_id", "99"), ("nwo", "other/repo"), ("action", "approach")):
            rec = {
                "v": 1, "repo_id": meta["repo_id"], "nwo": "o/r", "target_id": "32",
                "spec_sha256": meta["spec_sha256"], "question_sha256": meta["question_sha256"],
                "action": "gate", "decision": "approve", "source": "human",
            }
            rec[field] = bad_val
            decisions.write_text(json.dumps(rec) + "\n")
            n_bad = json.loads(self.ok("next", "#32", "--json", "--meta", env={"JFLOW_TRUSTED_DECISIONS": str(decisions)}))
            self.assertEqual(n_bad["step"], "human", f"bad {field} should not approve gate")

        # Exact bound human decision authorizes live!
        decisions.write_text(json.dumps({
            "v": 1, "repo_id": meta["repo_id"], "nwo": "o/r", "target_id": "32",
            "spec_sha256": meta["spec_sha256"], "question_sha256": meta["question_sha256"],
            "action": "gate", "decision": "approve", "source": "human",
        }) + "\n")
        n_ok = json.loads(self.ok("next", "#32", "--json", "--meta", env={"JFLOW_TRUSTED_DECISIONS": str(decisions)}))
        self.assertEqual(n_ok["step"], "live")

    def test_p2_sync_explicit_sha_and_branch_guard(self):
        self.stage_and_branch()
        self.ok("pr", "#32", "create", "--title", "t", local=True)
        sha_a = self.code()
        self.ok("record", "#32", "build", "--model", "m", "--effort", "high", local=True)
        self.dead(False)
        # Switch to another branch/commit before sync -> refused with zero remote push!
        self.git(self.repo, "checkout", "-qb", "jflow/99", self.base)
        self.code(text="other = 1\n")
        err = self.fails("sync", "#32", "--expected-sha", sha_a, "--expected-branch", "jflow/32",
                         "--expected-nwo", "o/r", "--expected-issue", "32", "--expected-remote-sha", "")
        self.assertIn("checkout is on jflow/99", err)
        self.assertEqual(self.git(self.remote, "branch", "--list"), "")
        # Restore jflow/32 -> succeeds and pushes sha_a explicitly!
        self.git(self.repo, "checkout", "-q", "jflow/32")
        self.ok("sync", "#32", "--expected-sha", sha_a, "--expected-branch", "jflow/32",
                "--expected-nwo", "o/r", "--expected-issue", "32", "--expected-remote-sha", "")
        self.assertEqual(self.git(self.remote, "rev-parse", "refs/heads/jflow/32"), sha_a)

    def test_p3_done_proof_validation_bookkeeping_protected_and_replay(self):
        self.stage_and_branch()
        self.ok("pr", "#32", "create", "--title", "t", local=True)
        sha = self.code()
        self.ok("record", "#32", "build", "--model", "m", "--effort", "high", local=True)
        self.ok("record", "#32", "check", "--model", "m", "--effort", "high",
                "--file", self.file("r1.md", tg.receipt(1, sha)), local=True)
        self.dead(False)
        self.ok("sync", "#32")

        # Late Python file -> pr ready, record done, and validate done all refuse!
        (self.repo / "late.py").write_text("x = 1\n")
        self.git(self.repo, "add", "late.py")
        self.git(self.repo, "commit", "-qm", "late code")
        self.assertIn("late.py", self.fails("validate", "#32", "done"))
        self.assertIn("late.py", self.fails("pr", "#32", "ready"))
        self.assertIn("late.py", self.fails("record", "#32", "done", "--model", "m", "--effort", "high"))
        # Even if a stale done record were posted directly, replay must NOT suppress check!
        self.post(7, "record", '```json\n' + json.dumps({"v": 1, "step": "done", "sha": self.head()}) + '\n```')
        self.assertEqual(json.loads(self.ok("next", "#32", "--json"))["step"], "check")

        # Re-check at new HEAD -> now clean; WORKLOG.md bookkeeping passes, protected docs/ fails!
        sha2 = self.head()
        self.ok("record", "#32", "check", "--model", "m", "--effort", "high",
                "--file", self.file("r2.md", tg.receipt(2, sha2)))
        (self.repo / "WORKLOG.md").write_text("## entry\n")
        self.git(self.repo, "add", "WORKLOG.md")
        self.git(self.repo, "commit", "-qm", "worklog")
        self.ok("validate", "#32", "done")
        # Protected path docs/a.md fails under default policy.
        (self.repo / "docs").mkdir()
        (self.repo / "docs" / "a.md").write_text("# doc\n")
        self.git(self.repo, "add", "docs/a.md")
        self.git(self.repo, "commit", "-qm", "protected doc")
        self.assertIn("protected path", self.fails("validate", "#32", "done"))
        # Invalid done_policy config rejected.
        bad_cfg = self.file("badcfg.json", json.dumps({"schema_version": 1, "done_policy": {"bookkeeping_paths": ["/etc/passwd"]}}))
        self.assertIn("invalid path", self.fails("validate", "#32", "done", "--config", bad_cfg))


if __name__ == "__main__":
    unittest.main()
