"""Offline behaviour tests for pick.py, on synthetic issues and vendors only."""
import copy
import json
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "pick.py")
sys.path.insert(0, os.path.join(HERE, ".."))
import pick  # noqa: E402


def item(n, writes, repo="acme/app", **kw):
    base = {"id": f"{repo}#{n}", "approval": "granted", "builder": "vendor-a",
            "checker": "vendor-b", "after": [], "writes": writes, "resources": []}
    if kw.get("resume"):
        base["review"] = {"lane": "jflow", "specialist": None, "used": 1, "bound": 2}
    base.update(kw)
    return base


def run(id_, writes, resources=()):
    return {"id": id_, "writes": writes, "resources": list(resources) if resources is not None else None}


def plan_of(queue, caps=None, running=(), unmerged=(), merged=()):
    return {"caps": caps or {}, "merged": list(merged),
            "running": list(running), "unmerged": list(unmerged), "queue": queue}


def states(out):
    return {e["id"]: e["state"] for e in out["items"]}


def reason(out, id_):
    return next(e["reason"] for e in out["items"] if e["id"] == id_)


def run_cli(data, *args):
    return subprocess.run([sys.executable, "-I", "-B", SCRIPT, *args], input=data,
                          capture_output=True, timeout=30)


class Slots(unittest.TestCase):
    def test_serial_starts_one(self):
        out = pick.plan(plan_of([item(1, ["a"]), item(2, ["b"])], caps={"policy": 1}))
        self.assertEqual((out["launch"], states(out)["acme/app#2"]), (["acme/app#1"], "slot"))

    def test_tighter_cap_wins_and_running_work_counts(self):
        busy = run("acme/other#40", ["x"])
        out = pick.plan(plan_of([item(1, ["a"]), item(2, ["b"])],
                                caps={"host": 3, "seat": 2}, running=[busy]))
        self.assertEqual((out["slots"], out["free"], out["launch"]), (2, 1, ["acme/app#1"]))
        self.assertEqual(out["next"], "launch")


class Paths(unittest.TestCase):
    def test_aliases_of_one_path_conflict(self):
        for alias in ("lib/./x", "lib//x", "./lib/x/", "LIB/X", ".", "./", "lib"):
            with self.subTest(alias=alias):
                out = pick.plan(plan_of([item(1, ["lib/x"]), item(2, [alias])]))
                self.assertEqual(out["launch"], ["acme/app#1"])
                self.assertEqual(states(out)["acme/app#2"], "conflict")

    def test_ambiguous_or_unsafe_paths_fail_closed(self):
        for bad in ("lib/*", "lib/x?", "lib/[ab]", "lib\\x", "C:/x", "c:x", "/etc", "~/x",
                    "../x", "lib/../x", " lib", "lib\x00x", "lib\nx"):
            with self.subTest(bad=bad), self.assertRaises(pick.PlanError):
                pick.plan(plan_of([item(1, [bad])]))

    def test_unknown_writes_claim_the_repo(self):
        out = pick.plan(plan_of([item(1, None), item(2, ["docs"]), item(3, ["docs"], repo="acme/web")],
                                caps={"policy": 3}))
        self.assertEqual(out["launch"], ["acme/app#1", "acme/web#3"])
        self.assertIn("unknown", reason(out, "acme/app#2"))

    def test_same_path_in_another_repo_is_free(self):
        out = pick.plan(plan_of([item(1, ["src"]), item(1, ["src"], repo="acme/web")]))
        self.assertEqual(len(out["launch"]), 2)


