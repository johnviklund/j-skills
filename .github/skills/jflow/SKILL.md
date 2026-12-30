---
name: jflow
description: >
  Short path for shipping a code change: one session writes a spec with a Proof table of what a
  pass looks like, one session builds it, and a fresh session proves it on the real app and attacks
  what the table never asked. Commands: spec, build, check, done; bare "jflow SLUG" says what is
  next. Run only on an explicit "jflow COMMAND SLUG" or "/jflow COMMAND SLUG" message; never on
  casual mentions of specs, builds, proof or review.
---

# jflow

Everything the human reads follows the Rules of the `plain` skill: invoke it once before the first
message. A question carries one decision, lettered options and a ➡️ recommended option first.

## Steps and seats

`jflow spec|build|check|done <slug>` each has a reference: [spec](references/spec.md),
[build](references/build.md), [check](references/check.md), [done](references/done.md).

Run `python3 <skill>/scripts/jflow.py seat <step>`, where `<skill>` is this skill's folder, and
copy its assignment into each card.
[flow.json](flow.json) lists steps; [config.json](config.json) holds defaults.
Use only named fallbacks; null means stop.

**Config.** Merge defaults, `.jflow/config.json`, then `--config FILE` or `$JFLOW_CONFIG`,
seat by seat. The flag replaces the env file. Files have `"schema_version": 1`, `"seats"`
keyed by step, and optionally `knowledge`, null for off: `{"command": [...], "person": P,
"budgets": {"<step>": N}}`. Spec, build, check and fix run it first via `jflow.py recall`.
Overrides supply `model`, `vendor`, `effort` and `fallback`, null or a complete
seat. Fix, live and accept inherit build.

**Independence.** Top-level `different_vendors` defaults true; matching build/check vendors
select `other_vendor`, a complete seat on another vendor. False disables it.
A wrong-vendor session says so in its first line and notes, then continues.
`seat`, `next` and its check card take `--builder-vendor V`.

**Locked rules.** Seats print fixed `rules`; config may repeat them as true.
`public_paid_needs_human` gates public/paid actions on the human; `checker_read_only`
forbids product edits by checkers; `no_secrets` rejects key-like
config and arguments without echoing them.

"Changed" always means code: `.jflow/` files, a receipt's commit included, do not count.

Read the one reference for the command before opening anything in `.jflow/`, because check
starts blind to part of that folder. Its completion criterion ends the step.

Every Proof row needs evidence. Reuse tests across rows and fixes. Keep a new case only
when it catches a distinct failure. Report cumulative test growth and focused runtime at
[build and fix handoff](references/build.md#build-and-fix-handoff) when tests change.

## The run: `.jflow/<slug>/`

Tracked in git, except in [issue and pull request mode](references/github.md): each step's last section.

```text
.jflow/<slug>/
  spec.md             spec and Proof table
  notes.md            builder judgement calls and open notes
  drive.py            checker driver, reused across checks, deleted at done
  receipts/check-N.md one per check, from 1
  run.jsonl           step records written by scripts/jflow.py
```

Commit only these files; raw output goes to a temp folder.

`spec.md` is the answer key. Only `jflow spec`, with the human's confirmation, changes it, and
every row then runs again.

**Accepted.** When the human accepts a missed bar, unproved row or defect explicitly,
the builder adds a line under `## Accepted` at the end of `spec.md` in its own
commit `jflow accept <slug>`; no row reruns and the bar stays as written. Accepted defects stay
there. `jflow.py escaped <slug> "<line>"` logs a post-done bug to `run.jsonl`, and the builder's
`jflow.py learn` a lesson as it happens; commit them.

```markdown
## Accepted
- Row 3 · 254 of 300 against a bar of 255 · "<the human's words>" · <date> · <sha it applies to>
- Defect 2 · <the miss> · "<the human's words>" · <date> · <sha it applies to>
```

`next` closes an item whose line names the sha of the newest or source check for a carried verdict,
committed in or after that check's receipt; a defect carried unchanged across two checks stops for
the human.

## The next step

`python3 <skill>/scripts/jflow.py next <slug>` reads the run and git and prints the closing
card (or bare `jflow <slug>`); `--json` prints its fields. A human stop has `role: "human"` and a `blocker`.

**Check cap.** Allow three checks, excluding BLOCKED or WAITING reruns. The last
`Checks allowed: N` in `notes.md` sets the limit. At the cap the builder follows
[Build's check cap](references/build.md#check-cap) before showing the question.

**Wait points.** `next` also stops at four points, each cleared by a line in
`notes.md`: `Yes: approach` for an **Ask first** approach, `Yes: gate` before the `Gate:`,
`Yes: done` before done when there are Human checks or Maybes, and `Yes: edits` for the
`## Proposed edits` an unattended done left. `--json` names it in `wait_point`. PR mode keeps only the first two. The session the human answered commits
`Yes: <point> · "<the human's words>" · <date>`. A line that starts with `Yes: <point>` clears
only that point. A mid-run `jflow spec` resets the check cap and voids earlier `## Proposed edits` and `Yes:` lines.

**Decisions happen in the builder session.** Other sessions send the human there with
`jflow <slug>`. Wait for an explicit reply. Match the displayed letter, regardless of order.
Commit the chosen `Yes:` line, `Yes: supply check-N` for a BLOCKED rerun, `Checks allowed: <used + 1>`
for one more check or `## Accepted` lines for acceptance. Step back writes nothing. Follow the
choice and print the next card. The human never edits run files.

## The closing card

After committing step files and `run.jsonl`, print `jflow.py next <slug>` output unchanged, last
in the message. Builders use `--ask`, adding `--recommend` at the check cap as above.
Stop there. Never run the named step, even `done`. A mid-step question ends the message instead.

In Codex, run check with `-c sandbox_workspace_write.network_access=true`, or local test clients hang.

`record` validates spec, check and accept steps; fix problems first.
Before the commit, record the step from `flow.json`:
`python3 <skill>/scripts/jflow.py record <slug> <step> --model <model id> --effort <effort>`, with
your own model, never `unknown` (`jflow.py seat <step>` prints it). Record a check again if its
receipt changes. Leave pushing to `jflow done`.

**Usage.** `record` and `jflow.py usage <slug> --step S` take `--usage-json
FILE` or `--{input,cached-input,cache-write-input,output}-tokens`, `--active-seconds`, `--lane`,
`--harness` and `--selection-policy`: [github.md](references/github.md).

Every step runs in any CLI. Where the builder session cannot be resumed, a new session on the
builder's model takes over the branch and run folder, says so in `notes.md`, and records its steps with `--session fresh`.
