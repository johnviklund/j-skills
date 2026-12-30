# jflow build

The **builder** handles [build](#build), [handoff](#build-and-fix-handoff), [live steps](#live-steps),
[fix](#fix), [check cap](#check-cap) and [learnings](#learnings) in one session.
[Issue and pull request mode](#issue-and-pull-request-mode) changes where you record them.

## Build

Start with [restricted.md](restricted.md): private lessons to recall, if any.
Read `spec.md` and `AGENTS.md`, then the code. When the config has `knowledge` (`command`,
optional `person` and `budgets`), run `jflow.py recall <slug> --step build --query "<what the change
touches>"`: up to 1,500 tokens of lessons and memory pages, never research. Plan in your head, not in a file. Go straight to the
work, except for an **Ask first** item: write your approach in about ten lines under `## Approach`
in `notes.md`, commit only that, and stop. `next` waits for a `Yes: approach` line, then sends
`build` back to this session.

Every added line serves a goal or a Proof row. Check proves the change once; tests keep it proved.
Write one test for each Proof row that can run without the live surface, as one table of cases when
rows share a shape, and one for each bug you fix. A further test needs a failure no other test would
catch, named in `notes.md`. Commit as you go on the current branch.

`spec.md` is the answer key and stays as it is. If a goal or row is wrong or cannot be met, stop and
tell the human: only `jflow spec` changes it.

Write `notes.md` as you decide: a few lines on each judgement call a reader would question, and on
anything you leave open.

Before each commit, run the fast static checks `AGENTS.md` lists, such as lint and typecheck, and
fix what they report. When `AGENTS.md` lists none, skip this step. Slow or full suites wait for
`jflow done`. Never silence a rule, weaken its severity or launder a type with an unsafe cast to make
a check pass. Any rule you still disable or weaken needs both an inline justification and a note
in `notes.md`.

Run each Proof row you can yourself, and the tests near the change. Then read your whole diff once
more as someone who wants it shorter, and delete what no goal or row needs: a branch for a state
nothing creates, a helper with one caller, a test that fails only when another one does. Measured
2026-11-05: 9 of one run's 23 new tests caught no planted bug the others missed.

With a `Gate:` in the spec, stop short of the gate: the checker needs the state that step removes,
and a bug found before it still has a way back. Rows of Kind `live` wait.

## Build and fix handoff

Commit changes before recording build or fix. Check cumulative net test growth from the spec's
`Base` to `HEAD` against the repo budget. Use its counting rules and checker when available.
An overrun blocks handoff even if the checker only warns and exits 0.

To get under budget, share fixtures, parameterize cases and remove duplicate coverage. Keep
regression tests readable and effective. Commit and recheck after test edits. For an exception,
verify the repo's required approval covers this diff and cite it in the notes. Describing an
exception does not grant it.

Pass `--test-budget NET LIMIT` to `record` with measured growth and the approved limit for this diff.
Without a budget, omit the flag and report code and test lines added at build.
Print the closing card only after `record` succeeds, the rows still pass and the tree is clean.

## Live steps

`jflow.py next` sends you here once a check has left only WAITING rows and, with a `Gate:`, the
human has added `Yes: gate` to `notes.md`. Run the steps from the gate on, each **Ask first** item
with the human's yes. Add `Live done: <date>` and, for each `live` row, the redacted output,
transcript or human confirmation its Pass signal needs to `notes.md`, and record the step as `live`. Done when every step has run and that line is committed.
Print the closing card.

## Fix

Recall as in Build ([restricted.md](restricted.md)).
A receipt comes back with BROKEN rows or defects. With `knowledge` configured, first run
`jflow.py recall <slug> --step fix --query "<the defect in a few words>"`, same scope as build. Fix the cause, in one design when several
items share it. Then rerun the row or the failing input, and run the fast static checks as in
Build. Reporting a wrong finding is part of the job: when the input does not fail, answer with the
command and its output and leave the code as it is. For each defect you resolved, save its lesson
with `jflow.py learn <slug> --event fix --symptom S --cause C --fix F --ref check-N#D`: one line each,
what failed, why, and what fixed it. When a human correction resolved it, read
[restricted.md](restricted.md) first. Follow **Build and fix handoff** for `fix`.
Ignore the missing learning warning only for a wrong finding or a correction kept private there.

## Check cap

At a cap stop, treat `next --ask` as a draft. Read the full receipt, prior fixes and diff since
the check. Explain what still fails, who it affects and what acceptance would leave unfixed or
unverified, including late changes. Counts show history only. Stalled progress never justifies
accepting privacy, authorization, data loss or correctness failures.

Rerun `jflow.py next <slug> --ask --recommend LETTER "why"` with one choice and your reason.
Print that question and wait for the human.

- B. One more check when you can name a bounded fix for actionable defects or verify late changes.
- C. Step back when repeated failures call the approach into question. Agree a new plan or revisit the spec.
- A. Accept only when you can explain why the remaining risk is understood and acceptable.

## Learnings

Before saving a human correction, read [restricted.md](restricted.md): in a restricted repo it goes
to private memory and never into an event. Save a lesson the moment it is clear, not at the end:
`--event accepted` when the human accepts a defect, `--event correction` when the human corrects your approach or code, `--event inline` for
anything else worth keeping. Add `--scope cross-repo` when the lesson holds beyond this repo. A
clean run, with no check defect and no correction, needs no learning. Commit `run.jsonl` with the
step it belongs to.

## Issue and pull request mode

Nothing goes in `.jflow/`. First create branch `jflow/<issue>` from `Base` with an empty commit,
then run `jflow.py pr <slug> create --title T`: it pushes the branch and opens a draft pull request
with `Closes #<issue>` in its body.
Write each note, `## Approach`, `Yes:`, `Checks allowed:` or `Live done:` line to a temporary file
outside the repo and post it with `jflow.py note <slug> --file F`. `jflow.py learn` posts its own
record comment: on the pull request, or on the issue before one exists. Accepted lines go through
`record <slug> accept --file F`; other records post themselves. `jflow.py show <slug>` prints the
receipts. Later pushes wait for done. If the repo opts into
`confirm_public_writes`, ask the human before each public GitHub write and pass `--confirmed`.
Never run `gh` or `git push` yourself: under `JFLOW_GH_LOCAL=1` these commands queue, and
[github.md](github.md) says how.