class Resources(unittest.TestCase):
    def test_case_and_spacing_variants_clash_across_repos(self):
        q = [item(1, ["a"], resources=["Port:8080"]),
             item(2, ["a"], repo="acme/web", resources=["port: 8080"])]
        out = pick.plan(plan_of(q))
        self.assertEqual(out["launch"], ["acme/app#1"])
        self.assertIn("port:8080", reason(out, "acme/web#2"))

    def test_unknown_live_resources_clash_with_any_start(self):
        out = pick.plan(plan_of([item(1, ["a"], repo="acme/web")], running=[run("acme/app#7", ["x"], None)]))
        self.assertEqual(states(out)["acme/web#1"], "conflict")
        self.assertEqual(out["next"], "wait")

    def test_parked_or_review_work_holds_writes_but_no_slot_or_resource(self):
        parked = {"id": "acme/app#5", "writes": ["src"]}
        q = [item(1, ["src/a"]), item(2, ["docs"], resources=["db"])]
        out = pick.plan(plan_of(q, caps={"policy": 1}, unmerged=[parked]))
        self.assertEqual(out["launch"], ["acme/app#2"])
        self.assertIn("parked or in review", reason(out, "acme/app#1"))


class Order(unittest.TestCase):
    def test_conflict_skipped_and_later_disjoint_item_fills_the_slot(self):
        out = pick.plan(plan_of([item(1, ["src/"]), item(2, ["src/api/x.py"]), item(3, ["docs"])],
                                caps={"policy": 3}))
        self.assertEqual(out["launch"], ["acme/app#1", "acme/app#3"])
        self.assertIn("acme/app#1, starting now", reason(out, "acme/app#2"))

    def test_a_granted_waiting_item_keeps_its_place(self):
        q = [item(1, ["lib/x", "app/"]), item(2, ["app/y"]), item(3, ["docs"])]
        out = pick.plan(plan_of(q, caps={"policy": 3}, running=[run("acme/app#7", ["lib"])]))
        self.assertEqual(out["launch"], ["acme/app#3"])
        self.assertIn("acme/app#1", reason(out, "acme/app#2"))

    def test_pending_withheld_and_blocked_items_hold_nothing(self):
        q = [item(1, ["src"], approval="pending"), item(2, ["src"], approval="withheld"),
             item(3, ["src"], checker=None), item(4, ["src/a"])]
        out = pick.plan(plan_of(q, caps={"policy": 1}))
        self.assertEqual(out["launch"], ["acme/app#4"])
        self.assertEqual(states(out), {"acme/app#1": "approval", "acme/app#2": "withheld",
                                       "acme/app#3": "blocked", "acme/app#4": "launch"})


class Gates(unittest.TestCase):
    def test_no_approval_starts_nothing_but_shows_tentative_waves(self):
        q = [item(1, None, approval="pending"), item(2, None, approval="pending"),
             item(3, None, repo="acme/web", resources=None, approval="pending")]
        out = pick.plan(plan_of(q))
        self.assertEqual((out["launch"], out["next"]), ([], "stop"))
        self.assertEqual(out["waves"], [["acme/app#1"], ["acme/app#2"], ["acme/web#3"]])

    def test_placeholder_and_matching_vendors_block(self):
        q = [item(1, ["a"], builder="unknown"), item(2, ["b"], checker="<check vendor>"),
             item(3, ["c"], builder="Vendor-A", checker=" vendor-a")]
        out = pick.plan(plan_of(q, caps={"policy": 3}))
        self.assertEqual(out["launch"], [])
        self.assertIn("placeholder", reason(out, "acme/app#1"))
        self.assertIn("placeholder", reason(out, "acme/app#2"))
        self.assertEqual(reason(out, "acme/app#3"), "checker vendor matches builder vendor")

    def test_dependencies(self):
        q = [item(2, ["b"], after=["acme/app#1"])]
        self.assertEqual(states(pick.plan(plan_of(q, running=[run("acme/app#1", ["a"])]))),
                         {"acme/app#2": "dependency"})
        self.assertEqual(pick.plan(plan_of(q, merged=["Acme/App#1"]))["launch"], ["acme/app#2"])
        self.assertIn("not merged", reason(pick.plan(plan_of(q)), "acme/app#2"))
        q = [item(1, ["a"], approval="withheld"), item(2, ["b"], after=["acme/app#1"])]
        self.assertIn("withheld", reason(pick.plan(plan_of(q)), "acme/app#2"))

    def test_cycle_is_blocked_with_a_finite_explanation(self):
        q = [item(1, ["a"], after=["acme/app#2"]), item(2, ["b"], after=["acme/app#1"]),
             item(3, ["c"])]
        out = pick.plan(plan_of(q))
        self.assertEqual(out["launch"], ["acme/app#3"])
        self.assertIn("cycle acme/app#1 -> acme/app#2 -> acme/app#1", reason(out, "acme/app#1"))

    def test_only_owner_or_merge_left_means_stop(self):
        q = [item(2, ["b"], after=["acme/app#1"])]
        out = pick.plan(plan_of(q, unmerged=[{"id": "acme/app#1", "writes": ["a"]}]))
        self.assertEqual(out["next"], "stop")
        self.assertEqual(out["waves"], [[], ["acme/app#2"]])

    def test_input_is_not_changed(self):
        data = plan_of([item(1, ["./src/"])])
        before = copy.deepcopy(data)
        pick.plan(data)
        self.assertEqual(data, before)


