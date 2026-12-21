import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from env_helper import clean_env

SKILL = Path(__file__).resolve().parents[2]


class Seats(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True, env=clean_env())
        (self.repo / ".jflow").mkdir()
        self.env = clean_env()

    def run_cli(self, *args, ok=True):
        out = subprocess.run([sys.executable, str(SKILL / "scripts/jflow.py"), *args,
                              "--repo", str(self.repo)], env=self.env, capture_output=True, text=True)
        self.assertEqual(out.returncode == 0, ok, out.stderr)
        if not ok:
            self.assertEqual(out.stdout, "")
            self.assertEqual(len(out.stderr.splitlines()), 1)
        return out

    def config(self, name, **data):
        path = self.repo / name
        path.write_text(json.dumps(dict(schema_version=1, **data)))
        return str(path)

    def test_defaults_and_flow(self):
        flow = json.loads((SKILL / "flow.json").read_text())["steps"]
        for step, meta in flow.items():
            with self.subTest(step=step):
                seat = json.loads(self.run_cli("seat", step).stdout)
                expected = ("gpt-6.1-sol", "high") if step == "check" else ("claude-opus-5-5", "medium")
                self.assertEqual((seat["model"], seat["effort"]), expected)
                self.assertEqual(seat["fallback"]["model"] if seat["fallback"] else None,
                                 "gpt-6-astra" if step == "check" else None)
                self.assertEqual({k: seat[k] for k in meta}, meta)
        self.run_cli("seat", "bogus", ok=False)

    def test_layers_and_vendor_rule(self):
        defaults = json.loads((SKILL / "config.json").read_text())
        sol = defaults["seats"]["check"]
        self.config(".jflow/config.json", seats={"build": sol})
        self.assertEqual(json.loads(self.run_cli("seat", "check").stdout)["model"], "claude-opus-5-5")
        self.config(".jflow/config.json", seats={"build": sol}, different_vendors=False)
        self.assertEqual(json.loads(self.run_cli("seat", "check").stdout)["model"], sol["model"])
        self.assertEqual(json.loads(self.run_cli("seat", "build").stdout)["model"], sol["model"])
        astra = sol["fallback"]
        self.env["JFLOW_CONFIG"] = self.config("env.json", seats={"check": astra})
        self.assertEqual(json.loads(self.run_cli("seat", "check").stdout)["model"], astra["model"])
        flag = self.config("flag.json", seats={"check": sol})
        self.assertEqual(json.loads(self.run_cli("seat", "check", "--config", flag).stdout)["model"], sol["model"])
        self.assertEqual(json.loads(self.run_cli("seat", "spec").stdout)["model"], "claude-opus-5-5")

    def test_bad_config_and_locked_rules(self):
        path = self.repo / ".jflow/config.json"
        for value in ("{", '{"schema_version":1,"seats":{"build":{"model":"m","vendor":"v","effort":5,"fallback":null}}}'):
            path.write_text(value)
            self.assertIn(str(path), self.run_cli("seat", "build", ok=False).stderr)
        path.unlink()
        rules = json.loads(self.run_cli("seat", "build").stdout)["rules"]
        self.assertEqual(set(rules), {"public_paid_needs_human", "checker_read_only", "no_secrets"})
        for rule in rules:
            self.config(".jflow/config.json", rules={rule: False})
            self.assertIn(rule, self.run_cli("seat", "build", ok=False).stderr)

    def test_secret_values_never_reach_output_or_record(self):
        run = self.repo / ".jflow/demo"
        run.mkdir()
        (run / "spec.md").write_text("Status: ready\n")
        log = run / "run.jsonl"
        log.write_text("unchanged\n")
        for value in ("sk-ant-" + "a" * 20, "sk-" + "a" * 20, "sk-" + "a" * 10 + "-" + "1" * 10,
                      "ghp_" + "b" * 20, "AKIA" + "C" * 16,
                      "aB3dE6gH9jK2mN5pQ8sT1vW4yZ7cF0iL3oR6uX9z"):
            self.config(".jflow/config.json", seats={"build": dict(model=value, vendor="v", effort="high", fallback=None)})
            for args in (("seat", "build"), ("record", "demo", "spec", "--model", value, "--effort", "high"),
                         ("record", "demo", "spec", "--model", "m", "--effort", value)):
                self.assertNotIn(value, self.run_cli(*args, ok=False).stderr)
            self.assertEqual(log.read_text(), "unchanged\n")

    def test_confirm_public_writes_config_field(self):
        for flag in (True, False):
            with self.subTest(confirm_public_writes=flag):
                self.config(".jflow/config.json", confirm_public_writes=flag)
                self.assertEqual(json.loads(self.run_cli("seat", "build").stdout)["step"], "build")
        ext = self.config("ext.json", confirm_public_writes=True)
        self.assertEqual(json.loads(self.run_cli("seat", "build", "--config", ext).stdout)["step"], "build")
        for bad in ("true", 1, None):
            with self.subTest(bad=bad):
                self.config(".jflow/config.json", confirm_public_writes=bad)
                self.assertIn("confirm_public_writes must be boolean", self.run_cli("seat", "build", ok=False).stderr)

    def test_other_vendor_collision_rejected_early(self):
        defaults = json.loads((SKILL / "config.json").read_text())
        sol = defaults["seats"]["check"]
        claude = defaults["seats"]["build"]
        # other_vendor on check's vendor fails at config load, even when querying build.
        self.config(".jflow/config.json", other_vendor=sol)
        self.assertIn("other_vendor", self.run_cli("seat", "build", ok=False).stderr)
        # Overriding check to default other_vendor's vendor without changing other_vendor also fails early.
        self.config(".jflow/config.json", seats={"check": claude})
        self.assertIn("other_vendor", self.run_cli("seat", "build", ok=False).stderr)
        # An external config fixing other_vendor to a different vendor (or disabling different_vendors) succeeds.
        fix = self.config("fix.json", other_vendor=sol)
        self.assertEqual(json.loads(self.run_cli("seat", "check", "--config", fix).stdout)["vendor"], "openai")
        self.assertEqual(json.loads(self.run_cli("seat", "check", "--config", fix,
                                                 "--builder-vendor", "google").stdout)["vendor"], "anthropic")
        self.config(".jflow/config.json", seats={"check": claude}, different_vendors=False)
        self.assertEqual(json.loads(self.run_cli("seat", "check").stdout)["vendor"], "anthropic")

    def test_done_policy_layer_merge_exact_head_and_required_suites(self):
        sys.path.insert(0, str(SKILL / "scripts"))
        import jflow_seats

        # Layer merge: repo sets protected_paths and required_suites; external sets exact_head: true.
        self.config(".jflow/config.json", done_policy={
            "protected_paths": ["DESIGN.md"],
            "required_suites": [
                {"name": "unit", "command": [sys.executable, "-c", "print('ok')"]},
                {"name": "lint", "command": f"{sys.executable} -c 'print(1)'"},
            ],
        })
        ext = self.config("ext.json", done_policy={"exact_head": True})
        merged = jflow_seats.done_policy(self.repo, ext)
        self.assertTrue(merged["exact_head"])
        self.assertEqual(merged["bookkeeping_paths"], [])
        self.assertEqual(merged["protected_paths"], ["DESIGN.md"])
        self.assertEqual([s["name"] for s in merged["required_suites"]], ["unit", "lint"])

        # exact_head: true with empty bookkeeping_paths is allowed.
        ok_cfg = self.config("ok.json", done_policy={"exact_head": True, "bookkeeping_paths": []})
        self.assertEqual(json.loads(self.run_cli("seat", "build", "--config", ok_cfg).stdout)["step"], "build")

        # Single config object with both exact_head: true and non-empty bookkeeping_paths is rejected.
        bad_cases = [
            ({"exact_head": True, "bookkeeping_paths": ["WORKLOG.md"]}, "exact_head"),
            ({"exact_head": "true"}, "exact_head must be boolean"),
            ({"required_suites": "unittest"}, "required_suites must be a list"),
            ({"required_suites": [{"name": "a"}]}, "name and command"),
            ({"required_suites": [{"name": "a", "command": "ok"}, {"name": "a", "command": "ok2"}]}, "duplicate"),
            ({"required_suites": [{"name": "a", "command": []}]}, "command"),
        ]
        for dp, msg in bad_cases:
            with self.subTest(done_policy=dp):
                bad_cfg = self.config("bad.json", done_policy=dp)
                self.assertIn(msg, self.run_cli("seat", "build", "--config", bad_cfg, ok=False).stderr)
