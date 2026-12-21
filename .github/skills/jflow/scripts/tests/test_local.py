"""Local-only GitHub mode (JFLOW_GH_LOCAL=1), stage and sync: Proof rows 1 to 6 of #32."""
import hashlib
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from env_helper import clean_env
import test_github as tg

# Before the shared stub: log every call, fail when told to, and serve pull request writes.
PRELUDE = r'''
with open(os.environ["GH_LOG"], "a") as log:
    log.write(json.dumps(args) + "\n")
if s.get("dead"):
    sys.exit(print("gh: live GitHub called in a local-only step", file=sys.stderr) or 1)
def save_exit(out):
    json.dump(s, open(state_path, "w"))
    sys.exit(print(json.dumps(out)))
if args[:2] == ["pr", "ready"]:
    next(p for p in s["pulls"] if str(p["number"]) == args[2])["draft"] = False
    save_exit({})
lose = False  # GitHub saves the comment, and the reply never arrives
if "--input" in args and args[1].endswith("/comments"):
    s["posts"] = s.get("posts", 0) + 1
    lose = s["posts"] == s.get("lose_post")
    if s["posts"] == s.get("fail_post"):
        json.dump(s, open(state_path, "w"))
        sys.exit(print("gh: HTTP 502", file=sys.stderr) or 1)
if re.fullmatch(r"repos/o/r/pulls(/\d+)?", args[1]) and "--input" in args:
    body = json.loads(sys.stdin.read())
    if args[1].endswith("/pulls"):
        pushed = subprocess.run(["git", "--git-dir", os.environ["STUB_REMOTE"], "rev-parse", "-q", "--verify",
                                 "refs/heads/" + body["head"].split(":")[-1]], capture_output=True, text=True).stdout.strip()
        pull = dict(body, number=max([p["number"] for p in s["pulls"]] + [6]) + 1, owner="o", pushed=pushed)
        s["pulls"].append(pull)
        save_exit(pull)
    pull = next(p for p in s["pulls"] if str(p["number"]) == args[1].rsplit("/", 1)[1])
    pull.update(body)
    save_exit(pull)
'''
STUB = tg.STUB[:tg.STUB.rindex("print(json.dumps(out))")] + "print(json.dumps(out))\nsys.exit(int(lose))\n"
STUB = STUB.replace("import json, os, re, sys", "import json, os, re, subprocess, sys").replace(
    "args = sys.argv[1:]\n", "args = sys.argv[1:]\n" + PRELUDE, 1)