class Lifecycle(unittest.TestCase):
    """Forecast before approval, one bucket per id, and resuming a parked or dead run."""

    def test_forecast_uses_the_proposed_ceiling_and_never_launches(self):
        q = [item(1, ["src"], approval="pending"), item(2, ["docs"], approval="pending"),
             item(3, ["src/a"], approval="pending")]
        out = pick.plan(plan_of(q, caps={"host": 4}))
        self.assertEqual((out["launch"], out["next"]), ([], "stop"))
        self.assertEqual(out["waves"], [["acme/app#1", "acme/app#2"], ["acme/app#3"]])

    def test_an_id_lives_in_one_bucket(self):
        live = run("acme/app#5", ["src"])
        self.rejects_plan(plan_of([], running=[live], unmerged=[{"id": "acme/app#5", "writes": ["src"]}]),
                          "also in running")
        self.rejects_plan(plan_of([item(5, ["src"])], running=[live]), "also in running")

    def test_parked_run_moved_to_queue_resumes_in_its_place(self):
        # #5 was parked; the owner answered, so one snapshot moves it from unmerged to queue first.
        q = [item(5, ["src"]), item(6, ["src/a"]), item(7, ["docs"])]
        out = pick.plan(plan_of(q))
        self.assertEqual(out["launch"], ["acme/app#5", "acme/app#7"])
        self.assertIn("acme/app#5", reason(out, "acme/app#6"))

    def test_resume_waits_for_a_slot_and_keeps_its_claim(self):
        busy = run("acme/web#1", ["x"])
        q = [item(5, ["src"]), item(6, ["src/a"], repo="acme/app")]
        out = pick.plan(plan_of(q, caps={"policy": 1}, running=[busy]))
        self.assertEqual(states(out), {"acme/app#5": "slot", "acme/app#6": "conflict"})
        self.assertEqual(out["next"], "wait")

    def test_later_waiting_dependents_never_block_an_earlier_resume(self):
        q = [item(5, ["src"]), item(8, ["src"], after=["acme/app#9"])]
        out = pick.plan(plan_of(q, running=[run("acme/app#9", ["lib"])]))
        self.assertEqual(out["launch"], ["acme/app#5"])

    def test_blocked_prerequisites_propagate_without_holding_claims(self):
        for first in ({"approval": "withheld"}, {"checker": None}, {"after": ["acme/app#3"]}):
            with self.subTest(first=first):
                q = [item(1, ["a"], **first), item(2, ["b"], after=["acme/app#1"]),
                     item(3, ["src"], after=["acme/app#2"]), item(4, ["src/x"])]
                out = pick.plan(plan_of(q))
                self.assertEqual(out["launch"], ["acme/app#4"])
                self.assertEqual(states(out)["acme/app#3"], "blocked")

    def test_dependency_on_a_pending_item_holds_nothing(self):
        q = [item(1, ["a"], approval="pending"), item(2, ["src"], after=["acme/app#1"]),
             item(3, ["src/x"])]
        out = pick.plan(plan_of(q))
        self.assertEqual(out["launch"], ["acme/app#3"])
        self.assertIn("not approved yet", reason(out, "acme/app#2"))

    def test_waiting_grant_with_unknown_resources_spares_other_repos(self):
        q = [item(2, ["b"], resources=None, after=["acme/app#1"]), item(1, ["x"], repo="acme/web")]
        out = pick.plan(plan_of(q, running=[run("acme/app#1", ["a"])]))
        self.assertEqual(out["launch"], ["acme/web#1"])

    def rejects_plan(self, data, fragment):
        with self.assertRaises(pick.PlanError) as ctx:
            pick.plan(data)
        self.assertIn(fragment, str(ctx.exception))


