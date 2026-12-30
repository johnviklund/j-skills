# jflow done

Runs in the builder session after the last check.

1. Confirm no code changed since the newest check receipt's sha, and every row is PROVED or under
   `## Accepted` with no defect open. What the human accepts now gets its `## Accepted` line first.
   With every check used, an `## Accepted` line committed after the newest receipt also accepts the
   code changed since it: list those files for the human in step 2.
2. Show the human any **Human checks**, Maybes, reusable `drive.py` verbs per step 6, and open
   notes: costs, risks left in place, or stale docs. Show any needed `PRODUCT.md` or `DESIGN.md`
   edit, or say neither needs one; apply it only after their yes. With none, go on. A `Yes: done`
   line in `notes.md` answers Human checks and Maybes.

   **Unattended** (no human in the session, as under `conductor`): list each `PRODUCT.md`,
   `DESIGN.md` or `TODO.md` edit and `drive.py` verb as one `- ` line under `## Proposed edits` in
   `notes.md`. Commit only `notes.md` and end with the closing card: steps 3 to 8 wait for
   `Yes: edits`. A newer `## Proposed edits` supersedes an older one. After `Yes: edits`, make the
   approved edits without asking again.
3. Run the repo's verification commands from `AGENTS.md`. With `done_policy.required_suites`, run
   `jflow.py suites <slug>` on clean `HEAD` so every required suite passes on the final revision.
4. Set `Status: done` in `spec.md` and record `done`. Copy the printed `jflow:` line unchanged.
   If the repo keeps `WORKLOG.md`, add at its top (under `exact_head: true`, commit `WORKLOG.md`
   before the final check, never at `done`):

   ```markdown
   ## <date> · <slug> · <what shipped, one line> · <builder model>
   - <what changed and why, one line>
   - Commits: <shas>
   - <the jflow: line the script printed>
   ```

   With no `WORKLOG.md`, add the `jflow:` line to `notes.md`, where `retro` and `memory.compact`
   read it.

   Add one `Impact check` line to `notes.md`: did the change move what the card's `Moves` or
   `Impact` named? Write one of:
   - `Impact check: observed · <the number>`
   - `Impact check: not yet measurable · <how and when to check>`
   - `Impact check: missed · <what happened>`
5. Keep the repo's lists true, for each of `TODO.md` and `ROADMAP.md` that exists. Search it for the
   slug and for what shipped, and read only the matches and their headings.
   - A `ROADMAP.md` with `## Next up` follows the `roadmap` skill's done-item rules and `check`.
   - Any other finished item moves word for word to `TODO_ARCHIVE.md` or `ROADMAP_ARCHIVE.md`
     beside its list, plus `— done <date> · <slug>`; create it if missing.
   - A step it finished only part of stays, reworded to what remains.
   - An open item the human kept at step 2 becomes one line in `TODO.md`.

   Ask the human about a match you are unsure of. Done when neither file lists this change as open
   work.
6. Delete `.jflow/<slug>/drive.py` with `git rm` in the done commit: nobody maintains one-off proof
   code. First judge what in it is reusable: only a part a later run would use to drive the same
   user path, never a comparison against `Base` or an attack. Move no code. For each verb the human
   kept at step 2, add one `TODO.md` line naming the verb, the commit that holds the script, and
   `verify.maintain`, which adds the verb to the repo's `control` CLI. To rerun a receipt's quoted
   `drive.py` command later, take the driver from the receipt's own commit, not its header sha,
   which can predate the driver:
   `git show $(git log -1 --format=%H -- <receipt>):.jflow/<slug>/drive.py > <temp folder>/drive.py`.
7. Each resolved check defect, accepted defect and human correction of this run has its
   `jflow.py learn` record (`--event fix`, `accepted` or `correction`); save any that is missing
   now, and use `--event inline` for any other lesson worth keeping. A clean run needs none. When
   the human corrected you during this run, also invoke `memory.remember` for that correction.
8. Commit. Push the current branch; when the repo has no pre-push secret scan, first run
   `gitleaks git --log-opts="<Base>..HEAD" --redact -v --no-banner` and stop on any finding. `Base`
   stands in for an upstream, which a first push lacks.

Done when the push succeeded. Close with one line: what shipped, whether row 1, the item's
`Solved when`, passed, the proof count, and, on any branch but the default, that the change is not
on the default branch yet. Then, when `ROADMAP.md` has a `## Next up` item, run `jflow.py next
<first item's slug>` and print its card as the closing card, under `Next up in ROADMAP.md: <slug>`.

## Issue and pull request mode

The pull request is the review gate, so done waits for no one: `next` sends a run here without
stopping for `[edge]`-only defects, Human checks, Maybes or proposed edits.

- Step 1: unfixed `[edge]` defects may stay open. Each one becomes a caveat in the pull request
  description; it needs no `## Accepted` line.
- Step 2: put Human checks and Maybes under **What you need to do**. With `done_policy.exact_head:
  true`, finish bookkeeping including `WORKLOG.md` before the final check and never add another
  `WORKLOG.md` or empty commit at `done`; local and published `HEAD` must equal the newest clean
  check commit. With `exact_head: false` (default) or standalone `.jflow/` mode,
  `done_policy.bookkeeping_paths` (default `WORKLOG.md`) stays allowed after check;
  `protected_paths` (default `PRODUCT.md`, `DESIGN.md`, `docs/`) need explicit permission.
- Step 3: with `done_policy.required_suites`, run `jflow.py suites <slug>` on clean `HEAD` before
  `pr ready` and `record done`.
- Steps 5 and 6: never edit `TODO.md`. Put kept open items or reusable `drive.py` verbs in the
  separate `Backlog spillovers, optional:` block below, never in post-merge chores.
- Step 4: leave the spec comment as it is; `record done` marks the run done. Post the `Impact
  check` line with `jflow.py note`, and repeat it in the pull request description.
- Step 6: delete `drive.py` from `.git/jflow/<issue>/`.
- Step 8: push with `jflow.py pr <slug> push`. Invoke the `plain` skill, then write the pull
  request description with these three headings and update it with
  `jflow.py pr <slug> edit --body-file F`:
  - **What changed**: two or three sentences.
  - **What was proved**: the proof count, any row accepted unproved, and the `Impact check` line.
    When tests changed, include the latest test growth and focused runtime summary from the notes.
  - **What you need to do**: only what a person must judge before merge, or `Nothing for you to
    test.` Then add up to two separate `md` code blocks (omit either when empty):
    1. `After merge, tell an agent:` required chores for this merge only (rebuilds, skill updates,
       re-indexing). Never start the next issue or add `next` here.
    2. `Backlog spillovers, optional:` `todo` Backlog issues only, to triage later with `roadmap
       tidy`; each line starts with `Log to Backlog only, label todo, do not add next or start work:`.

  End it with `Closes #<issue>`, then run `jflow.py pr <slug> ready`. Never merge. If the repo opts
  into `confirm_public_writes`, ask before public GitHub writes and pass `--confirmed`.

Done when the pull request is ready for review.
