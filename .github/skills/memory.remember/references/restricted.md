# Restricted repos

One owner can restrict a clone. Its lessons then stay in `jskills-private/` under the common Git
directory. Every worktree shares that folder, Git never tracks it, and no other skill reads it.
In the commands below, `private_memory.py` means `python3 <this skill's folder>/scripts/private_memory.py`.
Run them inside the repo, or put `--repo DIR` before the command.

Every command stops with a non-zero exit when the policy or the store is missing, broken, readable by
others, half set up, inside a worktree where Git could track it, inside another repo's linked worktree, or
below a broken worktree link. There is no second place to save. Tell the owner the printed error, keep the
lesson out of every file, and run the command again after the repair.

## Remember

Save each durable lesson, including each human correction, with `capture`. Then stop.

```sh
private_memory.py capture <<'LESSON'
{"lesson": "<the claim in one line>", "evidence": "<run slug, #N or sha>",
 "applies": "<when it matters>", "cause": "<why it happens>", "fix": "<what to do>"}
LESSON
```

- `applies` and `cause` are optional. The same lesson with the same evidence counts once, and new
  evidence is added to it. Run `private_memory.py list` first and reuse the exact `lesson` line of a
  match. A changed `fix` becomes a new pending version, and the active version stays in use. An earlier
  `fix` that comes back with new evidence is a new pending version too.
- `capture` also notes the folder and tracked file names of the worktree you save from. Only the checks
  on a proposal read them, and no command prints them.
- Save where a secret lives, never its value.
- Write nothing else: no memory page, `AGENTS.md`, `README.md`, `DESIGN.md`, `TODO.md`, skill,
  `SKILL-IMPACT.md` row, `[routed → ...]` mark, issue, comment or skill-edit prompt.
- Tell the user only how many lessons you saved, and that `list` shows them.

`private_memory.py recall` prints the lessons the owner made active. Use them in this repo, and copy
nothing from them into a tracked file, commit, issue or pull request.

## Compact

1. Run `private_memory.py list` and look for lessons that teach the same thing in different words.
2. Run `private_memory.py compact`, with `--same ID ID` for each such pair. Exact repeats merge on
   their own. Two lessons merge only when the fixes of one are the first fixes of the other, in the same
   order, and they have no different active versions. They also stay apart when one ends before the
   other's active version, because its latest edit would then be filed as replaced. Every version keeps
   its place and gets the evidence of both. Other pairs stay as they are, and `compact` prints how many.
3. Tell the user only the counts it printed.

## Propose for wider use

Only when the user asks to share a lesson. Activation gives no right to share.

1. Write the reusable idea from scratch, without names, paths, data or run details of this repo. Then
   stage it. `NAME` is lowercase letters, digits and hyphens:

   ```sh
   private_memory.py stage --lesson ID --name NAME <<'TEXT'
   <the whole proposal, in Markdown>
   TEXT
   ```

   It refuses text or a file name that holds a private term, a name or path of this repo, or a secret,
   and says which kind without repeating it. `memory-proposals/` and `.proposal.md` count as part of the
   file name, so a private term found in those words refuses every name. It holds one draft, so staging again replaces the last one.
2. Ask the owner to run `private_memory.py review` in their own terminal. Give them the full path of
   the script. Do not run it for them.
3. Stop there. The review writes one file, `memory-proposals/NAME.proposal.md`, in the one permitted
   clone. Nothing reads it as a skill. Do not edit a skill, add a `SKILL-IMPACT.md` row, commit, push,
   install or write a prompt for it.

## For the owner

**Restrict a clone.** Run this once, in any worktree:

```sh
private_memory.py enroll <<'POLICY'
{"v": 1, "private_terms": ["Acme", "Project Falcon"],
 "target": {"checkout": "/absolute/path/to/shared-clone", "origin": "https://github.com/you/skills"}}
POLICY
```

- `private_terms` lists words that must never leave. The checks also look for the names and paths of
  this repo, its worktrees and its remotes, for the paths of tracked files and folders that the
  shared clone lacks, and for common secret formats. Every worktree counts, also one that is gone, if a
  lesson was saved from it. They match text, not meaning, so read the preview.
  List a one-word top folder, a nested file's bare name or a private host yourself when it must not leave.
- The name of a worktree or its folder is not refused when it is only digits, because issue numbers look the
  same. List a sensitive number in `private_terms`. Terms of up to three characters match only as a whole
  word, and longer ones also inside a longer word or number.
- `target` is the one clone a proposal may go to. `origin` must equal its `remote.origin.url`. Use
  `null` to allow none.
- To change the policy, edit `jskills-private/policy.json`. The next command in any worktree follows it.
- The restriction covers this clone and its worktrees. Enroll a fresh clone again.

**Allow local reuse.** `private_memory.py activate ID VERSION` shows that version and asks for a code.

**Publish.** `private_memory.py review` shows the exact text, file name, lesson version, checkout, branch
and origin, and asks for a code. Then it checks everything again before it writes. "Review again" means that
the policy, a lesson, a worktree or the tracked files of either clone changed meanwhile. The last check comes
after all slow work, right before the write. It reads only the marker, `policy.json`, and the shared clone's
folder, Git directory, origin and branch. A change in the instant between that check and the write is not
seen, and the file then lands in the folder you previewed. A rejected, cancelled or interrupted review leaves
nothing to reuse: the next one starts from a new preview. The shared clone must be on the same filesystem as
this one.

**Repair.** "The Git directory lies in a worktree" means that an ordinary Git command could add or delete
the store. Move the Git directory out of that worktree. "The Git directory lies in a linked worktree of
another repo" means that removing that worktree would delete the store. It happens to a clone inside such a
worktree, and to a submodule that was set up there. Restrict a clone outside it, or the submodule in the main
checkout. When lessons are already in the store, copy `jskills-private/` out before you remove that worktree.
"The enclosing worktree link is broken" means that a folder above the Git directory has a `.git` file or link
that leads to no usable Git directory, or is a linked worktree's private Git folder with a file missing. Nobody
can then tell whether Git may remove that folder. Repair the link first, often with `git worktree repair <path>`
in that worktree's main checkout, and do not prune or remove a worktree before that. The refusal changes nothing
that is already saved: in a safe place the lessons load again after the repair. The check looks at the
surroundings when a command runs, so it cannot see an enclosing worktree whose `.git` file was removed
altogether, or a clone that is moved into a worktree later until the next command.
"The restriction marker is missing" with a store in place means that enrolling stopped halfway, or that the
config changed. If the store is sound, run
`git config --local jskills.restrictedMemory true`. To end the restriction, move `jskills-private/`
out of the Git directory, then run `git config --local --unset-all jskills.restrictedMemory`.