class Resume(unittest.TestCase):
    """#1 was pending when #2 started; both write src. #2 parked; now #1 is granted and #2 answered."""

    def batch(self, **two):
        return [item(1, ["src"]), item(2, ["src", "src/dirty.txt"], resume=True, **two)]

    def test_amendment_never_replenishes_the_budget_or_releases_parked_writes(self):
        for used, bound, extra, allowed in (
                (2, 1, {}, True), (2, 3, {}, False), (3, 1, {}, False), (3, 0, {}, True),
                (3, 1, {"extra": 4}, True), (4, 1, {"extra": 4}, False), (3, 2, {"extra": 4}, False),
                (None, 1, {}, False), (False, 1, {}, False), (1, None, {}, False), (1, -1, {}, False)):
            with self.subTest(used=used, bound=bound, extra=extra):
                q = self.batch(review=dict(lane="jflow", used=used, bound=bound, **extra))
                out = pick.plan(plan_of(q + [item(3, ["docs"])]))
                self.assertEqual(out["launch"], (["acme/app#2"] if allowed else []) + ["acme/app#3"])
                self.assertEqual(states(out)["acme/app#1"], "conflict")
        q = self.batch()
        del q[1]["review"]
        self.assertEqual(states(pick.plan(plan_of(q)))["acme/app#2"], "blocked")
        for used, bound in ((0, 0), (1, 2)):
            fresh = item(1, ["src"], review=dict(lane="jflow", used=used, bound=bound))
            self.assertEqual(states(pick.plan(plan_of([fresh])))["acme/app#1"], "blocked")

    def test_specialist_is_one_distinct_vendor_only_when_required(self):
        for lane, vendor, allowed in (("jflow", None, True), ("jflow", "vendor-c", False),
                                      ("jflow-plus-review", "vendor-c", True), ("jflow-plus-review", None, False),
                                      ("jflow-plus-review", "VENDOR-A", False), ("jflow-plus-review", "unknown", False),
                                      ("jflow-plus-review", ["vendor-c", "vendor-d"], False)):
            with self.subTest(lane=lane, vendor=vendor):
                q = item(1, ["src"], review=dict(lane=lane, specialist=vendor, used=0, bound=3))
                self.assertEqual(bool(pick.plan(plan_of([q]))["launch"]), allowed)

    def test_existing_work_outranks_a_newly_granted_earlier_item(self):
        out = pick.plan(plan_of(self.batch()))
        self.assertEqual(out["launch"], ["acme/app#2"])
        self.assertEqual(states(out)["acme/app#1"], "conflict")
        self.assertIn("acme/app#2", reason(out, "acme/app#1"))

    def test_reservation_holds_with_no_spare_slot(self):
        out = pick.plan(plan_of(self.batch(), caps={"policy": 1}, running=[run("acme/web#9", ["x"])]))
        self.assertEqual(states(out), {"acme/app#1": "conflict", "acme/app#2": "slot"})
        self.assertIn("acme/app#2, existing work to resume", reason(out, "acme/app#1"))

    def test_reservation_holds_when_the_resume_is_not_startable(self):
        for two in ({"checker": None}, {"approval": "pending"}, {"approval": "withheld"},
                    {"resources": ["db"]}):
            with self.subTest(two=two):
                busy = [run("acme/web#9", ["x"], ["db"])]
                out = pick.plan(plan_of(self.batch(**two), caps={"policy": 3}, running=busy))
                self.assertEqual(out["launch"], [])
                self.assertEqual(states(out)["acme/app#1"], "conflict")

    def test_earlier_resume_wins_a_tie_without_deadlock(self):
        q = [item(1, ["docs"]), item(2, ["src"], resume=True), item(3, ["src/a"], resume=True)]
        out = pick.plan(plan_of(q, caps={"policy": 3}))
        self.assertEqual(out["launch"], ["acme/app#1", "acme/app#2"])
        self.assertEqual(states(out)["acme/app#3"], "conflict")

    def test_a_resume_is_not_a_merge(self):
        q = [item(2, ["src"], resume=True), item(3, ["docs"], after=["acme/app#2"])]
        self.assertEqual(states(pick.plan(plan_of(q))), {"acme/app#2": "launch", "acme/app#3": "dependency"})

    def test_resume_must_be_a_strict_boolean(self):
        with self.assertRaises(pick.PlanError):
            pick.plan(plan_of([item(2, ["src"], resume="true")]))
        self.assertEqual(pick.plan(plan_of([item(2, ["src"], resume=False)]))["launch"], ["acme/app#2"])


