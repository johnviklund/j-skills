import contextlib
import datetime
import io
import os
import json
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import roadmap  # noqa: E402

STRIP_EXACT = frozenset({
    "JFLOW_CONFIG",
    "JFLOW_GH_LOCAL",
    "JFLOW_TRUSTED_DECISIONS",
    "GH_REPO",
})


def clean_env(extra=None):
    """Return os.environ stripped of inherited Git, jflow, and GH_REPO settings."""
    env = {
        k: v for k, v in os.environ.items()
        if not k.startswith("GIT_") and k not in STRIP_EXACT
    }
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    if extra:
        env.update(extra)
    return env

ITEM = """\
### {slug} · {outcome}

- **Status:** {status}
- **Problem:** Admins cannot see an overview of the important data.
  They export three CSVs by hand every Monday.
- **Impact:** ~1 hour a week back for each of 4 admins
- **Solved when:** an admin reads this week's totals in one place.
- **Budget:** about 100 lines
- **Run:** jflow · app
- **Serves:** {serves}
- **After:** {after}
"""


PRODUCT = """\
# App
## The desired state
### One place for the numbers
## Principles
### Fast exports
"""


def item(slug, status="open", after="none", outcome="an outcome", serves="One place for the numbers"):
    return ITEM.format(slug=slug, status=status, after=after, outcome=outcome, serves=serves)


def roadmap_text(next_lines, groups):
    parts = ["# Roadmap", "Updated: 2026-11-11", "", "## Next up"]
    parts += next_lines
    for group, items in groups.items():
        parts += ["", f"## {group}", ""] + items
    return "\n".join(parts) + "\n"


