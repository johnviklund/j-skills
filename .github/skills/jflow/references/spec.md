# jflow spec

The spec says **what** and **how we will know**. The builder decides how. Keep a line only if the
human would object to the builder choosing differently.

## 1. Ground

Read `AGENTS.md`, `PRODUCT.md`, `DESIGN.md`, the code near the change, and the issue the human
names or else the roadmap item with this slug. Look for `.agents/skills/verify-*/`. Look up every
fact the repo or a run can answer; leave the human only decisions.

When the config has `knowledge` (`command`, optional `person` and `budgets`), run `jflow.py recall <slug> --step spec --query "<the problem in a
few words>"` before the first question. It prints the person's preferences first, then lessons,
memory pages and research, within 4,000 tokens; `--person H` names whose preferences, else
`knowledge.person`, else the issue's first assignee in GitHub mode. A preference or lesson it
prints answers a question you would otherwise ask. Commit `run.jsonl` with the spec.

## 2. Grill the what

Ask in rounds: every question whose prerequisites are settled, numbered, each with your
recommended answer worded so "yes" accepts it. Then wait. Ask the why first: who has the problem,
what they see, the evidence, why now. Then what good looks like, what must stay, what is out of
scope, and which `PRODUCT.md` outcome it serves. A roadmap item's fields answer their own
questions: never reopen them. Open instead on the card's weakest field: a missing one, `Confidence:
Low`, or a `Grounded in` with only secondary sources. Then go on to its `Open for spec`. When
`PRODUCT.md` has a line on whether human help or system help weighs more, read it and let it
settle trade-offs between the two. Once the why is settled, pick the fix:
its ideas (or old `Options`), yours and "do nothing", with limits such as a cutoff.

Paths, functions, libraries and test layout belong to the builder unless they are a real
constraint. Ask about a how only when it is costly to undo: a schema, a public contract, a data
migration, a new dependency, deleted data. Those go in **Ask first**. When a change scans or parses
code or text, state its fidelity limit in `Non-goals`, such as line-level diff matching rather than
a full language parser.

Stop when you can predict the human's next three answers. If several rounds pass and you still
cannot, say what is missing. A very long grill means the scope is too big: propose a split.

## 3. Draft the Proof table

Keep the table to about ten rows: one for each goal, plus the failures most likely to hurt a user,
such as losing data, showing wrong data as correct, or a break partway through. From a roadmap
item, row 1's Claim is its `Solved when`, word for word. Rows say what to observe, not how the code
does it, because every row costs a proof on every check. `jflow done` runs the repo's build, test
and lint commands, so leave them out. Each row must be able to fail, by one of:

- a script, test or query with a pass or fail result;
- a flow driven with the repo's `verify-*` skill, ending in a state someone can observe;
- a measurement with a threshold.

Prefer existing checks. Group related inputs under the outcome they prove. When one run
can prove several rows, name it once and refer to it from each row with its own pass signal.
Keep one-off investigations in the proof driver. A row requires evidence and can reuse
existing regression coverage.

A row that grades a model's judgement runs on a fixed labelled case set the builder can run
free. A `keep` row needs no paid call and no approval, and reads its values at check time.

Read the claim where the user meets it. A fully mocked test proves no goal. **Human checks** hold
what only a person can judge or do: taste, UI/UX, a trial with an outside tool, or a doc that needs
their approval. Keep shell commands and post-merge repo chores out of Human checks; if an agent must
run them after merge for this change, write an `After merge, tell an agent:` line instead. Never
chain into starting the next roadmap issue there. They never count as proof.
Prefer a stronger answer key when one exists: the old system or saved good output beats a fresh
description.

A row about a conclusion, such as a cause in a report, names the numbers that would disprove it:
"written down" proves only that a file exists. Measured 2026-11-06: one such row passed while a
fresh run contradicted its claim.

**Live steps.** When the change writes to real data or spends real money, find the **gate**: the
first live step that cannot be undone, or that removes a row's starting state. Name it under
Constraints. Everything before the gate gets checked first, because after it a bug has no way
back. Any row whose Check sends a paid call, triggers the gate, or depends on gated output (including UI flows hitting a gated endpoint) gets Kind `live` unless checked against a local stub; every other row must be provable before the gate. Measured 2026-11-06: a check run
after the live steps could not prove a guard, because the gap it refuses no longer existed.

When a row needs a surface the agent cannot drive, say what is missing. A repo with a user surface
and no `verify-*` skill gets `verify.create` first.

## 4. Run the table on the base commit

Run every row at `HEAD` before anything is built, and record `Base`:

- a `new` or `live` row must be `red`. One that passes proves nothing, so rewrite it.
- a `keep` row guards behaviour that exists today, and must be `green`.

A surface that does not exist yet counts as `red`. Keep any throwaway files out of the commit.

## 5. Play it back and write

Show the human the spec in chat and wait for an explicit yes. Then write `spec.md`, about one page,
from this exact template, and commit it. Done when
the spec is committed with `Status: ready`, and every row has a `Base` result.

```markdown
# <slug>
Status: ready
Base: <sha>
Serves: <the ### outcome in PRODUCT.md | none>

## Problem
<who meets it, what they see, the evidence>

## Goals
1. <an outcome someone else could check>

## Non-goals
- <what an eager agent would otherwise do>

## Constraints
- Must not break: <…>
- Ask first: <… | nothing>
- Gate: <the first live step that cannot be undone or removes a row's starting state | none>

## Proof
| # | Claim | Surface | Check | Pass signal | Kind | Base |
|---|---|---|---|---|---|---|
| 1 | <goal it proves> | <page, CLI, API, row> | <command or flow> | <what is observed> | new | red |

## Human checks
- <what only the human can judge or do | none>
```

## Issue and pull request mode

The spec is an issue comment, never a file, and the issue body stays as it is. Write the spec to a
temporary file outside the repo and post it with `jflow.py record <slug> spec --file F ...`. For a
plain slug, this opens the issue `jflow: <slug>` first. On a public repo, show the human the post
and pass `--confirmed` only after their yes.