class Forecast(unittest.TestCase):
    def test_forecast_shows_holds_as_if_granted_and_launches_nothing(self):
        q = [item(1, ["src"], approval="pending"), item(2, ["src/a"], approval="pending"),
             item(3, ["docs"], approval="pending"), item(4, ["x"], approval="withheld")]
        out = pick.plan(plan_of(q))
        self.assertEqual(out["launch"], [])
        self.assertEqual({e["state"] for e in out["items"][:3]}, {"approval"})
        self.assertEqual([e["state"] for e in out["forecast"]], ["launch", "conflict", "launch", "withheld"])

    def test_earlier_item_waiting_on_later_overlapping_work_is_kept_out(self):
        q = [item(1, ["src"], after=["acme/app#2"]), item(2, ["src/a"])]
        out = pick.plan(plan_of(q))
        self.assertEqual(out["launch"], ["acme/app#2"])
        self.assertIn("reorder the batch", reason(out, "acme/app#1"))


class Ceiling(unittest.TestCase):
    """Slots come from verified limits alone: the tightest wins, none means 2, unknown means 0."""

    def three(self, **kw):
        return [item(1, ["a"], **kw), item(2, ["b"], **kw), item(3, ["c"], **kw)]

    def test_no_limits_means_two_at_once_without_any_argument(self):
        out = pick.plan(plan_of(self.three()))
        self.assertEqual((out["slots"], out["limited_by"]), (2, "default"))
        self.assertEqual(out["launch"], ["acme/app#1", "acme/app#2"])
        self.assertEqual(states(out)["acme/app#3"], "slot")

    def test_tightest_limit_wins(self):
        out = pick.plan(plan_of(self.three(), caps={"host": 4, "seat:vendor-a": 1, "factory": 3}))
        self.assertEqual((out["slots"], out["limited_by"], out["launch"]), (1, "seat:vendor-a", ["acme/app#1"]))

    def test_a_higher_known_limit_allows_more(self):
        out = pick.plan(plan_of(self.three(), caps={"host": 5}))
        self.assertEqual(len(out["launch"]), 3)

    def test_full_capacity_waits(self):
        busy = [run("acme/web#1", ["x"]), run("acme/web#2", ["y"])]
        out = pick.plan(plan_of(self.three(), running=busy))
        self.assertEqual((out["free"], out["launch"], out["next"]), (0, [], "wait"))

    def test_zero_or_unknown_limit_never_starts_work(self):
        for caps, by in (({"host": 3, "serial-policy": 0}, "serial-policy"),
                         ({"host": 3, "seat:vendor-a": None}, "seat:vendor-a (unknown, so 0)")):
            with self.subTest(caps=caps):
                out = pick.plan(plan_of(self.three(), caps=caps))
                self.assertEqual((out["slots"], out["limited_by"], out["launch"]), (0, by, []))
                self.assertEqual(out["waves"], [[]])
                self.assertEqual(out["next"], "stop")

    def test_replan_refills_after_an_exit(self):
        q = [item(3, ["src/a"]), item(4, ["docs"])]
        full = pick.plan(plan_of(q, running=[run("acme/app#1", ["src"]), run("acme/app#2", ["lib"])]))
        self.assertEqual(full["launch"], [])
        # #1 exits with an open pull request: one snapshot moves it to unmerged; its writes still hold.
        after = pick.plan(plan_of(q, running=[run("acme/app#2", ["lib"])],
                                  unmerged=[{"id": "acme/app#1", "writes": ["src"]}]))
        self.assertEqual(after["launch"], ["acme/app#4"])
        self.assertIn("parked or in review", reason(after, "acme/app#3"))
        # #1 merges: it leaves every bucket for merged, and #3 refills the slot.
        merged = pick.plan(plan_of(q[:1], running=[run("acme/app#2", ["lib"])], merged=["acme/app#1"]))
        self.assertEqual(merged["launch"], ["acme/app#3"])

    def test_automatic_ceiling_keeps_overlap_dependency_and_resume_rules(self):
        q = [item(1, ["docs"]), item(2, ["src"], resume=True), item(3, ["src/a"]),
             item(4, ["x"], after=["acme/app#2"])]
        out = pick.plan(plan_of(q))
        self.assertEqual(out["launch"], ["acme/app#1", "acme/app#2"])
        self.assertEqual(states(out)["acme/app#3"], "conflict")
        self.assertEqual(states(out)["acme/app#4"], "dependency")

    def test_forecast_derives_concurrency_but_never_launches_before_approval(self):
        out = pick.plan(plan_of(self.three(approval="pending"), caps={"host": 3}))
        self.assertEqual((out["launch"], out["next"]), ([], "stop"))
        self.assertEqual(out["waves"], [["acme/app#1", "acme/app#2", "acme/app#3"]])