class Run(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, clean_env(), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "ROADMAP.md")
        self.product = os.path.join(self.tmp.name, "PRODUCT.md")
        self.write(PRODUCT, self.product)

    def write(self, text, path=None):
        with open(path or self.path, "w", encoding="utf-8") as f:
            f.write(text)

    def run_cmd(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = roadmap.main(list(args))
        return code, out.getvalue().splitlines()


class CheckTest(Run):
    def test_valid_roadmap_is_silent(self):
        self.write(roadmap_text(
            ["1. export-csv · admins ask weekly", "2. fix-login · blocks two users"],
            {"Features": [item("export-csv", serves="Fast exports")], "Bugs": [item("fix-login", after="export-csv")]},
        ))
        code, lines = self.run_cmd("check", self.path)
        self.assertEqual((code, lines), (0, []))

    def test_missing_required_field_is_an_error(self):
        text = roadmap_text(["1. a · why"], {"Features": [item("a")]}).replace("- **Solved when:** an admin reads this week's totals in one place.\n", "")
        self.write(text)
        code, lines = self.run_cmd("check", self.path)
        self.assertEqual(code, 1)
        self.assertIn("missing 'Solved when:'", "\n".join(lines))

    def test_missing_impact_is_an_error(self):
        text = roadmap_text(["1. a · why"], {"Features": [item("a")]}).replace("- **Impact:** ~1 hour a week back for each of 4 admins\n", "")
        self.write(text)
        code, lines = self.run_cmd("check", self.path)
        self.assertEqual(code, 1)
        self.assertIn("missing 'Impact:'", "\n".join(lines))

    def test_options_parses_but_is_stale(self):
        text = roadmap_text(["1. a · why"], {"Features": [item("a")]})
        text = text.replace("- **Run:** jflow · app\n", "- **Run:** jflow · app\n- **Options:** ➡️ a) a dashboard · b) do nothing\n")
        self.write(text)
        code, lines = self.run_cmd("check", self.path)
        self.assertEqual(code, 0)
        self.assertIn("'Options:' picks a fix before jflow spec", "\n".join(lines))

    def test_plain_fields_parse_but_are_stale(self):
        text = roadmap_text(["1. a · why"], {"Features": [item("a")]})
        text = re.sub(r"^- \*\*([A-Za-z ]+):\*\* ", r"\1: ", text, flags=re.M)
        self.write(text)
        code, lines = self.run_cmd("check", self.path)
        self.assertEqual(code, 0)
        self.assertIn("1 items write fields as plain lines", "\n".join(lines))

    def test_unknown_section_and_duplicate_slug(self):
        text = roadmap_text(["1. a · why"], {"Features": [item("a")], "Bugs": [item("a")]})
        text += "\n## Ideas\n"
        self.write(text)
        code, lines = self.run_cmd("check", self.path)
        out = "\n".join(lines)
        self.assertEqual(code, 1)
        self.assertIn("slug 'a' is used twice", out)
        self.assertIn("'## Ideas' is not a group", out)

    def test_bad_status_and_unknown_field(self):
        text = roadmap_text(["1. a · why"], {"Features": [item("a", status="maybe")]})
        text = text.replace("- **Run:** jflow · app\n", "- **Run:** jflow · app\n- **Owner:** me\n")
        self.write(text)
        code, lines = self.run_cmd("check", self.path)
        out = "\n".join(lines)
        self.assertEqual(code, 1)
        self.assertIn("Status reads open", out)
        self.assertIn("unknown item line", out)

    def test_next_up_limit_and_unknown_slug(self):
        slugs = [f"s{i}" for i in range(6)]
        text = roadmap_text([f"{i + 1}. {s} · why" for i, s in enumerate(slugs)] + ["7. ghost · why"],
                            {"Tooling": [item(s) for s in slugs]})
        self.write(text)
        code, lines = self.run_cmd("check", self.path)
        out = "\n".join(lines)
        self.assertEqual(code, 1)
        self.assertIn("Next up holds 7 items; at most 5", out)
        self.assertIn("'ghost', which is not an item", out)

    def test_after_must_exist_unless_archived(self):
        self.write(roadmap_text(["1. a · why"], {"Features": [item("a", after="old-one")]}))
        code, lines = self.run_cmd("check", self.path)
        self.assertEqual(code, 1)
        self.assertIn("'old-one', which is in neither", "\n".join(lines))
        self.write("# Archive\n\n### old-one · shipped\nStatus: done 2026-11-01 abc1234\n",
                   os.path.join(self.tmp.name, "ROADMAP_ARCHIVE.md"))
        code, lines = self.run_cmd("check", self.path)
        self.assertEqual((code, lines), (0, []))

    def test_stale_findings_do_not_fail(self):
        text = roadmap_text(
            ["1. b · why", "2. a · why"],
            {"Features": [item("a", status="done 2026-11-10 d55d0e1"), item("b", after="c"), item("c")]},
        )
        self.write(text)
        code, lines = self.run_cmd("check", self.path)
        out = "\n".join(lines)
        self.assertEqual(code, 0)
        self.assertIn("stale: line", out)
        self.assertIn("a: done, move it to the archive", out)
        self.assertIn("Next up names 'a', which is done", out)
        self.assertIn("'b' waits for 'c'", out)

    def test_repo_runs_show_done_and_started(self):
        repo = os.path.join(self.tmp.name, "app")
        for slug, status in (("a", "done"), ("b", "ready")):
            os.makedirs(os.path.join(repo, ".jflow", slug))
            self.write(f"# {slug}\nStatus: {status}\nBase: abc1234\n", os.path.join(repo, ".jflow", slug, "spec.md"))
        self.write(roadmap_text(["1. a · why"], {"Features": [item("a"), item("b")]}))
        code, lines = self.run_cmd("check", self.path, "--repo", repo)
        out = "\n".join(lines)
        self.assertEqual(code, 0)
        self.assertIn("a: its jflow run in app is done", out)
        self.assertIn("b: its jflow run in app has started", out)

    def test_missing_file_names_the_problem(self):
        with self.assertRaises(SystemExit) as cm:
            self.run_cmd("check", os.path.join(self.tmp.name, "nope.md"))
        self.assertIn("cannot read", str(cm.exception.code))


class NextTest(Run):
    def test_next_lists_status(self):
        self.write(roadmap_text(["1. a · why", "2. b · why"],
                                {"Features": [item("a", status="started"), item("b")]}))
        code, lines = self.run_cmd("next", self.path)
        self.assertEqual((code, lines), (0, ["1. a · started", "2. b · open"]))

    def test_next_empty(self):
        self.write(textwrap.dedent("""\
            # Roadmap
            ## Next up
            """))
        self.assertEqual(self.run_cmd("next", self.path), (0, ["Next up is empty"]))


if __name__ == "__main__":
    unittest.main()


class ProductTest(Run):
    def test_serves_must_name_a_product_heading(self):
        self.write(roadmap_text(["1. a · why"], {"Features": [item("a", serves="World peace"), item("b", serves="Fast exports")]}))
        code, lines = self.run_cmd("check", self.path)
        out = "\n".join(lines)
        self.assertEqual(code, 1)
        self.assertIn("Serves 'World peace' is not a heading in PRODUCT.md", out)
        self.assertIn("outcome 'One place for the numbers' has no open item", out)

    def test_missing_serves_is_an_error_when_product_exists(self):
        self.write(roadmap_text(["1. a · why"], {"Features": [item("a").replace("- **Serves:** One place for the numbers\n", "")]}))
        code, lines = self.run_cmd("check", self.path)
        self.assertEqual(code, 1)
        self.assertIn("missing 'Serves:'", "\n".join(lines))

    def test_without_product_serves_is_optional(self):
        os.remove(self.product)
        self.write(roadmap_text(["1. a · why"], {"Features": [item("a").replace("- **Serves:** One place for the numbers\n", "")]}))
        code, lines = self.run_cmd("check", self.path)
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["stale: no PRODUCT.md beside the roadmap: the bootstrap skill writes one"])

    def test_product_flag_overrides_the_default(self):
        other = os.path.join(self.tmp.name, "north.md")
        self.write("# X\n## The desired state\n### Speed\n", other)
        self.write(roadmap_text(["1. a · why"], {"Features": [item("a", serves="Speed")]}))
        self.assertEqual(self.run_cmd("check", self.path, "--product", other), (0, []))


