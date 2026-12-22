"""Safety regression tests for JFlow Priorities 1, 2 and 3."""
import json
import os
import re
import shlex
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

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

    def _cfg(self, name, done_policy):
        return self.file(name, json.dumps({"schema_version": 1, "done_policy": done_policy}))

    def _pr_records(self, pr_num=7):
        return [json.loads(c["body"].split("```json\n", 1)[1].split("\n```", 1)[0])
                for c in self.load()["comments"].get(str(pr_num), [])
                if c["body"].startswith("<!-- jflow:record ")]

    def _queue_done_raw(self, sha, pr_num=7, checks=1):
        outbox = self.box() / "outbox.jsonl"
        outbox.parent.mkdir(parents=True, exist_ok=True)
        rec = {"v": 1, "step": "done", "sha": sha, "model": "m", "effort": "high", "summary": {"checks": checks}}
        items = [
            {"op": "pr", "do": "ready", "sha": sha, "branch": "jflow/32", "nwo": "o/r",
             "issue": 32, "target_ref": "refs/heads/jflow/32", "at": "2026-01-01T00:05:00Z"},
            {"op": "api", "path": f"repos/o/r/issues/{pr_num}/comments",
             "body": {"body": f"<!-- jflow:record v1 sha={sha} -->\n```json\n{json.dumps(rec)}\n```"},
             "missing": False, "method": None, "nwo": "o/r", "issue": 32, "at": "2026-01-01T00:05:01Z"},
        ]
        with outbox.open("a", encoding="utf-8") as f:
            for it in items:
                f.write(json.dumps(it) + "\n")

    def test_row1_replay_56_shape_direct_and_staged(self):
        cfg = self._cfg("exact_suites.json", {
            "exact_head": True,
            "required_suites": [
                {"name": "unit", "command": [sys.executable, "-c", "print('unit ok')"]},
                {"name": "lint", "command": f"{sys.executable} -c \"print('lint ok')\""},
            ],
        })
        self.git(self.repo, "checkout", "-qb", "jflow/32")
        self.ok("pr", "#32", "create", "--title", "jflow #32", "--config", cfg)
        sha_a = self.code()
        self.ok("record", "#32", "build", "--model", "m", "--effort", "high", "--config", cfg)
        self.ok("record", "#32", "check", "--model", "m", "--effort", "high",
                "--file", self.file("r1.md", tg.receipt(1, sha_a)), "--config", cfg)
        self.ok("pr", "#32", "push", "--config", cfg)
        # Commit WORKLOG.md at B after check-1 @ A (the #56 shape).
        (self.repo / "WORKLOG.md").write_text("## 2026-12-21 · #32\n")
        self.git(self.repo, "add", "WORKLOG.md")
        self.git(self.repo, "commit", "-qm", "worklog")
        sha_b = self.head()

        # Direct stale attempts all fail with zero done records and PR staying draft.
        for args in (("validate", "#32", "done"), ("pr", "#32", "ready"),
                     ("record", "#32", "done", "--model", "m", "--effort", "high")):
            self.fails(*args, "--config", cfg)
        self.assertEqual([r for r in self._pr_records() if r.get("step") == "done"], [])
        self.assertTrue(self.load()["pulls"][0]["draft"])

        # Staged JFLOW_GH_LOCAL=1 attempts also fail, and sync refuses hand-queued stale completion.
        self.ok("stage", "#32", "--config", cfg)
        self.dead()
        for args in (("validate", "#32", "done"), ("pr", "#32", "ready"),
                     ("record", "#32", "done", "--model", "m", "--effort", "high")):
            self.fails(*args, "--config", cfg, local=True)
        self._queue_done_raw(sha_b)
        self.dead(False)
        self.fails("sync", "#32", "--config", cfg)
        (self.box() / "outbox.jsonl").unlink()
        self.assertEqual([r for r in self._pr_records() if r.get("step") == "done"], [])
        self.assertTrue(self.load()["pulls"][0]["draft"])

        # Prove B, pass required suites on B, and complete in staged mode without any extra worklog commit.
        self.ok("stage", "#32", "--config", cfg)
        self.dead()
        self.ok("record", "#32", "check", "--model", "m", "--effort", "high",
                "--file", self.file("r2.md", tg.receipt(2, sha_b)), "--config", cfg, local=True)
        self.ok("suites", "#32", "--config", cfg, local=True)
        self.ok("validate", "#32", "done", "--config", cfg, local=True)
        self.ok("pr", "#32", "push", "--config", cfg, local=True)
        self.ok("pr", "#32", "edit", "--body-file", self.file("body.md", "Done\n\nCloses #32\n"), "--config", cfg, local=True)
        self.ok("pr", "#32", "ready", "--config", cfg, local=True)
        self.ok("record", "#32", "done", "--model", "m", "--effort", "high", "--config", cfg, local=True)
        queued = [json.loads(l) for l in (self.box() / "outbox.jsonl").read_text().splitlines() if l.strip()]
        done_steps = [json.loads(it["body"]["body"].split("```json\n", 1)[1].split("\n```", 1)[0])["step"]
                      for it in queued if it.get("op") == "api" and "jflow:record" in ((it.get("body") or {}).get("body") or "")]
        self.assertEqual(done_steps, ["check", "done"])
        self.assertEqual(self.calls(), [])
        self.dead(False)
        self.ok("sync", "#32", "--config", cfg)
        self.assertEqual(self.head(), sha_b)
        self.assertEqual(self.git(self.remote, "rev-parse", "refs/heads/jflow/32"), sha_b)
        self.assertFalse(self.load()["pulls"][0]["draft"])
        done_recs = [r for r in self._pr_records() if r.get("step") == "done"]
        self.assertEqual(len(done_recs), 1)
        self.assertEqual(done_recs[0]["summary"]["checks"], 2)
        self.assertEqual(sum(1 for c in self.calls() if c[:2] == ["pr", "ready"]), 1)

    def test_row2_exact_head_blocks_worklog_empty_commit_and_contradictory_config(self):
        cfg = self._cfg("exact.json", {"exact_head": True})
        bad_cfg = self._cfg("contradict.json", {"exact_head": True, "bookkeeping_paths": ["WORKLOG.md"]})
        self.assertIn("exact_head", self.fails("seat", "build", "--config", bad_cfg))

        self.git(self.repo, "checkout", "-qb", "jflow/32")
        self.ok("pr", "#32", "create", "--title", "t", "--config", cfg)
        sha_a = self.code()
        self.ok("record", "#32", "check", "--model", "m", "--effort", "high",
                "--file", self.file("r1.md", tg.receipt(1, sha_a)), "--config", cfg)
        self.ok("pr", "#32", "push", "--config", cfg)

        for kind in ("worklog", "empty"):
            with self.subTest(kind=kind):
                self.git(self.repo, "reset", "-q", "--hard", sha_a)
                if kind == "worklog":
                    (self.repo / "WORKLOG.md").write_text("## entry\n")
                    self.git(self.repo, "add", "WORKLOG.md")
                    self.git(self.repo, "commit", "-qm", "worklog")
                else:
                    self.git(self.repo, "commit", "-q", "--allow-empty", "-m", "empty bump")
                sha_b = self.head()
                for args in (("validate", "#32", "done"), ("pr", "#32", "ready"),
                             ("record", "#32", "done", "--model", "m", "--effort", "high")):
                    err = self.fails(*args, "--config", cfg)
                    self.assertIn(sha_b[:12], err)
                    self.assertIn(sha_a[:12], err)
                    self.assertIn("local ", err)
                    self.assertIn("published ", err)
                    self.assertIn("checked ", err)
                self._queue_done_raw(sha_b)
                err_sync = self.fails("sync", "#32", "--config", cfg)
                self.assertIn(sha_b[:12], err_sync)
                self.assertIn(sha_a[:12], err_sync)
                self.assertIn("published ", err_sync)
                (self.box() / "outbox.jsonl").unlink()
                # Even after a hand-posted stale done record, replay ignores it and next routes to check-2.
                self.post(7, "record", '```json\n' + json.dumps({"v": 1, "step": "done", "sha": sha_b}) + '\n```', sha=sha_b)
                nxt = json.loads(self.ok("next", "#32", "--json", "--config", cfg))
                self.assertEqual((nxt["step"], nxt["n"]), ("check", 2))
                # check-2 on the empty commit (or worklog commit) must validate cleanly without deadlocking.
                self.ok("validate", "#32", "check", "--file", self.file(f"r2_{kind}.md", tg.receipt(2, sha_b)), "--config", cfg)

    def test_row3_required_suites_block_unverified_states_direct_and_staged(self):
        gate_file = self.tmp / "suite2.ok"
        cmd1 = [sys.executable, "-c", "print(1)"]
        cmd2 = [sys.executable, "-c", f"import pathlib, sys; sys.exit(0 if pathlib.Path({str(gate_file)!r}).exists() else 2)"]
        cfg = self._cfg("suites.json", {
            "required_suites": [
                {"name": "s1", "command": cmd1},
                {"name": "s2", "command": cmd2},
            ],
        })
        self.git(self.repo, "checkout", "-qb", "jflow/32")
        self.ok("pr", "#32", "create", "--title", "t", "--config", cfg)
        sha_a = self.code()
        self.ok("record", "#32", "check", "--model", "m", "--effort", "high",
                "--file", self.file("r1.md", tg.receipt(1, sha_a)), "--config", cfg)
        self.ok("pr", "#32", "push", "--config", cfg)

        def assert_blocked(expected_status, expected_cmd_part, sha):
            for mode_local in (False, True):
                if mode_local:
                    self.ok("stage", "#32", "--config", cfg)
                    self.dead()
                for args in (("validate", "#32", "done"), ("pr", "#32", "ready"),
                             ("record", "#32", "done", "--model", "m", "--effort", "high")):
                    err = self.fails(*args, "--config", cfg, local=mode_local)
                    self.assertIn(expected_status, err)
                    self.assertIn(expected_cmd_part, err)
                    self.assertIn(sha[:12], err)
                    self.assertIn("jflow.py suites '#32'", err)
                if mode_local:
                    self._queue_done_raw(sha)
                    self.dead(False)
                    err_s = self.fails("sync", "#32", "--config", cfg)
                    self.assertIn(expected_status, err_s)
                    self.assertIn(expected_cmd_part, err_s)
                    self.assertIn(sha[:12], err_s)
                    self.assertIn("jflow.py suites '#32'", err_s)
                    (self.box() / "outbox.jsonl").unlink()
            self.assertTrue(self.load()["pulls"][0]["draft"])

        # 1. No suite run yet -> missing.
        assert_blocked("missing", "print(1)", sha_a)
        # Hand-posted done record without suites is ignored during replay.
        self.post(7, "record", '```json\n' + json.dumps({"v": 1, "step": "done", "sha": sha_a}) + '\n```', sha=sha_a)
        self.assertEqual(json.loads(self.ok("next", "#32", "--json", "--config", cfg))["step"], "done")

        # 2. One failing suite (s2 fails because gate_file absent).
        err_run = self.fails("suites", "#32", "--config", cfg)
        self.assertIn("failed", err_run)
        self.assertIn("suite2.ok", err_run)
        self.assertIn(sha_a[:12], err_run)
        assert_blocked("failed", "suite2.ok", sha_a)

        # 3. One missing suite (run only s1; remove s2 from suites.json by running fresh --suite s1 after deleting file).
        (self.box() / "suites.json").unlink()
        self.ok("suites", "#32", "--suite", "s1", "--config", cfg)
        assert_blocked("missing", "suite2.ok", sha_a)

        # 4. Incomplete suite record.
        sp = self.box() / "suites.json"
        data = json.loads(sp.read_text())
        data["suites"]["s2"] = {"name": "s2", "command": cmd2, "status": "incomplete", "returncode": None, "at": "2026-01-01T00:00:00Z"}
        sp.write_text(json.dumps(data))
        assert_blocked("incomplete", "suite2.ok", sha_a)

        # 5. Passing suites from an older commit SHA -> stale after moving HEAD and rechecking.
        gate_file.write_text("ok\n")
        self.ok("suites", "#32", "--config", cfg)
        sha_b = self.code(text="x = 2\n")
        self.ok("record", "#32", "check", "--model", "m", "--effort", "high",
                "--file", self.file("r2.md", tg.receipt(2, sha_b)), "--config", cfg)
        self.ok("pr", "#32", "push", "--config", cfg)
        assert_blocked("stale", "print(1)", sha_b)

        # Dirty working tree refuses suites runner.
        (self.repo / "dirty.py").write_text("d = 1\n")
        self.assertIn("dirty.py", self.fails("suites", "#32", "--config", cfg))
        (self.repo / "dirty.py").unlink()

        # Pass suites on sha_b -> direct completion succeeds once!
        self.ok("suites", "#32", "--config", cfg)
        self.ok("validate", "#32", "done", "--config", cfg)
        self.ok("pr", "#32", "ready", "--config", cfg)
        self.ok("record", "#32", "done", "--model", "m", "--effort", "high", "--config", cfg)
        self.assertFalse(self.load()["pulls"][0]["draft"])
        self.assertEqual(json.loads(self.ok("next", "#32", "--json", "--config", cfg))["step"], None)

    def test_row4_published_head_queued_drift_and_live_done_reuse(self):
        cfg = self._cfg("exact_live.json", {"exact_head": True})
        spec = self.spec(gate="deploy to staging").replace(
            "| 2 | b | cli | x | y | keep | green |",
            "| 2 | b | cli | x | y | live | red |",
        )
        self.set_spec(spec)
        self.git(self.repo, "checkout", "-qb", "jflow/32")
        self.ok("pr", "#32", "create", "--title", "t", "--config", cfg)
        sha_a = self.code()
        self.ok("record", "#32", "check", "--model", "m", "--effort", "high",
                "--file", self.file("r1.md", tg.receipt(1, sha_a, v2="WAITING")), "--config", cfg)
        self.post(7, "notes", 'Yes: gate · "go" · 2026-12-21\n', sha=sha_a)
        self.post(7, "notes", "Live done: 2026-12-21\nstaging deploy ok\n", sha=sha_a)
        self.ok("record", "#32", "check", "--model", "m", "--effort", "high",
                "--file", self.file("r2.md", tg.receipt(2, sha_a, v2="PROVED")), "--config", cfg)

        # 1. Direct pr ready when remote PR head differs from local HEAD -> refused naming both with zero writes.
        s = self.load()
        s["pulls"][0]["sha"] = self.base
        self.save(s)
        self.log.write_text("")
        err_pub = self.fails("pr", "#32", "ready", "--config", cfg)
        self.assertIn(sha_a[:12], err_pub)
        self.assertIn(self.base[:12], err_pub)
        self.assertTrue(self.load()["pulls"][0]["draft"])
        self.assertEqual([c for c in self.calls() if c[:2] == ["pr", "ready"]], [])
        s = self.load()
        s["pulls"][0].pop("sha", None)
        self.save(s)
        self.ok("pr", "#32", "push", "--config", cfg)

        # 2. Queued done record at A against push_sha B -> refused naming both commits with zero writes.
        self.ok("stage", "#32", "--config", cfg)
        self.dead()
        self.ok("pr", "#32", "ready", "--config", cfg, local=True)
        self.ok("record", "#32", "done", "--model", "m", "--effort", "high", "--config", cfg, local=True)
        # Commit WORKLOG.md at B before sync so push_sha is B while queued pr ready / done are at A.
        (self.repo / "WORKLOG.md").write_text("## 2026-12-21 · #32\n")
        self.git(self.repo, "add", "WORKLOG.md")
        self.git(self.repo, "commit", "-qm", "worklog")
        sha_b = self.head()
        self.dead(False)
        self.log.write_text("")
        err_drift = self.fails("sync", "#32", "--expected-sha", sha_b, "--config", cfg)
        self.assertIn(sha_a[:12], err_drift)
        self.assertIn(sha_b[:12], err_drift)
        self.assertTrue(self.load()["pulls"][0]["draft"])
        self.assertEqual([r for r in self._pr_records() if r.get("step") == "done"], [])
        self.assertEqual(self.git(self.remote, "rev-parse", "refs/heads/jflow/32"), sha_a)
        # Also test a lone queued done record at A against push_sha B (no queued pr ready).
        outbox = self.box() / "outbox.jsonl"
        lines = [l for l in outbox.read_text().splitlines() if l.strip()]
        outbox.write_text(lines[1] + "\n")
        err_done_drift = self.fails("sync", "#32", "--expected-sha", sha_b, "--config", cfg)
        self.assertIn(sha_a[:12], err_done_drift)
        self.assertIn(sha_b[:12], err_done_drift)
        self.assertEqual([r for r in self._pr_records() if r.get("step") == "done"], [])
        outbox.unlink()

        # 3. Post-WORKLOG.md recheck with Live done: present routes to check-3, NOT live!
        nxt = json.loads(self.ok("next", "#32", "--json", "--config", cfg))
        self.assertEqual((nxt["step"], nxt["n"]), ("check", 3))
        self.ok("record", "#32", "check", "--model", "m", "--effort", "high",
                "--file", self.file("r3.md", tg.receipt(3, sha_b, v2="PROVED")), "--config", cfg)
        self.ok("pr", "#32", "push", "--config", cfg)
        self.log.write_text("")
        self.ok("pr", "#32", "ready", "--config", cfg)
        self.ok("record", "#32", "done", "--model", "m", "--effort", "high", "--config", cfg)
        self.assertFalse(self.load()["pulls"][0]["draft"])
        done_recs = [r for r in self._pr_records() if r.get("step") == "done"]
        self.assertEqual(len(done_recs), 1)
        self.assertEqual(done_recs[0]["summary"]["checks"], 3)
        self.assertEqual(sum(1 for c in self.calls() if c[:2] == ["pr", "ready"]), 1)

    def test_fix_check1_retry_shell_quoting_and_published_replay_drift(self):
        # Defect 1: emitted Retry command quotes #32 so /bin/sh runs the suite instead of treating #32 as a comment.
        cfg = self._cfg("exact_retry.json", {
            "exact_head": True,
            "required_suites": [{"name": "ok", "command": [sys.executable, "-c", "print('ok')"]}],
        })
        self.git(self.repo, "checkout", "-qb", "jflow/32")
        self.ok("pr", "#32", "create", "--title", "t", "--config", cfg)
        sha_a = self.code()
        self.ok("record", "#32", "check", "--model", "m", "--effort", "high",
                "--file", self.file("r1.md", tg.receipt(1, sha_a)), "--config", cfg)
        self.ok("pr", "#32", "push", "--config", cfg)
        err = self.fails("validate", "#32", "done", "--config", cfg)
        m = re.search(r"Retry: (jflow\.py suites .+?)(?: \(local |\n|$)", err)
        self.assertIsNotNone(m, err)
        retry_shell = m.group(1).replace("jflow.py", f"{shlex.quote(sys.executable)} {shlex.quote(str(SCRIPT))}", 1)
        env = dict(os.environ, PATH=f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}", GH_STUB=str(self.state),
                   GH_LOG=str(self.log), STUB_REMOTE=str(self.remote), GITLEAKS_LOG=str(self.leaks))
        res = subprocess.run(["/bin/sh", "-c", retry_shell], cwd=self.repo, env=env, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.ok("validate", "#32", "done", "--config", cfg)
        self.ok("pr", "#32", "ready", "--config", cfg)
        self.ok("record", "#32", "done", "--model", "m", "--effort", "high", "--config", cfg)
        self.assertEqual(json.loads(self.ok("next", "#32", "--json", "--config", cfg))["step"], None)

        # Defect 2: another checkout publishes commit B while this checkout stays at checked A under exact_head.
        other = self.tmp / "other"
        subprocess.run(["git", "clone", "-q", str(self.remote), str(other)], check=True, env=tg.clean_env())
        for args in (("config", "user.email", "t@example.com"), ("config", "user.name", "t"),
                     ("config", "commit.gpgsign", "false"), ("checkout", "-q", "jflow/32")):
            self.git(other, *args)
        (other / "WORKLOG.md").write_text("## published from other checkout\n")
        self.git(other, "add", "WORKLOG.md")
        self.git(other, "commit", "-qm", "other worklog")
        sha_b = self.git(other, "rev-parse", "HEAD")
        self.git(other, "push", "-q", "origin", "HEAD:refs/heads/jflow/32")
        self.assertEqual(self.head(), sha_a)
        err_val = self.fails("validate", "#32", "done", "--config", cfg)
        self.assertIn(sha_a[:12], err_val)
        self.assertIn(sha_b[:12], err_val)
        nxt = json.loads(self.ok("next", "#32", "--json", "--config", cfg))
        self.assertEqual((nxt["step"], nxt["n"]), ("check", 2))
        # Staged replay also rejects stale done against published B.
        self.ok("stage", "#32", "--config", cfg)
        self.dead()
        nxt_local = json.loads(self.ok("next", "#32", "--json", "--config", cfg, local=True))
        self.assertEqual((nxt_local["step"], nxt_local["n"]), ("check", 2))

    def test_sandbox_placeholders_are_not_dirty_but_real_files_are(self):
        # Claude Code's sandbox binds /dev/null over these paths. Making a device needs root, so
        # only their lstat is faked; git lists the regular files bwrap leaves underneath.
        sys.path.insert(0, str(Path(SCRIPT).parent))
        self.addCleanup(sys.path.remove, str(Path(SCRIPT).parent))
        import jflow
        import jflow_safety
        placeholders = {".bashrc", ".claude/agents"}
        (self.repo / ".claude").mkdir()
        for name in placeholders:
            (self.repo / name).touch()
        real_lstat = os.lstat

        def lstat(path, *args, **kw):
            path = Path(path)
            is_placeholder = path.is_relative_to(self.repo) and str(path.relative_to(self.repo)) in placeholders
            return os.stat(os.devnull) if is_placeholder else real_lstat(path, *args, **kw)

        def dirty(**kw):
            with mock.patch.object(jflow_safety.os, "lstat", lstat):
                return sorted(jflow_safety.relevant_dirty_files(jflow.git, self.repo, {}, **kw))

        self.assertEqual(dirty(), [])
        self.assertEqual(dirty(file_mode=True), [])
        # Everything git can commit still blocks: an empty file, a link to /dev/null, a tracked edit.
        (self.repo / ".zshrc").touch()
        (self.repo / "null").symlink_to(os.devnull)
        (self.repo / "app.py").write_text("x = 9\n")
        self.assertEqual(dirty(), [".zshrc", "app.py", "null"])
        # A tracked path that turned into a device is a real change too.
        placeholders.add("app.py")
        self.assertIn("app.py", dirty())


if __name__ == "__main__":
    unittest.main()