class Docs(unittest.TestCase):
    """Discovery and the runnable examples, checked offline from the skill's own files."""

    SKILL = os.path.normpath(os.path.join(HERE, "..", ".."))

    def read(self, *parts):
        with open(os.path.join(self.SKILL, *parts), encoding="utf-8") as f:
            return f.read()

    def test_front_matter_names_the_folder_and_both_forms(self):
        head = self.read("SKILL.md").split("---")[1]
        self.assertIn("\nname: jflow-auto\n", head)
        self.assertEqual(os.path.basename(self.SKILL), "jflow-auto")
        desc = " ".join(head.split("description:", 1)[1].replace(">", "", 1).split())
        self.assertLess(len(desc), 900)
        for form in ("`jflow-auto`", "`$jflow-auto`", "`/jflow-auto`", "`--plan`"):
            self.assertIn(form, desc)

    def test_triggers_cover_every_client_form_and_no_retired_flag(self):
        rows = [line.split("\t") for line in self.read("tests", "triggers.tsv").splitlines()
                if line and not line.startswith("#")]
        self.assertTrue(all(len(r) == 2 for r in rows))
        positive = {p for want, p in rows if want == "jflow-auto"}
        self.assertEqual(positive, {f"{s}jflow-auto{a}" for s in ("", "$", "/") for a in ("", " --plan")})

    def test_no_retired_parallel_flag_or_user_paths_in_the_skill(self):
        for parts in (("SKILL.md",), ("references", "run.md"), ("tests", "triggers.tsv")):
            text = self.read(*parts)
            self.assertNotIn("--parallel", text)
            self.assertNotIn('"parallel"', text)
            self.assertNotIn("/home/", text)

    def examples(self):
        skill, ref = self.read("SKILL.md"), self.read("references", "run.md")
        self.assertIn("scripts/pick.py --plan <<'JSON'", skill)
        found = re.findall(r"<<'JSON'\n(.*?)\nJSON", skill, re.S) + re.findall(r"```json\n(.*?)```", ref, re.S)
        self.assertEqual(len(found), 2)
        return [e.replace("<build vendor>", "vendor-a").replace("<check vendor>", "vendor-b") for e in found]

    def test_examples_run_and_say_what_the_docs_say(self):
        forecast_example, resume_example = self.examples()
        forecast = json.loads(run_cli(forecast_example.encode(), "--plan").stdout)  # step 2 previews
        resume = json.loads(run_cli(resume_example.encode()).stdout)  # dispatch runs without a flag
        self.assertEqual(forecast["next"], "preview")
        self.assertEqual((forecast["launch"], forecast["waves"]), ([], [["owner/repo#9"]]))
        self.assertEqual(resume["launch"], ["owner/repo#2"])
        self.assertEqual(states(resume)["owner/repo#1"], "conflict")