FAKE_GH = """\
#!/usr/bin/env python3
import os, sys
with open(os.environ["FAKE_GH_LOG"], "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
repo = sys.argv[sys.argv.index("-R") + 1] if "-R" in sys.argv else ""
if os.environ.get("FAKE_GH_FAIL") and repo in os.environ.get("FAKE_GH_FAIL_REPO", repo):
    sys.stderr.write(os.environ["FAKE_GH_FAIL"] + "\\nrun gh auth login\\n")
    sys.exit(4)
sys.stdout.write(open(os.environ["FAKE_GH_JSON"] + (repo and "." + repo.replace("/", "_"))).read())
"""


def issue(number, labels=(), body="- **Problem:** p\n- **Solved when:** s\n- **Serves:** x\n", comments=()):
    return {"number": number, "title": f"issue {number}", "labels": [{"name": l} for l in labels],
            "body": body, "comments": [{"body": c} for c in comments]}


def card(order, extra=""):
    """A Next issue body with every field a Next card needs."""
    return ("- **Problem:** p\n- **Solved when:** s\n- **Serves:** x\n- **Helps:** h\n- **Moves:** m\n"
            f"- **Grounded in:** g\n- **Confidence:** High\n- **Order:** {order}\n{extra}")


class FakeGh(unittest.TestCase):
    """A fake gh on PATH in a temp git repo."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.repo = os.path.join(self.dir, "repo")
        bin_dir = os.path.join(self.dir, "bin")
        os.mkdir(bin_dir)
        with open(os.path.join(bin_dir, "gh"), "w") as f:
            f.write(FAKE_GH)
        os.chmod(os.path.join(bin_dir, "gh"), 0o755)
        self.log = os.path.join(self.dir, "gh.log")
        self.fixture = os.path.join(self.dir, "issues.json")
        patcher = mock.patch.dict(
            os.environ,
            clean_env({
                "PATH": bin_dir + os.pathsep + os.environ.get("PATH", ""),
                "FAKE_GH_LOG": self.log,
                "FAKE_GH_JSON": self.fixture,
                "FAKE_GH_FAIL": "",
            }),
            clear=True,
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        cwd = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, cwd)

    def issues(self, items):
        with open(self.fixture, "w") as f:
            json.dump(items, f)

    def git_config(self, key, value):
        subprocess.run(["git", "config", key, value], check=True)

    def run_cmd(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = roadmap.main(list(args))
        return code, out.getvalue().splitlines()

    def gh_calls(self):
        with open(self.log) as f:
            return f.read().splitlines()


class GitHubTest(FakeGh):
    """GitHub mode and the wiki scan of the current repo."""

    def test_board_next_and_check(self):
        with open("PRODUCT.md", "w") as f:
            f.write("# App\n")
        self.issues([issue(n, ["next"], body=card(n)) for n in range(1, 7)]
                    + [issue(7, ["next", "in-progress"]), issue(8, body="Just an idea."),
                       issue(9, ["needs-human"])])
        self.git_config("jflow.mode", "github")
        code, lines = self.run_cmd("next")
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["Next:"] + [f"  #{n} · issue {n}" for n in range(1, 7)]
                         + ["Backlog:", "  #8 · issue 8"])
        code, lines = self.run_cmd("check")
        self.assertEqual(code, 0)
        self.assertEqual(lines, [
            "stale: #7: in flight but still labelled 'next'; remove the label",
            "stale: #8: body has no 'Problem:', 'Solved when:', 'Serves:'",
        ])
        self.assertTrue(all(c.startswith("issue list --state open") and "-R" not in c for c in self.gh_calls()))
        # A FILE named on the command line stays in file mode.
        with self.assertRaises(SystemExit) as cm:
            self.run_cmd("check", "ROADMAP.md")
        self.assertIn("cannot read ROADMAP.md", str(cm.exception.code))

    def test_next_card_fields_order_and_challenges(self):
        def check(items, product=False):
            if product:
                with open("PRODUCT.md", "w") as f:
                    f.write("# App\n")
            elif os.path.exists("PRODUCT.md"):
                os.remove("PRODUCT.md")
            self.issues(items)
            return self.run_cmd("check", "--github")

        bare = "- **Problem:** p\n- **Solved when:** s\n"
        cases = [
            ("Next card without its confidence fields",
             [issue(1, ["next"], body=bare + "- **Order:** 1\n")], False,
             (0, ["stale: #1: in Next but body has no 'Helps:', 'Moves:' or 'Challenges:', "
                  "'Grounded in:', 'Confidence:'"])),
            ("challenges card needs neither Moves nor Serves",
             [issue(1, ["next", "challenges"], body=bare + "- **Helps:** h\n- **Challenges:** c\n"
                    "- **Grounded in:** g\n- **Confidence:** High\n- **Order:** 1\n")], True, (0, [])),
            ("bad Confidence, duplicate Order, After inversion",
             [issue(10, ["next"], body=card(1).replace("High", "80%") + "- **After:** #20\n"),
              issue(20, ["next"], body=card(1).replace("High", "Medium") + "- **After:** none\n")], False,
             (0, ["stale: #10: Confidence '80%' is not High, Medium or Low",
                  "stale: #10: After #20, but Next starts #20 later; raise its Order",
                  "stale: #20: Order 1 is also #10's; give each Next issue its own"])),
            ("Backlog may stay rough", [issue(1, body=bare)], False, (0, [])),
            ("a todo Backlog issue needs no item fields", [issue(8, ["todo"], body="Fix flaky retry.")], True, (0, [])),
            ("a todo issue in Next needs every field",
             [issue(9, ["next", "todo"], body="Rough idea.")], True,
             (0, ["stale: #9: body has no 'Problem:', 'Solved when:', 'Serves:'",
                  "stale: #9: in Next but body has no 'Helps:', 'Moves:' or 'Challenges:', "
                  "'Grounded in:', 'Confidence:', 'Order:'"])),
            ("empty fields count as missing",
             [issue(1, ["next"], body=bare + "- **Helps:**\n- **Moves:** \n- **Grounded in:**\n"
                    "- **Confidence:**\n- **Order:** 1\n")], False,
             (0, ["stale: #1: in Next but body has no 'Helps:', 'Moves:' or 'Challenges:', "
                  "'Grounded in:', 'Confidence:'"])),
        ] + [(f"Order {bad}", [issue(1, ["next"], body=card(bad))], False,
              (0, [f"stale: #1: Order '{bad}' is not a whole number from 1 to 5"]))
             for bad in ("0", "6", "1.5", "1/2")]
        for name, items, product, want in cases:
            with self.subTest(name):
                self.assertEqual(check(items, product), want)

        self.issues([issue(10, ["next"], body=card(2)), issue(20, ["next"], body=card(1)),
                     issue(5, ["next"], body=card("?")), issue(30, body=bare)])
        self.assertEqual(self.run_cmd("next", "--github")[1],
                         ["Next:", "  #20 · issue 20", "  #10 · issue 10", "  #5 · issue 5", "Backlog:", "  #30 · issue 30"])
        self.issues([dict(issue(8, ["todo"], body="Fix flaky retry."), title="Fix retry")])
        self.assertEqual(self.run_cmd("next", "--github"), (0, ["Next:", "  none", "Backlog:", "  #8 · Fix retry"]))

    def test_gh_missing_or_unauthenticated_fails_in_one_line(self):
        empty = os.path.join(self.dir, "empty")
        os.mkdir(empty)
        for env, cause in (({"PATH": empty}, "error: gh is not installed or not on PATH"),
                           ({"FAKE_GH_FAIL": "To get started with GitHub CLI, please run: gh auth login"},
                            "error: gh failed: To get started with GitHub CLI, please run: gh auth login")):
            with self.subTest(cause=cause):
                saved = {k: os.environ[k] for k in env}
                os.environ.update(env)
                try:
                    with self.assertRaises(SystemExit) as cm:
                        self.run_cmd("next", "--github")
                finally:
                    os.environ.update(saved)
                self.assertEqual(cm.exception.code, cause)
        self.assertEqual(os.listdir(self.repo), [".git"])

    def test_wiki_scan(self):
        self.assertEqual(self.run_cmd("wiki"), (0, []))  # no wiki folder set: silent, no gh call
        self.assertFalse(os.path.exists(self.log))
        wiki = os.path.join(self.dir, "wiki")
        os.makedirs(os.path.join(wiki, "topic"))
        for name, days_old in (("old.md", 30), ("topic/linked.md", 1), ("topic/fresh.md", 1), ("notes.txt", 1)):
            path = os.path.join(wiki, name)
            with open(path, "w") as f:
                f.write("page\n")
            t = (datetime.datetime.now() - datetime.timedelta(days=days_old)).timestamp()
            os.utime(path, (t, t))
        self.issues([issue(3, comments=["See wiki/topic/linked.md for the evidence."])])
        self.assertEqual(self.run_cmd("wiki", "--wiki", wiki), (0, ["topic/fresh.md"]))
        self.git_config("roadmap.wikiPath", wiki)
        old = (datetime.date.today() - datetime.timedelta(days=60)).isoformat()
        self.assertEqual(self.run_cmd("wiki", "--since", old), (0, ["old.md", "topic/fresh.md"]))
        self.git_config("roadmap.wikiLastScan", old)
        self.assertEqual(self.run_cmd("wiki"), (0, ["old.md", "topic/fresh.md"]))
        self.git_config("roadmap.wikiLastScan", datetime.date.today().isoformat())
        self.assertEqual(self.run_cmd("wiki"), (0, []))

    def test_wiki_reference_names_the_page_path(self):
        # check-1 defects 1 and 2: a same-named page in another folder, and a percent-encoded link.
        # check-2 defects 1 and 2: a link with a title, and a URL with a query string.
        wiki = os.path.join(self.dir, "wiki")
        for name in ("alpha/plan.md", "beta/plan.md", "plan.md", "release plan.md", "titled.md", "query.md"):
            os.makedirs(os.path.dirname(os.path.join(wiki, name)), exist_ok=True)
            with open(os.path.join(wiki, name), "w") as f:
                f.write("page\n")
        self.issues([issue(3, comments=[
            "See wiki/alpha/plan.md and [Evidence](wiki/release%20plan.md).",
            '[Source](wiki/titled.md "Source page")',
            "https://github.com/o/r/blob/main/wiki/query.md?plain=1",
        ])])
        self.assertEqual(self.run_cmd("wiki", "--wiki", wiki), (0, ["beta/plan.md", "plan.md"]))


class MultiRepoTest(FakeGh):
    """GitHub mode across several OWNER/NAME repos: the fake gh answers each -R from its own file."""

    def repos(self, **by_repo):
        for repo, items in by_repo.items():
            with open(self.fixture + "." + repo.replace("/", "_"), "w") as f:
                json.dump(items, f)

    def test_board_spans_repos_and_ignores_labels(self):
        idea = issue(5, ["stage:idea"], body="An idea, see wiki/idea.md")
        self.repos(**{"a/alpha": [issue(1, ["next"], body=card(2)), issue(3)],
                      "a/beta": [issue(2, ["next"], body=card(1)), idea]})
        want = ["Next:", "  beta#2 · issue 2", "  alpha#1 · issue 1",
                "Backlog:", "  alpha#3 · issue 3", "  beta#5 · issue 5"]
        flags = ("--repo", "a/alpha", "--repo", "a/beta")
        self.assertEqual(self.run_cmd("next", "--github", *flags), (0, want))
        calls = self.gh_calls()
        self.assertEqual([c.split("-R ")[1] for c in calls], ["a/alpha", "a/beta"])
        self.assertEqual(self.run_cmd("check", "--github", *flags)[1][-1], "stale: beta#5: body has no 'Problem:', 'Solved when:'")
        self.git_config("roadmap.repo", "a/alpha")
        subprocess.run(["git", "config", "--add", "roadmap.repo", "a/beta"], check=True)
        self.git_config("roadmap.ignoreLabel", "stage:idea")
        self.assertEqual(self.run_cmd("next", "--github"), (0, want[:-1]))
        self.assertEqual(self.run_cmd("check", "--github"), (0, []))
        self.assertEqual(self.run_cmd("next", "--github", "--ignore-label", "none")[1], want)
        # Two listed repos with one NAME: output names the owner too.
        self.repos(**{"b/alpha": [issue(9)]})
        self.assertEqual(self.run_cmd("next", "--github", "--repo", "a/alpha", "--repo", "b/alpha")[1][-2:],
                         ["  a/alpha#3 · issue 3", "  b/alpha#9 · issue 9"])

    def test_next_has_no_cap_and_orders_across_repos(self):
        self.repos(**{"a/alpha": [issue(n, ["next"], body=card(n)) for n in (1, 3, 5, 7)],
                      "a/beta": [issue(n, ["next"], body=card(n)) for n in (2, 4, 6, 8)]})
        flags = ("check", "--github", "--repo", "a/alpha", "--repo", "a/beta")
        self.assertEqual(self.run_cmd(*flags), (0, []))
        self.repos(**{"a/alpha": [issue(1, ["next"], body=card(1)), issue(2, ["next"], body=card(7))],
                      "a/beta": [issue(1, ["next"], body=card(1))]})
        self.assertEqual(self.run_cmd(*flags), (0, [
            "stale: beta#1: Order 1 is also alpha#1's; give each Next issue its own",
            "stale: alpha#2: Order '7' is not a whole number from 1 to 5"]))

    def test_after_names_issues_across_repos(self):
        waits = issue(10, ["next"], body=card(1, "- **After:** beta#20\n"))
        stale = "stale: alpha#10: After beta#20"
        cases = [
            ("later in Next", [issue(20, ["next"], body=card(2))],
             [f"{stale}, but Next starts beta#20 later; raise its Order"]),
            ("open in Backlog", [issue(20)],
             [f"{stale}, which waits in Backlog; promote it to Next or move alpha#10 out"]),
            ("earlier in Next", [issue(20, ["next"], body=card(1))], None),
            ("in flight", [issue(20, ["in-progress"])], []),
            ("closed", [], []),
        ]
        for name, beta, want in cases:
            with self.subTest(name):
                body = card(2, "- **After:** a/beta#20\n") if want is None else waits["body"]
                self.repos(**{"a/alpha": [dict(waits, body=body)], "a/beta": beta})
                self.assertEqual(self.run_cmd("check", "--github", "--repo", "a/alpha", "--repo", "a/beta"),
                                 (0, want or []))

    def test_bad_repo_or_failing_gh_stops_before_output(self):
        self.repos(**{"a/ok": [issue(1, ["next"], body=card(1))]})
        os.environ.update(FAKE_GH_FAIL="HTTP 404: Not Found", FAKE_GH_FAIL_REPO="a/bad")
        self.addCleanup(os.environ.pop, "FAKE_GH_FAIL_REPO")
        for args, cause in ((("--repo", "not-a-slug"), "error: --repo not-a-slug is not OWNER/NAME"),
                            (("--repo", "a/ok", "--repo", "a/bad"), "error: gh failed on a/bad: HTTP 404: Not Found")):
            for cmd in ("check", "next"):
                with self.subTest(cmd=cmd, cause=cause):
                    out = io.StringIO()
                    with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as cm:
                        roadmap.main([cmd, "--github", *args])
                    self.assertEqual((cm.exception.code, out.getvalue()), (cause, ""))

    def test_wiki_reads_every_repo_once(self):
        wiki = os.path.join(self.dir, "wiki")
        os.mkdir(wiki)
        for name in ("a.md", "b.md", "c.md", "idea.md"):
            with open(os.path.join(wiki, name), "w") as f:
                f.write("page\n")
        self.repos(**{"a/alpha": [issue(1, comments=["see wiki/a.md"])],
                      "a/beta": [issue(2, body="see wiki/b.md"), issue(5, ["stage:idea"], body="see wiki/idea.md")]})
        flags = ("wiki", "--wiki", wiki, "--repo", "a/alpha", "--repo", "a/beta")
        self.assertEqual(self.run_cmd(*flags), (0, ["c.md"]))
        self.assertEqual(self.run_cmd(*flags, "--ignore-label", "stage:idea"), (0, ["c.md", "idea.md"]))
        self.assertEqual([c.split("-R ")[1] for c in self.gh_calls()], ["a/alpha", "a/beta"] * 2)

    def test_check_1_defects(self):
        # Defect 1: an Order past the size of Next.
        self.repos(**{"a/alpha": [issue(1, ["next"], body=card(1))], "a/beta": [issue(2, ["next"], body=card(4))]})
        self.assertEqual(self.run_cmd("check", "--github", "--repo", "a/alpha", "--repo", "a/beta"),
                         (0, ["stale: beta#2: Order 4 is past the 2 issues in Next; number Next from 1"]))
        # Defect 2: repo names ignore case, in --repo and in After.
        later = [issue(20, ["next"], body=card(2))]
        for after in ("A/Beta#20", "Beta#20"):
            with self.subTest(after=after):
                self.repos(**{"a/alpha": [issue(10, ["next"], body=card(1, f"- **After:** {after}\n"))],
                              "a/beta": later})
                self.assertEqual(self.run_cmd("check", "--github", "--repo", "a/alpha", "--repo", "a/beta",
                                              "--repo", "A/Beta"),
                                 (0, ["stale: alpha#10: After beta#20, but Next starts beta#20 later; raise its Order"]))
        # Defect 3: with no repos listed, NAME#N and OWNER/NAME#N name the current repo from origin.
        subprocess.run(["git", "remote", "add", "origin", "https://github.com/a/alpha.git"], check=True)
        for after, want in (("alpha#20", 1), ("a/alpha#20", 1), ("other#20", 0)):
            with self.subTest(after=after):
                self.issues([issue(10, ["next"], body=card(1, f"- **After:** {after}\n")), later[0]])
                self.assertEqual(len(self.run_cmd("check", "--github")[1]), want)

    def test_check_2_current_repo_is_the_one_gh_reads(self):
        # Defect 1: GH_REPO and `gh repo set-default` outrank origin, as in gh itself.
        subprocess.run(["git", "remote", "add", "origin", "https://github.com/a/alpha.git"], check=True)
        subprocess.run(["git", "remote", "add", "upstream", "git@github.com:a/gamma.git"], check=True)
        self.issues([issue(10, ["next"], body=card(1, "- **After:** beta#20, gamma#20\n")),
                     issue(20, ["next"], body=card(2))])
        stale = lambda: len(self.run_cmd("check", "--github")[1])
        self.assertEqual(stale(), 1)  # upstream outranks origin
        self.git_config("remote.origin.gh-resolved", "base")
        self.assertEqual(stale(), 0)  # set-default chose origin, a/alpha
        os.environ["GH_REPO"] = "a/beta"
        self.addCleanup(os.environ.pop, "GH_REPO")
        self.assertEqual(stale(), 1)


class IsolationTest(unittest.TestCase):
    def test_inherited_env_ignored_while_explicit_gh_repo_works(self):
        tests_dir = os.path.dirname(os.path.abspath(__file__))
        with tempfile.TemporaryDirectory() as tmp:
            hooks_dir, hook_log = os.path.join(tmp, "hooks"), os.path.join(tmp, "hooks.log")
            os.mkdir(hooks_dir)
            for hook in ("pre-commit", "commit-msg", "post-commit", "pre-push"):
                path = os.path.join(hooks_dir, hook)
                with open(path, "w") as f:
                    f.write(f'#!/bin/sh\necho {hook} >> "{hook_log}"\nexit 1\n')
                os.chmod(path, 0o755)
            gitconfig = os.path.join(tmp, "global.gitconfig")
            with open(gitconfig, "w") as f:
                f.write(f"[jflow]\n\tmode = github\n[core]\n\thooksPath = {hooks_dir}\n")
            jflow_cfg = os.path.join(tmp, "jflow.json")
            with open(jflow_cfg, "w") as f:
                f.write('{"schema_version": 1, "mode": "github"}\n')
            polluted = {
                **os.environ,
                "PYTHONPATH": tests_dir,
                "GIT_DIR": os.path.join(tmp, "missing-git-dir"),
                "GIT_CONFIG_GLOBAL": gitconfig,
                "GIT_CONFIG_PARAMETERS": f"'core.hooksPath={hooks_dir}' 'jflow.mode=github'",
                "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": "core.hooksPath",
                "GIT_CONFIG_VALUE_0": hooks_dir,
                "JFLOW_CONFIG": jflow_cfg,
                "JFLOW_GH_LOCAL": "1",
                "JFLOW_TRUSTED_DECISIONS": os.path.join(tmp, "bad-decisions.jsonl"),
                "GH_REPO": "evil/repo",
            }
            targets = [
                "test_roadmap.CheckTest.test_valid_roadmap_is_silent",
                "test_roadmap.MultiRepoTest.test_check_2_current_repo_is_the_one_gh_reads",
            ]
            result = subprocess.run([sys.executable, "-m", "unittest", *targets],
                                    cwd=tests_dir, env=polluted, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertFalse(os.path.exists(hook_log))
