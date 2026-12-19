"""Usage and routing fields on record, and jflow.py usage: Proof rows 1 to 4 of #45."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from env_helper import clean_env
import test_github as tg
import test_local as tl
from test_jflow import RECEIPT, SPEC

SCRIPT = Path(__file__).resolve().parents[1] / "jflow.py"
SECRET = "sk-ant-" + "1234567890" * 3
FULL = ("--input-tokens", "1200", "--cached-input-tokens", "300", "--cache-write-input-tokens", "150",
        "--output-tokens", "400", "--active-seconds", "42.5", "--lane", "jflow", "--harness", "claude-code",
        "--selection-policy", "incumbent")


class FileMode(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        for args in (("init", "-q"), ("config", "user.email", "t@example.com"), ("config", "user.name", "t"),
                     ("commit", "-q", "--allow-empty", "-m", "base")):
            self.git(*args)
        self.run_dir = self.repo / ".jflow" / "demo"
        (self.run_dir / "receipts").mkdir(parents=True)
        (self.run_dir / "spec.md").write_text(SPEC.format(base=self.git("rev-parse", "HEAD")))
        self.git("add", "-A")
        self.git("commit", "-qm", "spec")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True,
                              text=True, env=clean_env()).stdout.strip()

    def run_jflow(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args, "--repo", str(self.repo)],
                              capture_output=True, text=True, env=clean_env())

    def ok(self, *args):
        out = self.run_jflow(*args)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out

    def records(self):
        return [json.loads(l) for l in (self.run_dir / "run.jsonl").read_text().splitlines()]

    def file(self, text):
        path = self.repo / "u.json"
        path.write_text(text)
        return str(path)

    # Row 1
    def test_record_writes_usage_only_when_given(self):
        self.ok("record", "demo", "spec", "--model", "m", "--effort", "high")
        (self.repo / "app.py").write_text("a = 1\n")
        self.git("add", "app.py")
        self.git("commit", "-qm", "build")
        self.ok("record", "demo", "build", "--model", "m", "--effort", "medium", *FULL)
        spec, build = self.records()
        self.assertFalse({"tokens", "active_seconds", "lane", "harness", "selection_policy"} & set(spec))
        self.assertEqual({k: build[k] for k in ("tokens", "active_seconds", "lane", "harness", "selection_policy")},
                         {"tokens": {"input": 1200, "cached_input": 300, "cache_write_input": 150, "output": 400},
                          "active_seconds": 42.5, "lane": "jflow", "harness": "claude-code",
                          "selection_policy": "incumbent"})
        self.assertEqual(json.loads(self.ok("summary", "demo", "--json").stdout)["sessions"], 2)
        self.ok("record", "demo", "fix", "--model", "m", "--effort", "m", "--output-tokens", "0")
        self.assertEqual(self.records()[-1]["tokens"], {"output": 0})

    # Row 2
    def test_usage_json_merges_and_bad_input_writes_nothing(self):
        merged = self.file('{"tokens": {"input": 10, "cached_input": null, "output": 99}, "active_seconds": 1.5,'
                           ' "lane": " jflow ", "harness": null}')
        self.ok("record", "demo", "build", "--model", "m", "--effort", "medium", "--usage-json", merged,
                "--output-tokens", "50")
        [r] = self.records()
        self.assertEqual((r["tokens"], r["active_seconds"], r["lane"], "harness" in r),
                         ({"input": 10, "output": 50}, 1.5, "jflow", False))
        before = (self.run_dir / "run.jsonl").read_text()
        bad = [("--input-tokens", "-1"), ("--input-tokens", "1.5"), ("--output-tokens", "x"),
               ("--active-seconds", "nan"), ("--active-seconds", "inf"), ("--active-seconds", "-2"),
               ("--selection-policy", "bogus"), ("--lane", SECRET), ("--harness", " "), ("--lane", "a\nb")]
        files = ['{"cost": 1}', '{"tokens": {"input": true}}', '{"tokens": {"input": 1.0}}', '{"tokens": 5}', '{"tokens": 0}',
                 '{"tokens": {"total": 5}}', '{"active_seconds": NaN}', '{"active_seconds": false}', "[1]", "{",
                 '{"lane": 3}', f'{{"harness": "{SECRET}"}}', '{"selection_policy": "bogus"}']
        cases = bad + [("--usage-json", self.file(t)) for t in files] + [("--usage-json", "/no/such/file")]
        for flag, value in cases:
            with self.subTest(flag=flag, value=value):
                out = self.run_jflow("record", "demo", "build", "--model", "m", "--effort", "m", flag, value)
                self.assertNotEqual(out.returncode, 0)
                self.assertNotIn(SECRET, out.stderr + out.stdout)
                self.assertEqual((self.run_dir / "run.jsonl").read_text(), before)

    # Row 3
    def test_usage_command_leaves_flow_state_alone(self):
        self.ok("record", "demo", "build", "--model", "m", "--effort", "medium")
        (self.run_dir / "receipts" / "check-1.md").write_text(RECEIPT.format(
            n=1, sha=self.git("rev-parse", "HEAD"), v1="BROKEN", defects="- 1. a: b -> c -> d. Evidence: e"))
        self.ok("record", "demo", "check", "--model", "s", "--effort", "high")
        self.git("add", "-A")
        self.git("commit", "-qm", "check-1")
        flow = (json.loads(self.ok("summary", "demo", "--json").stdout), json.loads(self.ok("next", "demo", "--json").stdout))
        (self.run_dir / "run.jsonl").write_bytes((self.run_dir / "run.jsonl").read_bytes().rstrip(b"\n"))
        out = json.loads(self.ok("usage", "demo", "--step", "build", "--model", "m", "--effort", "medium",
                                 "--input-tokens", "500", "--output-tokens", "100", "--active-seconds", "12",
                                 "--harness", "codex", "--selection-policy", "challenger").stdout)
        self.assertEqual(out, self.records()[-1])
        self.assertEqual({k: v for k, v in out.items() if k not in ("at", "sha")},
                         {"v": 1, "step": "usage", "for_step": "build", "model": "m", "effort": "medium",
                          "tokens": {"input": 500, "output": 100}, "active_seconds": 12, "harness": "codex",
                          "selection_policy": "challenger"})
        before = (self.run_dir / "run.jsonl").read_text()
        for args in ((), ("--n", "0"), ("--step", "usage"), ("--model", "m")):
            with self.subTest(args=args):
                out = self.run_jflow("usage", "demo", *(args if "--step" in args else ("--step", "build", *args)))
                self.assertNotEqual(out.returncode, 0)
                self.assertEqual((self.run_dir / "run.jsonl").read_text(), before)
        self.assertEqual((json.loads(self.ok("summary", "demo", "--json").stdout),
                          json.loads(self.ok("next", "demo", "--json").stdout)), flow)
        self.assertIn("no learning recorded", self.ok("record", "demo", "fix", "--model", "m", "--effort", "m").stderr)
        self.assertEqual(self.records()[-1]["n"], 1)
        self.assertEqual(self.run_jflow("usage", "nope", "--step", "build", "--lane", "x").returncode, 1)


class GitHubMode(unittest.TestCase):
    for name in ("setUp", "make_repo", "git", "head", "code", "load", "save", "ok", "file", "post", "spec", "run_jflow",
                 "fails", "dead", "calls", "box", "comments", "stage_and_branch"):
        locals()[name] = getattr(tl.LocalMode, name)

    def json_of(self, number, i=-1):
        return json.loads(self.load()["comments"][str(number)][i]["body"].split("```json\n")[1].split("\n```")[0])

    # Row 4
    def test_record_and_usage_live_local_show_and_confirm(self):
        out = json.loads(self.ok("usage", "#32", "--step", "spec", "--active-seconds", "8", "--lane", "jflow"))
        self.assertEqual(self.comments(32)[-1], "jflow:record")
        self.assertEqual(self.json_of(32), out)
        self.stage_and_branch()
        self.ok("pr", "#32", "create", "--title", "jflow #32", local=True)
        self.code()
        self.ok("record", "#32", "build", "--model", "m", "--effort", "medium", "--input-tokens", "100",
                "--output-tokens", "20", local=True)
        self.ok("usage", "#32", "--step", "check", "--n", "1", "--output-tokens", "30", local=True)
        self.assertEqual(self.calls(), [])
        self.dead(False)
        self.ok("sync", "#32")
        [pull] = self.load()["pulls"]
        self.assertEqual(self.comments(pull["number"]), ["jflow:record", "jflow:record"])
        self.assertEqual((self.json_of(pull["number"], 0)["tokens"], self.json_of(pull["number"])),
                         ({"input": 100, "output": 20}, {**self.json_of(pull["number"]), "step": "usage",
                                                         "for_step": "check", "n": 1, "tokens": {"output": 30}}))
        shown = self.ok("show", "#32")
        self.assertIn('"step": "usage", "at"', shown.split("==> run.jsonl <==")[1])
        self.assertIn('"lane": "jflow"', shown)
        self.assertNotIn("usage", self.ok("show", "#32", "--spec"))
        s = self.load()
        s["private"] = False
        self.save(s)
        self.git(self.repo, "config", "jflow.confirmPublicWrites", "true")
        before = self.load()["comments"]
        self.assertIn("--confirmed", self.fails("usage", "#32", "--step", "build", "--active-seconds", "1"))
        self.assertEqual(self.load()["comments"], before)


if __name__ == "__main__":
    unittest.main()