class Preview(unittest.TestCase):
    """--plan previews: old grants count as pending, nothing launches, nothing says launch or wait."""

    def facts(self):
        q = [item(1, ["a"]), item(2, ["b"]), item(3, ["c"]), item(4, ["d"], approval="withheld")]
        return plan_of(q, caps={"host": 3}, running=[run("acme/web#1", ["x"])],
                       unmerged=[{"id": "acme/app#9", "writes": ["c"]}])

    def cli(self, data, *args):
        proc = run_cli(json.dumps(data).encode(), *args)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_grants_with_live_parked_and_withheld_work_never_launch_in_preview(self):
        out = self.cli(self.facts(), "--plan")
        self.assertEqual((out["launch"], out["next"], out["held"]), ([], "preview", ["acme/app#9"]))
        self.assertEqual(states(out), {"acme/app#1": "approval", "acme/app#2": "approval",
                                       "acme/app#3": "approval", "acme/app#4": "withheld"})
        self.assertEqual([e["state"] for e in out["forecast"]], ["launch", "launch", "conflict", "withheld"])
        self.assertIn("acme/app#9", reason({"items": out["forecast"]}, "acme/app#3"))
        self.assertEqual((out["slots"], out["free"], out["waves"][0]), (3, 2, ["acme/app#1", "acme/app#2"]))

    def test_dispatch_versus_preview_on_three_granted_disjoint_items(self):
        data = plan_of([item(1, ["a"]), item(2, ["b"]), item(3, ["c"])])
        self.assertEqual(self.cli(data)["launch"], ["acme/app#1", "acme/app#2"])
        preview = self.cli(data, "--plan")
        self.assertEqual((preview["launch"], preview["next"]), ([], "preview"))
        self.assertEqual(preview["waves"], [["acme/app#1", "acme/app#2"], ["acme/app#3"]])

    def test_preview_never_resumes(self):
        proc = run_cli(json.dumps(plan_of([item(2, ["src"], resume=True)])).encode(), "--plan")
        self.assertEqual((proc.returncode, proc.stdout), (2, b""))
        self.assertIn(b"never resumes", proc.stderr)


class Usage(unittest.TestCase):
    def test_only_no_argument_or_plan_is_accepted(self):
        data = json.dumps(plan_of([item(1, ["a"])])).encode()
        for args in (["--plan", "--plan"], ["--parallel", "10"], ["--parallel=10"], ["--plan=1"],
                     ["--PLAN"], ["-p"], ["plan"], ["--plan", "extra"], ["--dispatch"], [""]):
            with self.subTest(args=args):
                proc = run_cli(data, *args)
                self.assertEqual((proc.returncode, proc.stdout), (2, b""))
                self.assertTrue(proc.stderr.startswith(b"error: "))
        self.assertIn(b"--parallel is retired", run_cli(data, "--parallel", "10").stderr)

    def test_retired_and_ambiguous_caps_and_keys(self):
        for caps in ({"parallel": 4}, {"Parallel ": 4}, {" PAR ALLEL": 4}, {"host": 2, "Host ": 3}):
            with self.subTest(caps=caps), self.assertRaises(pick.PlanError):
                pick.plan(plan_of([item(1, ["a"])], caps=caps))
        with self.assertRaises(pick.PlanError) as ctx:
            pick.plan(plan_of([item(1, ["a"], parallel=4)]))
        self.assertIn("retired", str(ctx.exception))


