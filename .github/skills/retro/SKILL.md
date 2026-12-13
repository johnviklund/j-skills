---
name: retro
description: >
  Retrospective on one coding session or a jflow run: finds where the agent lost time or built
  more than the work needed, and proposes the few environment fixes worth making (at most three),
  each with its measured cost and routed to the file or skill that owns it. Run only on an
  explicit "retro" or "/retro" message, optionally with a run slug or session id; never on casual
  mentions of retrospectives.
---

# retro

A **retrospective** improves the agent's **environment** — the files, checks and tools the next
session starts from — using one session as evidence. The code the session produced is evidence,
not the subject: the friction it hit and the overbuild it shipped are.

A retro returns **at most three fixes**, often fewer. Every proposed rule is one more line every
later agent reads, so a retro that proposes a fix for every friction point adds sediment instead
of removing waste. The human should be able to approve the whole list without weighing each item.

**Invocation:** `retro` (the current session) · `retro <slug>` (a `.jflow/<slug>/` run) · `retro #N`
or `retro <issue URL>` (a run in jflow's issue and pull request mode) · `retro <session id>`.

## Steps

1. **Load the writing guides.** Invoke the `agent-docs` skill: its vocabulary (context pointer,
   no-op, sprawl, cache, single source of truth) is how candidates are judged and worded. Invoke
   the `plain` skill too: the report to the human follows its Rules.

2. **Read the primary sources.** Done when every **friction point** is located with an evidence
   pointer (transcript turn, `file:line`, or sha) and a cost in minutes, tokens or review cycles:
   a retried or failed command, a search that took several tries, a re-read, an edit to the wrong
   file, a human correction, a deviation, a patch cycle, an overturned finding, a ticket or file
   later cut.
   - **Run record:** a jflow run's `run.jsonl`, one JSON line per step, is the first source and
     the only one for numbers. A `done` line after the last `spec` line carries a `summary`:
     sessions, checks, fix rounds, defects, accepted misses and `hours_spec_to_end`. Count
     `escaped` lines, which come after done, and read each seat's model from the `model` of its
     step lines. A run with no such `done` line is open, whether unfinished or specced again after
     done: ignore any older summary, count its `check` and `fix` lines and sum `defects`. When `hq` is on `PATH`, also
     run `hq scores` and compare the run with others; without `hq`, skip it, since it is optional.
   - **Run slug:** `.jflow/<slug>/` — `run.jsonl` as above, `spec.md` (Proof rows), `notes.md` (judgement calls, what
     was left open), `receipts/check-*.md` (each BROKEN row or defect cost a fix round; BLOCKED rows
     and Maybes show what a check could not reach); the slug's `WORKLOG.md` entry or the `jflow:`
     line in `notes.md`; then the transcripts for the run's dates and cwd.
   - **GitHub-mode run:** `#N`, an issue URL, or a slug in a clone with `git config jflow.mode
     github` keeps no `.jflow/` folder: its spec, notes, receipts and records are issue and pull
     request comments. Read them with `python3 <jflow skill>/scripts/jflow.py show <#N|URL|slug>`,
     which prints them read-only under the same file names, `run.jsonl` included, then read them
     as for a run slug.
   - **Transcripts:** the session store when the CLI offers one; otherwise
     `~/.copilot/session-state/<id>/events.jsonl`, `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`,
     `~/.claude/projects/<cwd-slug>/*.jsonl`. Grep large transcripts for tool errors and human
     turns before reading around them.
   - **Steering in force:** repo `AGENTS.md`/`CLAUDE.md` at the top of the current worktree, the
     active `<mem>/MEMORY.md` index, the global files (`~/.copilot/copilot-instructions.md`,
     `~/.codex/AGENTS.md`, `~/.claude/CLAUDE.md`), and the trialing rows of
     `checkup/SKILL-IMPACT.md`. Find `<mem>` with `memory.remember`'s *Where memory lives* rule:
     `brain/` at the top of the current git worktree when it is an ordinary folder, even if empty,
     otherwise the top of the worktree; skip a `brain/` that is a symlink, a nested repo, or a git
     submodule (initialized or uninitialized). Read only `<mem>/MEMORY.md` and `<mem>/memory/*.md`,
     leaving the other layout alone:

     ```sh
     (
       top=$(git rev-parse --show-toplevel) && mem=$top
       if [ -d "$top/brain" ] && [ ! -L "$top/brain" ] && [ ! -e "$top/brain/.git" ] \
         && [ -z "$(git -C "$top" ls-files -s -- brain | awk '$1 == 160000 && $4 == "brain"')" ]; then
         mem=$top/brain
       fi
       echo "$mem"
       cd "$mem" || exit 1
       [ -f MEMORY.md ] && cat MEMORY.md
       ls memory/*.md 2>/dev/null || true
     )
     ```

3. **Turn friction into candidates.** Done when every friction point is a candidate or marked
   expected (a deliberate failing-test run, a planned human gate). The *Categories* below are a
   lens for spotting causes, not a quota: name each root cause once, and merge friction points
   that share one. A human turn that redirected the work ("is this the simple solution?", "what
   goes in this file?") marks the costliest friction: the environment should have done that work.

4. **Apply the bar.** Done when every candidate is kept or dropped with a one-word reason. A kept
   candidate clears all five:
   - **Costly** — a number from the evidence: minutes, review cycles, tokens, human
     interventions, or records a check or trial needs and could not read. No number → `no cost`.
   - **Recurring** — its root cause, not the incident, was seen at least twice (this run, a memory
     page's occurrences in `<mem>/memory/`, `WORKLOG.md`, `SKILL-IMPACT.md`, an earlier retro), or a step every run
     takes causes it. A judgement slip with no earlier sign is a `one-off`: `memory.remember`
     promotes a judgement call to a skill at 3 occurrences, and a retro does not jump that ladder.
     Run `python3 <checkup skill folder>/scripts/corrections.py` from the repo, using Python 3 and git.
     A matching root cause under `repeats:` counts as "seen twice"; cite its key, never its redirect text, because transcripts are private.
   - **Decision-changing** — names which agent does what differently, at which step. A change
     that only adds reading is a `no-op`.
   - **Uncovered** — read the target file and `SKILL-IMPACT.md` first. A clear rule that exists
     and went unfollowed is an execution slip: when its trial is open, record the run as trial
     evidence for or against it; when the rule is buried or weakly worded, the fix is rewording or
     moving it, never a second copy. Otherwise `covered`.
   - **Smallest form** — deleting or rewording a line beats adding one; a check beats prose; a
     clause in an existing rule beats a new rule. State the net words the fix adds or removes.

   Keep the top three by cost × recurrence. Zero is a valid result: report "no fix worth making".
   When the repo is connected to an `hq` instance (*Shared lessons*), mark each kept lesson
   **repo-specific** or **cross-repo**.

5. **Present** the kept fixes as decisions, one numbered item each, then the
   rest, and stop for the answer. A jflow run's report opens with one line of numbers from
   `run.jsonl`, never estimated. A bare session with no `run.jsonl` has no run record: omit the
   line rather than guess. Exact layout:

   ```
   Run: <n> sessions · <n> checks · <n> fix rounds · <n> defects · <n> accepted · <n> escaped · <h> hours · build <model>, check <model>   (omit when there is no run.jsonl)

   **1. <the problem in one line>** <Category>.
   Cost: <number> · Seen: <count and where> · Evidence: <pointer>
   Lesson: <repo-specific → memory.remember | cross-repo → hq learn>   (only for a lesson in a connected repo)
   - ➡️ a) <the change> → <destination> (<±N words>). <why it wins>
   - b) <alternative>. <why weaker>

   **Trial evidence:** <SKILL-IMPACT row> — <for | against>: <one line>   (omit when none)
   **Dropped:** <finding> — <reason> · <finding> — <reason>
   **Housekeeping:** <one line, or omit>
   ```

6. **Route what was approved** through the owner in *Destinations*. Done when every approved
   item is written by its owner and the receipt lists each with where it landed: a local
   `<mem>/memory/` page path for `memory.remember`, a `wiki/lessons/` path in the `hq-brain` checkout
   for `hq learn`, or the error that stopped it.

## Categories

- **Overbuild** — the run built more than its Outcome needed: a ticket, abstraction or file
  that review or the human later cut, a helper with one caller, a wrapper that adds nothing,
  tests far over the ticket's Budget, a design the human had to ask to simplify. The fix is the
  rule or check that would have stopped it at spec or build; overbuild still in the code is a
  `Simplify:` follow-up naming what to delete: a `TODO.md` line, or a `todo` Backlog issue in GitHub
  mode (*Destinations*).
- **Navigation** — finding the right file took several searches, or a hidden dependency between
  files surprised the agent. Fix: a **navigation pointer** where the agent was when it needed it.
- **Guardrails** — the agent made a mistake a deterministic check would catch (lint, types, tests,
  a filesystem or import rule). Read the repo's own check commands and CI first. A repo with no
  guardrail (no pre-commit hook and no CI job running lint/typecheck/test) is itself a finding.
  Pick the rung by the *Repeats escalate to enforcement* ladder in `memory.remember` (structure,
  types, a check whose error names the fix, a test) and say why each higher rung does not work.
  The candidate names the past mistake (sha or transcript turn) the check must fail on.
- **Review rules** — the strict reviewer missed something, or flagged noise. Classify first: a
  **mechanical** violation (fixed pattern, banned API, import shape, file location) becomes a
  guardrail — review already treats lint-enforced issues as non-findings, so each check retires a
  class of findings for good. A **judgement call** (cross-file consistency, matching surrounding
  style) becomes a memory page the reviewer reaches.
- **Steering weight** — `AGENTS.md` (repo or global) or the `<mem>/MEMORY.md` index carries rules that
  belong in a check or a memory page, or has grown large enough that its rules get skimmed.
- **No-ops** — a steering line or skill rule that changed no behaviour this session, or cost time
  and saved none. The fix is deleting it; a retro that removes a line is the cheapest kind.
- **Tool economy** — an expensive call that a narrower one would have answered: whole-file reads
  of archives, other runs' folders or a whole `PRODUCT.md` (beyond what the step's reference
  asks for), verbose command output, a token-hungry custom tool, a slow command rerun on unchanged
  input.
- **Information access** — a crucial fact was out of the agent's reach: server logs, a read-only
  query against a third-party service, a doc behind auth.
- **Skill friction** — a skill's own contract caused the waste: a jflow step that forced a
  reroute, a clarify gate that missed, a budget that split a run, a memory rule that misrouted.

## Destinations

| Change | Owner | How |
|---|---|---|
| Lesson, judgement-call review rule, memory-page pointer | `memory.remember` | Hand it the approved items. A repeat bumps the page's occurrences. |
| Cross-repo lesson in a repo connected to an `hq` instance | `hq learn` | *Shared lessons* below. |
| Line added, moved or removed in repo `AGENTS.md` / `README.md` | `memory.remember` | Same routing; it owns canonical-doc edits. |
| Guardrail (new or rewired check) | `jflow` | If the target repo uses GitHub mode (or has `.github/workflows/board.yml`), file an open GitHub issue (Backlog) labelled `todo` with the rung, check, and `<sha>` it must fail on; otherwise add a `TODO.md` line `Guardrail: <rung> — <the check> · must fail on <sha>`. A matching memory page gets `Enforced by: pending — <issue URL or line>` via `memory.remember`. |
| Overbuild still in the code | `jflow` | Same rule: file a GitHub issue (Backlog) labelled `todo` on GitHub-mode/board repos, or a `TODO.md` line `Simplify: <what to delete or inline> · <evidence>` in file mode — behaviour unchanged, tests unchanged. |
| Checker missed a P0/P1 | `evals` | Show the human the miss and its sha; with their yes, add it to the exam set as a `missed` case. |
| Skill change | `memory.remember` | Applied in its own commit, logged in `SKILL-IMPACT.md`, trialed. On a machine with no push-able `j-skills` clone it comes back as a skill-edit prompt for the human (`memory.remember` *Scope*); the receipt carries the prompt. |
| Trial evidence | `memory.remember` | Append the run and its for/against line to the trialing `SKILL-IMPACT.md` row. |
| Global steering file edit | the human | Show the exact diff; global files sit outside every repo. |
| Workspace hygiene noticed in passing | `checkup` | Name it and recommend `checkup <scope>`. |

## Shared lessons

A **cross-repo** lesson holds in any repo: a tool quirk, an agent habit, CI behaviour. A
**repo-specific** lesson names this repo's files, commands or rules, and stays with
`memory.remember`. Ask only when the repo is connected: `hq` is on `PATH` and `hq instance` exits 0
in the repo. When `hq` is not on `PATH` or `hq instance` fails, the repo is not connected: every
lesson goes to `memory.remember` as before, and the receipt names no error.

For each approved cross-repo lesson, with `<root>` the path `hq instance` printed:

1. Run `hq --root <root> learn search <keywords>` with two or three words from the lesson.
2. Read each result's file. A lesson with the same cause and fix is a repeat: run
   `hq --root <root> learn confirm <file> --source <ref>` rather than adding a duplicate file.
   A similar title is not enough.
3. Otherwise run `hq --root <root> learn new --title "<the problem>" --symptom ... --cause ...
   --fix ... --source <ref> --by agent:retro`. `<ref>` is the run's issue or pull request URL, or
   a `<project>:<path>` reference such as `j-skills:.jflow/<slug>/notes.md`. When `learn new`
   stops with "likely duplicate of <file>", read that file as in step 2: confirm it when it is a
   repeat, or run the same `learn new` again with `--force` when its cause or fix differs.

`hq learn` writes `wiki/lessons/`, `wiki/index.md` and `wiki/log.md` in the instance's `hq-brain`
checkout. Leave those files uncommitted on the branch they are on: do not switch branches, commit,
push or open a pull request there. The receipt lists each lesson's path. When `hq learn` fails,
put the command and its error in the receipt and keep the lesson text there, so the human can
route it.

## Reference

**Context pressure.** The implementer carries the most: it explores, writes and debugs. The
reviewer receives a diff and carries the least. So a standard is enforced where pressure is
lowest — a guardrail first, a review-reachable memory page second — and `AGENTS.md`, read by
every agent every turn, holds navigation pointers and true invariants.

**Where candidates land:**

- `AGENTS.md` / `CLAUDE.md` — always loaded; every line is paid for on every turn.
- `<mem>/MEMORY.md` — the index in the active memory folder, one line per page, read every phase.
- `<mem>/memory/<slug>.md` — one pattern per page; its `Applies when` line is the context pointer that
  decides when an agent opens it, so word it on the situation, not the topic.
- Skills — a description is always-loaded context; growth goes into a reference file the skill
  points at.
- Docs (`PRODUCT.md`, `DESIGN.md`, `docs/`) — reference reached through a pointer; extend an
  existing doc before proposing a new one.
