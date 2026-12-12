"""The memory folder rule and compact's acceptance commands, run as published in the skills."""
import os
import pathlib
import re
import subprocess
import tempfile
import textwrap
import unittest

SKILLS = pathlib.Path(__file__).resolve().parents[3]
REMEMBER = (SKILLS / "memory.remember/SKILL.md").read_text()
COMPACT = (SKILLS / "memory.compact/SKILL.md").read_text()


def block(text, after):
    """The first sh block after the heading or phrase `after`, dedented."""
    match = re.search(r"```sh\n(.*?)\n\s*```", text[text.index(after):], re.S)
    return textwrap.dedent(match.group(1)) + "\n"


RULE = block(REMEMBER, "## Where memory lives")
ACCEPT = block(COMPACT, "accept as one guarded sequence")


class MemoryLayoutTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(tmp.name)
        gitconfig = self.tmp / "gitconfig"
        gitconfig.write_text("[user]\n\tname = t\n\temail = t@example.com\n"
                             "[commit]\n\tgpgsign = false\n[init]\n\tdefaultBranch = main\n")
        self.env = {**os.environ, "GIT_CONFIG_GLOBAL": str(gitconfig), "GIT_CONFIG_NOSYSTEM": "1"}

    def git(self, cwd, *args):
        return subprocess.run(["git", *args], cwd=cwd, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def sh(self, cwd, script):
        return subprocess.run(["sh", "-c", script], cwd=cwd, env=self.env,
                              capture_output=True, text=True)

    def repo(self, name, files):
        root = self.tmp / name
        root.mkdir()
        self.git(root, "init", "-q")
        for path, text in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text)
        self.git(root, "add", "-A")
        self.git(root, "commit", "-qm", "init", "--allow-empty")
        return root

    def snapshot(self, root):
        return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*")
                if p.is_file() and ".git" not in p.relative_to(root).parts}

    def mem(self, cwd):
        result = self.sh(cwd, RULE)
        self.assertEqual(result.returncode, 0, result.stderr)
        return pathlib.Path(result.stdout.strip())

    def test_rule_picks_an_ordinary_brain_folder_in_the_active_worktree(self):
        top = {"MEMORY.md": "- [a](memory/a.md)\n", "memory/a.md": "# a\n"}
        plain = self.repo("plain", top)
        self.assertEqual(self.mem(plain), plain)

        empty = self.repo("empty", top)
        (empty / "brain").mkdir()  # before the first note
        self.assertEqual(self.mem(empty), empty / "brain")

        mixed = self.repo("mixed", {**top, "brain/MEMORY.md": "x\n", "brain/memory/b.md": "# b\n",
                                    "src/app.py": ""})
        self.assertEqual(self.mem(mixed), mixed / "brain")
        self.assertEqual(self.mem(mixed / "src"), mixed / "brain")

        gitlink = self.repo("gitlink", top)
        sha = self.git(gitlink, "rev-parse", "HEAD")
        self.git(gitlink, "update-index", "--add", "--cacheinfo", f"160000,{sha},brain")
        (gitlink / "brain").mkdir()  # an uninitialised submodule
        self.assertEqual(self.mem(gitlink), gitlink)

        nested = self.repo("nested", top)
        self.git(nested, "init", "-q", "brain")  # a checked-out submodule or other repo
        self.assertEqual(self.mem(nested), nested)

        link = self.repo("link", top)
        (self.tmp / "outside").mkdir()
        (link / "brain").symlink_to(self.tmp / "outside")
        self.assertEqual(self.mem(link), link)

        main = self.repo("main", top)
        worktree = self.tmp / "wt"
        self.git(main, "worktree", "add", "-q", str(worktree))
        (worktree / "brain").mkdir()
        self.assertEqual(self.mem(worktree), worktree / "brain")
        self.assertEqual(self.mem(main), main)

    def test_compact_acceptance_uses_the_same_rule(self):
        lines = lambda text: [line.strip() for line in text.splitlines()]
        rule = lines(RULE.replace('echo "$mem"\n', ""))
        accept = lines(ACCEPT)
        start = accept.index(rule[0])
        self.assertEqual(accept[start:start + len(rule)], rule)
        self.assertIn('cd "$mem"', ACCEPT)

    def accept(self, root, sha):
        script = (ACCEPT.replace("<source-sha>", sha).replace("<N>", "2").replace("<M>", "1"))
        return self.sh(root, script)

    def test_acceptance_swaps_only_the_selected_layout(self):
        index = "- [a](memory/a.md)\n- [b](memory/b.md)\n"
        pages = {"MEMORY.md": index, "memory/a.md": "# a\n", "memory/b.md": "# b\n"}
        sentinel = {"MEMORY.md": "top index\n", "memory/t.md": "# top\n", "MEMORY_ARCHIVE.md": "top\n"}
        emptied = ["memory/old"]  # archiving the last page leaves folders git does not track
        layouts = {
            "top": ("", {**pages, "MEMORY_ARCHIVE.md": "# Archive\n"}, []),
            "top, no pages or archive": ("", {"MEMORY.md": "### Legacy\n"}, []),
            "top, pages archived": ("", {"MEMORY.md": "", "MEMORY_ARCHIVE.md": "# Archive\n"}, emptied),
            "nested only": ("brain/", {f"brain/{k}": v for k, v in pages.items()}, []),
            "nested, pages archived": ("brain/", {"brain/MEMORY.md": ""}, emptied),
            "mixed": ("brain/", {**sentinel, **{f"brain/{k}": v for k, v in pages.items()}}, []),
        }
        changes = {
            "clean": None,
            "edited page": lambda r, m: (r / m / "MEMORY.md").write_text("edited\n"),
            "untracked page": lambda r, m: ((r / m / "memory").mkdir(exist_ok=True),
                                            (r / m / "memory/new.md").write_text("# new\n")),
            "committed page": lambda r, m: ((r / m / "memory").mkdir(exist_ok=True),
                                            (r / m / "memory/c.md").write_text("# c\n"),
                                            self.git(r, "add", "-A"),
                                            self.git(r, "commit", "-qm", "later")),
        }
        for name, (mem, files, folders) in layouts.items():
            for change, apply in changes.items():
                with self.subTest(layout=name, change=change):
                    root = self.repo(f"{name}-{change}".replace(" ", "_").replace(",", ""),
                                     {**files, "app.py": "x = 1\n"})
                    sha = self.git(root, "rev-parse", "HEAD")
                    for folder in folders:
                        (root / mem / folder).mkdir(parents=True)
                    if apply:
                        apply(root, mem)
                    proposal = {f"{mem}MEMORY.proposed.md": "- [a](memory/a.md)\n",
                                f"{mem}memory.proposed/a.md": "# a merged\n",
                                f"{mem}MEMORY_ARCHIVE.proposed.md": "# Archive\nb\n"}
                    for path, text in proposal.items():
                        (root / path).parent.mkdir(parents=True, exist_ok=True)
                        (root / path).write_text(text)
                    (root / "app.py").write_text("x = 2\n")
                    self.git(root, "add", "app.py")  # unrelated staged work
                    before, head = self.snapshot(root), self.git(root, "rev-parse", "HEAD")
                    result = self.accept(root, sha)
                    if apply:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn("re-run memory.compact", result.stdout)
                        self.assertEqual(self.snapshot(root), before)
                        self.assertEqual(self.git(root, "rev-parse", "HEAD"), head)
                        continue
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    expected = {k: v for k, v in before.items()
                                if not k.startswith(f"{mem}memory/") and k not in proposal}
                    expected.update({f"{mem}MEMORY.md": b"- [a](memory/a.md)\n",
                                     f"{mem}memory/a.md": b"# a merged\n",
                                     f"{mem}MEMORY_ARCHIVE.md": b"# Archive\nb\n"})
                    self.assertEqual(self.snapshot(root), expected)
                    link = re.search(r"\]\((.*?)\)", expected[f"{mem}MEMORY.md"].decode()).group(1)
                    self.assertTrue((root / mem / link).is_file())
                    committed = self.git(root, "show", "--name-only", "--format=", "HEAD").split()
                    self.assertTrue(committed and all(p.startswith(f"{mem}M") or p.startswith(f"{mem}memory/")
                                                      for p in committed), committed)
                    self.assertEqual(self.git(root, "status", "--porcelain"), "M  app.py")

    def test_acceptance_refuses_without_a_proposal_beside_the_index(self):
        root = self.repo("misplaced", {"brain/MEMORY.md": "x\n", "MEMORY.md": "top\n"})
        sha = self.git(root, "rev-parse", "HEAD")
        (root / "MEMORY.proposed.md").write_text("top proposal\n")  # written for the wrong layout
        (root / "memory.proposed").mkdir()
        before = self.snapshot(root)
        result = self.accept(root, sha)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no proposal in", result.stdout)
        self.assertEqual(self.snapshot(root), before)

    def test_ingest_lessons_go_through_remember(self):
        self.assertIn("`brain ingest` reads memory and writes research to `hq-brain`", REMEMBER)
        self.assertIn("run this skill in the repo the ingest was called\nfrom", REMEMBER)


if __name__ == "__main__":
    unittest.main()