class FailsClosed(unittest.TestCase):
    def rejects(self, data, fragment):
        with self.assertRaises(pick.PlanError) as ctx:
            pick.plan(data)
        self.assertIn(fragment, str(ctx.exception))

    def test_ids(self):
        for bad in ("example/app#1\n", "../repo#1", "./repo#1", "acme/..#1", "acme/.#1", "-acme/app#1", "app#1",
                    "acme/app#0", " acme/app#1", "acme/app#1 "):
            with self.subTest(bad=bad):
                self.rejects(plan_of([item(1, ["a"], id=bad)]), "not owner/repo#N")
        self.rejects(plan_of([item(1, ["b"])], running=[run("acme/app#1", ["a"])]), "also in running")
        self.rejects(plan_of([item(1, ["b"])], merged=["ACME/app#1"]), "also in merged")
        self.rejects(plan_of([item(1, ["a"], after=["acme/app#1"])]), "wait for itself")

    def test_keys_and_types(self):
        self.rejects({**plan_of([]), "priority": 1}, "unknown key 'priority'")
        self.rejects(plan_of([item(1, ["a"], approved=True)]), "unknown key 'approved'")
        self.rejects(plan_of([item(1, ["a"], approval="yes")]), "expected one of")
        self.rejects({**plan_of([]), "parallel": 2}, "'parallel' is retired")
        self.rejects(plan_of([], caps={"host": True}), "whole numbers")
        self.rejects(plan_of([], caps={"host": -1}), "whole numbers")
        self.rejects(plan_of([], caps={"host": "2"}), "whole numbers")
        self.rejects(plan_of([], caps={" ": 2}), "whole numbers")
        self.rejects(plan_of([], caps=[2]), "whole numbers")
        self.rejects(plan_of([item(1, [])]), "at least one path")
        self.rejects(plan_of([item(1, ["a"], resources=[" "])]), "only spaces")
        q = item(1, ["a"])
        del q["resources"]
        self.rejects(plan_of([q]), "missing key 'resources'")


class Cli(unittest.TestCase):
    def test_prints_a_decision(self):
        proc = run_cli(json.dumps(plan_of([item(1, ["a"])])).encode())
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["launch"], ["acme/app#1"])

    def test_bad_input_exits_2_with_nothing_on_stdout(self):
        good = json.dumps(plan_of([item(1, ["a"])]))
        dup = good.replace('"approval": "granted"', '"approval": "pending", "approval": "granted"')
        cases = {"empty": b"", "not json": b"nope", "invalid utf-8": b'{"caps": \xff}',
                 "duplicate key": dup.encode(), "too deep": b"[" * 100000 + b"]" * 100000,
                 "too large": b" " * (pick.MAX_BYTES + 1),
                 "huge int": good.replace('"caps": {}', '"caps": {"host": 1' + "0" * 5000 + "}").encode(),
                 "big int": good.replace('"caps": {}', '"caps": {"host": 10000000}').encode(),
                 "retired parallel": good.replace('"caps": {}', '"parallel": 4, "caps": {}').encode(),
                 "NaN": good.replace('"caps": {}', '"caps": {"host": NaN}').encode()}
        for name, data in cases.items():
            with self.subTest(name):
                proc = run_cli(data)
                self.assertEqual(proc.returncode, 2, proc.stdout)
                self.assertEqual(proc.stdout, b"")
                self.assertTrue(proc.stderr.startswith(b"error: "), proc.stderr[:200])

    def test_uses_only_pure_standard_modules(self):
        with open(SCRIPT, encoding="utf-8") as f:
            imports = {line.split()[1] for line in f if line.startswith(("import ", "from "))}
        self.assertEqual(imports, {"json", "re", "sys", "unicodedata"})


if __name__ == "__main__":
    unittest.main()