class LocalMode(unittest.TestCase):
    def setUp(self):
        tg.GitHubMode.setUp(self)
        (self.bin / "gh").write_text(STUB.replace("{python}", sys.executable))
        (self.bin / "gitleaks").write_text("#!/bin/sh\necho \"$@\" >> \"$GITLEAKS_LOG\"\nexit ${GITLEAKS_EXIT:-0}\n")
        (self.bin / "gitleaks").chmod(0o755)
        self.remote, self.log, self.leaks = self.tmp / "remote.git", self.tmp / "gh.log", self.tmp / "leaks.log"
        subprocess.run(["git", "init", "-q", "--bare", str(self.remote)], check=True, env=clean_env())
        self.git(self.repo, "remote", "add", "origin", str(self.remote))
        s = self.load()
        s["issues"]["32"] = {"number": 32, "title": "Outer host", "body": "Original body"}
        self.save(s)
        self.post(32, "spec", self.spec())
        s = self.load()  # the spec as record spec locks it
        spec = s["comments"]["32"][-1]["body"]
        self.post(32, "record", "```json\n" + json.dumps({"v": 1, "step": "spec", "sha": self.base, "model": "m",
                  "effort": "high", "session": "fresh", "spec_sha256": hashlib.sha256(spec.encode()).hexdigest()}) + "\n```")

    for name in ("make_repo", "git", "head", "code", "load", "save", "ok", "file", "post", "spec"):
        locals()[name] = getattr(tg.GitHubMode, name)

    def run_jflow(self, *args, local=False, env=None, **kw):
        env = dict(GH_LOG=str(self.log), STUB_REMOTE=str(self.remote), GITLEAKS_LOG=str(self.leaks), **(env or {}))
        if local:
            env["JFLOW_GH_LOCAL"] = "1"
        return tg.GitHubMode.run_jflow(self, *args, env=env, **kw)

    def fails(self, *args, **kw):
        out = self.run_jflow(*args, **kw)
        self.assertNotEqual(out.returncode, 0, out.stdout)
        return out.stderr

    def dead(self, flag=True):
        """A gh that fails and logs: any call from a local-only step shows in the log."""
        s = self.load()
        s["dead"] = flag
        self.save(s)
        self.log.write_text("")

    def calls(self):
        return [json.loads(l) for l in self.log.read_text().splitlines()] if self.log.exists() else []

    def box(self):
        return self.repo / ".git/jflow/32"

    def comments(self, number):
        return [c["body"].split()[1] for c in self.load()["comments"].get(str(number), [])]

    def stage_and_branch(self):
        self.ok("stage", "#32")
        self.git(self.repo, "checkout", "-qb", "jflow/32")
        self.dead()

    def test_budget_overrun_queues_no_build(self):
        self.stage_and_branch()
        self.ok("pr", "#32", "create", "--title", "test", local=True)
        self.code()
        outbox = self.box() / "outbox.jsonl"
        before = outbox.read_bytes()
        args = ("record", "#32", "build", "--model", "m", "--effort", "high", "--test-budget")
        self.assertIn("test budget exceeded", self.fails(*args, "9", "8", local=True))
        self.assertEqual(outbox.read_bytes(), before)
        self.ok(*args, "-1", "8", local=True)
        self.assertIn('"test_budget"', self.ok("show", "#32", local=True))

    # Row 1
    def test_local_run_then_sync(self):
        self.stage_and_branch()
        self.assertIn("# demo", self.ok("show", "#32", "--spec", local=True))
        self.ok("pr", "#32", "create", "--title", "jflow #32", local=True)
        self.ok("note", "#32", "--file", self.file("n.md", "builder note\n"), local=True)
        sha = self.code()
        self.ok("record", "#32", "build", "--model", "m", "--effort", "high", local=True)
        r1 = self.file("r1.md", tg.receipt(1, sha))
        self.ok("record", "#32", "check", "--model", "m", "--effort", "high", "--file", r1, local=True)
        self.ok("pr", "#32", "push", local=True)
        self.ok("pr", "#32", "edit", "--body-file", self.file("b.md", "What changed\n\nCloses #32\n"), local=True)
        self.ok("pr", "#32", "ready", local=True)
        self.ok("record", "#32", "done", "--model", "m", "--effort", "high", local=True)
        self.assertEqual(json.loads(self.ok("next", "#32", "--json", local=True))["step"], None)
        self.assertEqual(self.calls(), [])
        self.assertTrue((self.box() / "outbox.jsonl").is_file())
        self.dead(False)
        self.ok("sync", "#32")
        s = self.load()
        self.assertEqual(self.git(self.remote, "rev-parse", "refs/heads/jflow/32"), self.head())
        [pull] = [p for p in s["pulls"] if p["head"] == "jflow/32"]
        self.assertEqual((pull["draft"], pull["body"], pull["pushed"]), (False, "What changed\n\nCloses #32\n", sha))
        self.assertEqual(self.comments(pull["number"]), ["jflow:notes", "jflow:record", "jflow:receipt",
                                                         "jflow:record", "jflow:record"])
        self.assertFalse((self.box() / "snapshot.json").exists())
        self.assertEqual(self.ok("sync", "#32").split()[1], "0")

    # Row 2
    def test_show_spec_and_queued_writes_replay(self):
        self.ok("pr", "#32", "create", "--title", "t")  # live: pushes and opens the PR now
        self.post(7, "notes", "an old builder note")
        self.post(7, "receipt", tg.receipt(1, self.head()), n="1")
        self.post(32, "accepted", "- Row 2 · fine · \"ok\" · 2026-11-29 · abc1234")
        self.stage_and_branch()
        for local in (True, False):
            with self.subTest(local=local):
                self.dead(local)
                out = self.ok("show", "#32", "--spec", local=local)
                self.assertIn("## Proof", out)
                self.assertIn("## Accepted\n- Row 2", out)
                self.assertNotIn("old builder note", out)
                self.assertNotIn("check-1", out)
        self.dead()
        self.ok("note", "#32", "--file", self.file("n.md", "Checks allowed: 4\n"), local=True)
        sha = self.code()
        r2 = self.file("r2.md", tg.receipt(2, sha, v1="BROKEN", defects="- 1. [use] off. Evidence: `x` -> 2"))
        self.ok("validate", "#32", "check", "--file", r2, local=True)
        self.ok("record", "#32", "check", "--model", "m", "--effort", "high", "--file", r2, local=True)
        n = json.loads(self.ok("next", "#32", "--json", local=True))
        self.assertEqual(n["step"], "fix")
        self.assertIn("check-2 receipt comment", n["command"])
        self.assertIn("# check-2", self.ok("show", "#32", local=True))
        self.assertEqual(self.calls(), [])

    # Row 3
    def test_local_without_snapshot_refuses(self):
        self.dead()
        for args in (("next", "#32"), ("show", "#32"), ("stage", "#32"), ("sync", "#32")):
            with self.subTest(args=args):
                self.assertRegex(self.fails(*args, local=True), "stage|live GitHub access")
        self.assertEqual(self.calls(), [])

    # Row 4
    def test_live_next_and_stage_wait_for_sync(self):
        self.ok("pr", "#32", "create", "--title", "t")
        self.stage_and_branch()
        self.ok("note", "#32", "--file", self.file("n.md", "a note\n"), local=True)
        before = (self.box() / "outbox.jsonl").read_text()
        self.dead(False)
        for cmd in ("next", "stage"):
            with self.subTest(cmd=cmd):
                self.assertIn("jflow.py sync", self.fails(cmd, "#32"))
        self.assertEqual((self.box() / "outbox.jsonl").read_text(), before)
        self.ok("sync", "#32")
        self.assertEqual(self.comments(7), ["jflow:notes"])

    # Row 5, and check-1 defect 1: a post GitHub saved but whose reply was lost is not sent again.
    def test_sync_retry_finishes_without_duplicates(self):
        for fault in ("fail_post", "lose_post"):
            with self.subTest(fault=fault):
                fault == "lose_post" and self.setUp()  # a fresh repo and stub
                self.retry_after(fault)

    def retry_after(self, fault):
        self.stage_and_branch()
        self.ok("pr", "#32", "create", "--title", "t", local=True)
        for text in ("first note\n", "second note\n"):
            self.ok("note", "#32", "--file", self.file("n.md", text), local=True)
        self.code()
        self.ok("record", "#32", "build", "--model", "m", "--effort", "high", local=True)
        self.dead(False)
        s = self.load()
        s["posts"], s[fault] = 0, 2
        self.save(s)
        self.fails("sync", "#32")
        self.ok("sync", "#32")
        s = self.load()
        self.assertEqual([p["number"] for p in s["pulls"]], [7])
        self.assertEqual([c["body"].splitlines()[1] for c in s["comments"]["7"][:2]], ["first note", "second note"])
        self.assertEqual(self.comments(7), ["jflow:notes", "jflow:notes", "jflow:record"])

    # check-1 defect 2: from a fork, the pull request's head names the fork's owner.
    def test_pr_create_from_fork_qualifies_head(self):
        self.git(self.repo, "remote", "set-url", "origin", "https://github.com/fork/r.git")
        self.git(self.repo, "remote", "set-url", "--push", "origin", str(self.remote))
        self.ok("pr", "#32", "create", "--title", "t")
        [pull] = self.load()["pulls"]
        self.assertEqual((pull["head"], pull["pushed"]), ("fork:jflow/32", self.head()))

    # Row 6
    def test_sync_scans_with_gitleaks_before_push(self):
        self.stage_and_branch()
        self.ok("pr", "#32", "create", "--title", "t", local=True)
        self.code()
        self.dead(False)
        self.assertIn("gitleaks", self.fails("sync", "#32", env={"GITLEAKS_EXIT": "1"}))
        self.assertEqual(self.git(self.remote, "branch", "--list"), "")
        self.assertEqual(self.load()["pulls"], [])
        self.ok("sync", "#32")
        [pull] = self.load()["pulls"]
        self.assertEqual(pull["pushed"], self.head())
        self.assertEqual((pull["body"], pull["draft"]), ("Closes #32", True))
        self.assertEqual(len(self.leaks.read_text().splitlines()), 2)

    def test_sync_scans_with_gitleaks_even_with_pre_push_hook(self):
        for hooks_path in (None, ".githooks"):
            with self.subTest(hooks_path=hooks_path):
                self.setUp()
                if hooks_path:
                    hook_dir = self.repo / hooks_path
                    hook_dir.mkdir(exist_ok=True)
                    self.git(self.repo, "config", "core.hooksPath", hooks_path)
                    hook = hook_dir / "pre-push"
                else:
                    hook = self.repo / ".git/hooks/pre-push"
                hook.write_text("#!/bin/sh\nexit 0\n")
                hook.chmod(0o755)
                self.stage_and_branch()
                self.ok("pr", "#32", "create", "--title", "t", local=True)
                self.code()
                self.dead(False)
                self.assertIn("gitleaks", self.fails("sync", "#32", env={"GITLEAKS_EXIT": "1"}))
                self.assertEqual(self.git(self.remote, "branch", "--list"), "")
                self.ok("sync", "#32")
                self.assertEqual(len(self.leaks.read_text().splitlines()), 2)

    def test_staged_completion_resume_and_z_summary(self):
        # Proof rows 1 and 3: staged GitHub resume at pr ready + record done, and replay summary with Z comments.
        self.git(self.repo, "checkout", "-qb", "jflow/32")
        self.ok("pr", "#32", "create", "--title", "jflow #32")
        sha = self.code()
        self.ok("record", "#32", "build", "--model", "m", "--effort", "high")
        self.ok("record", "#32", "check", "--model", "m", "--effort", "high",
                "--file", self.file("r1.md", tg.receipt(1, sha)))
        self.ok("pr", "#32", "push")
        self.ok("pr", "#32", "edit", "--body-file", self.file("b.md", "What changed\n\nCloses #32\n"))
        self.ok("stage", "#32")
        self.dead()
        self.ok("pr", "#32", "ready", local=True)
        done_line = self.ok("record", "#32", "done", "--model", "m", "--effort", "high", local=True)
        self.assertTrue(done_line.startswith("jflow:"), done_line)
        queued = [json.loads(l) for l in (self.box() / "outbox.jsonl").read_text().splitlines() if l.strip()]
        self.assertEqual([it["op"] for it in queued], ["pr", "api"])
        self.assertEqual(queued[0]["do"], "ready")
        done_rec = json.loads(queued[1]["body"]["body"].split("```json\n", 1)[1].split("\n```", 1)[0])
        self.assertEqual(done_rec["step"], "done")
        self.assertIsInstance(done_rec["summary"]["hours_spec_to_end"], float)
        self.assertEqual(json.loads(self.ok("next", "#32", "--json", local=True))["step"], None)
        self.assertEqual(self.calls(), [])
        self.dead(False)
        self.ok("sync", "#32")
        s = self.load()
        [pull] = [p for p in s["pulls"] if p["head"] == "jflow/32"]
        self.assertIs(pull["draft"], False)
        pr_recs = [json.loads(c["body"].split("```json\n", 1)[1].split("\n```", 1)[0])
                   for c in s["comments"][str(pull["number"])] if c["body"].startswith("<!-- jflow:record ")]
        self.assertEqual([r["step"] for r in pr_recs].count("done"), 1)
        self.assertEqual(self.ok("sync", "#32").split()[1], "0")
        # Completed staged replay with Z spec (00:01:00Z) and done (02:31:00Z) comments matches file-mode 2.5h.
        s["comments"][str(pull["number"])][-1]["created_at"] = "2026-01-01T02:31:00Z"
        self.save(s)
        self.ok("stage", "#32")
        self.dead()
        self.assertEqual(json.loads(self.ok("summary", "#32", "--json", local=True))["hours_spec_to_end"], 2.5)
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
