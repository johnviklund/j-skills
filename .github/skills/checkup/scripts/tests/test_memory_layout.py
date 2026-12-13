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
CHECKUP = (SKILLS / "checkup/references/memory.md").read_text()
CHECKUP_DOCS = (SKILLS / "checkup/references/docs.md").read_text()
RETRO = (SKILLS / "retro/SKILL.md").read_text()
UNDERSTAND = (SKILLS / "understand/SKILL.md").read_text()


def block(text, after):
    """The first sh block after the heading or phrase `after`, dedented."""
    match = re.search(r"```sh\n(.*?)\n\s*```", text[text.index(after):], re.S)
    return textwrap.dedent(match.group(1)) + "\n"


RULE = block(REMEMBER, "## Where memory lives")
ACCEPT = block(COMPACT, "accept as one guarded sequence")
CHECKUP_SCAN = block(CHECKUP, "### 2. Memory hygiene")
RETRO_READ = block(RETRO, "**Steering in force:**")
UNDERSTAND_READ = block(UNDERSTAND, "**Area:**")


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

    def make_layout(self, prefix, slug, applies, occurrences=2, enforced="judgement",
                    extra_page=None, proposed=None):
        index_lines = [f"- [{slug}](memory/{slug}.md) — {applies}\n"]
        files = {
            f"{prefix}memory/{slug}.md": (
                f"# {slug}\nApplies when: {applies}\nOccurrences: {occurrences}\n"
                f"Enforced by: {enforced}\n"
            )
        }
        if extra_page:
            extra_slug, extra_applies = extra_page
            index_lines.append(f"- [{extra_slug}](memory/{extra_slug}.md) — {extra_applies}\n")
            files[f"{prefix}memory/{extra_slug}.md"] = f"# {extra_slug}\nApplies when: {extra_applies}\n"
        files[f"{prefix}MEMORY.md"] = "".join(index_lines)
        if proposed:
            files[f"{prefix}{proposed}"] = "proposed\n"
        return files

    def check_readers(self, cwd, expected_mem, expected_count, checkup_has, retro_has,
                      understand_has, forbidden):
        index_file = expected_mem / "MEMORY.md"
        for name, script, must_have in (
            ("checkup", CHECKUP_SCAN, checkup_has),
            ("retro", RETRO_READ, retro_has),
            ("understand", UNDERSTAND_READ, understand_has),
        ):
            with self.subTest(reader=name):
                result = self.sh(cwd, script)
                self.assertEqual(result.returncode, 0, result.stderr)
                lines = result.stdout.splitlines()
                self.assertEqual(pathlib.Path(lines[0]), expected_mem)
                if name == "checkup":
                    if index_file.is_file():
                        data = index_file.read_bytes()
                        wc = lines[1].split()
                        self.assertEqual((int(wc[0]), int(wc[1]), wc[2]),
                                         (data.count(b"\n"), len(data), "MEMORY.md"))
                        count_line = lines[2]
                    else:
                        self.assertNotIn("MEMORY.md", result.stdout)
                        count_line = lines[1]
                    self.assertEqual(int(count_line.strip()), expected_count)
                for token in must_have:
                    self.assertIn(token, result.stdout)
                for token in forbidden:
                    self.assertNotIn(token, result.stdout)

    def test_readers_follow_memory_layout_rule(self):
        rule = [line.strip() for line in RULE.splitlines()]
        for name, script in (("checkup", CHECKUP_SCAN), ("retro", RETRO_READ),
                             ("understand", UNDERSTAND_READ)):
            lines = [line.strip() for line in script.splitlines()]
            start = lines.index(rule[0])
            self.assertEqual(lines[start:start + len(rule)], rule, name)
            self.assertIn('cd "$mem"', script, name)
        self.assertIn("`MEMORY.md` and\n  `MEMORY_ARCHIVE.md` exist in `<mem>`", CHECKUP_DOCS)

        root_files = self.make_layout("", "root-a", "root alpha", occurrences=2, enforced="judgement",
                                      extra_page=("root-b", "root beta"), proposed="MEMORY.proposed.md")
        brain_files = self.make_layout("brain/", "brain-one", "brain only", occurrences=3,
                                       enforced="pytest", proposed="MEMORY_ARCHIVE.proposed.md")

        legacy = self.repo("readers-legacy", root_files)
        self.check_readers(
            legacy, legacy, 2,
            checkup_has=["memory/root-b.md", "memory/root-a.md:Occurrences: 2",
                         "memory/root-a.md:Enforced by: judgement", "MEMORY.proposed.md"],
            retro_has=["root-a", "memory/root-a.md", "memory/root-b.md"],
            understand_has=["root-a", "memory/root-a.md:Applies when: root alpha",
                            "memory/root-b.md:Applies when: root beta"],
            forbidden=["brain-one", "brain only"],
        )

        mixed = self.repo("readers-mixed", {**root_files, **brain_files})
        self.check_readers(
            mixed, mixed / "brain", 1,
            checkup_has=["memory/brain-one.md:Occurrences: 3",
                         "memory/brain-one.md:Enforced by: pytest", "MEMORY_ARCHIVE.proposed.md"],
            retro_has=["brain-one", "memory/brain-one.md"],
            understand_has=["brain-one", "memory/brain-one.md:Applies when: brain only"],
            forbidden=["root-a", "root-b", "root alpha", "MEMORY.proposed.md"],
        )

        empty = self.repo("readers-empty-brain", root_files)
        (empty / "brain").mkdir()
        self.check_readers(
            empty, empty / "brain", 0,
            checkup_has=[], retro_has=[], understand_has=[],
            forbidden=["root-a", "root-b", "root alpha", "MEMORY.proposed.md"],
        )

    def write_files(self, root, files):
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text)

    def test_readers_stay_in_worktree_and_skip_foreign_brains(self):
        main_files = {
            **self.make_layout("", "main-root", "main root", occurrences=2),
            **self.make_layout("brain/", "main-brain", "main brain", occurrences=3),
            "src/app.py": "x = 1\n",
        }
        main = self.repo("wt-main", main_files)
        sub_repo = self.repo("foreign-sub", self.make_layout("", "foreign-sub", "foreign sub", occurrences=4))
        outside = self.tmp / "foreign-outside"
        self.write_files(outside, self.make_layout("", "foreign-link", "foreign link", occurrences=4))

        def new_worktree(name, with_wt_brain=False):
            wt = self.tmp / f"wt-{name}"
            self.git(main, "worktree", "add", "-q", "-b", f"branch-{name}", str(wt))
            self.git(wt, "rm", "-rq", "MEMORY.md", "memory", "brain")
            wt_files = self.make_layout("", "wt-root-a", "wt root alpha", occurrences=2,
                                        extra_page=("wt-root-b", "wt root beta"))
            if with_wt_brain:
                wt_files.update(self.make_layout("brain/", "wt-brain", "wt brain only", occurrences=5))
            self.write_files(wt, wt_files)
            self.git(wt, "add", "-A")
            self.git(wt, "commit", "-qm", name)
            return wt

        wt_brain = new_worktree("ordinary-brain", with_wt_brain=True)
        self.check_readers(
            wt_brain / "src", wt_brain / "brain", 1,
            checkup_has=["memory/wt-brain.md:Occurrences: 5"],
            retro_has=["wt-brain", "memory/wt-brain.md"],
            understand_has=["wt-brain", "memory/wt-brain.md:Applies when: wt brain only"],
            forbidden=["wt-root", "main-root", "main-brain"],
        )

        wt_legacy = new_worktree("legacy")
        self.check_readers(
            wt_legacy / "src", wt_legacy, 2,
            checkup_has=["memory/wt-root-a.md:Occurrences: 2", "memory/wt-root-b.md"],
            retro_has=["wt-root-a", "memory/wt-root-a.md", "memory/wt-root-b.md"],
            understand_has=["wt-root-a", "memory/wt-root-a.md:Applies when: wt root alpha"],
            forbidden=["main-root", "main-brain"],
        )

        wt_empty = new_worktree("empty-brain")
        (wt_empty / "brain").mkdir()
        self.check_readers(
            wt_empty / "src", wt_empty / "brain", 0,
            checkup_has=[], retro_has=[], understand_has=[],
            forbidden=["wt-root", "main-root", "main-brain"],
        )

        foreign_cases = [
            ("initialized-submodule", lambda wt: (
                self.git(wt, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub_repo), "brain"),
                self.git(wt, "commit", "-qm", "add submodule"),
            ), lambda wt: (wt / "brain/.git").is_file() and (wt / "brain/MEMORY.md").is_file()),
            ("uninitialized-submodule", lambda wt: (
                self.git(wt, "update-index", "--add", "--cacheinfo",
                         f"160000,{self.git(sub_repo, 'rev-parse', 'HEAD')},brain"),
                self.git(wt, "commit", "-qm", "add gitlink"),
                (wt / "brain").mkdir(),
            ), lambda wt: (wt / "brain").is_dir() and not (wt / "brain/.git").exists()),
            ("nested-repo", lambda wt: (
                self.git(wt, "init", "-q", "brain"),
                self.write_files(wt / "brain",
                                 self.make_layout("", "foreign-nested", "foreign nested", occurrences=4)),
            ), lambda wt: (wt / "brain/.git").is_dir() and (wt / "brain/MEMORY.md").is_file()),
            ("symlink", lambda wt: (wt / "brain").symlink_to(outside),
             lambda wt: (wt / "brain").is_symlink() and (wt / "brain/MEMORY.md").is_file()),
        ]
        for label, attach, ready in foreign_cases:
            with self.subTest(foreign=label):
                wt = new_worktree(label)
                attach(wt)
                self.assertTrue(ready(wt))
                self.check_readers(
                    wt / "src", wt, 2,
                    checkup_has=["memory/wt-root-a.md:Occurrences: 2", "memory/wt-root-b.md"],
                    retro_has=["wt-root-a", "memory/wt-root-a.md", "memory/wt-root-b.md"],
                    understand_has=["wt-root-a", "memory/wt-root-a.md:Applies when: wt root alpha"],
                    forbidden=["foreign-", "main-root", "main-brain"],
                )


if __name__ == "__main__":
    unittest.main()
