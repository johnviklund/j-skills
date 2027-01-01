# jflow in issue and pull request mode

Use this mode on a shared or public GitHub repository that will not take `.jflow/` files or direct
pushes to the default branch. The run lives in GitHub comments, and the branch holds only the code.
Every step works as in [SKILL.md](../SKILL.md) and its step reference, whose last section lists
what changes for that step. Agents read that section; this page is the whole mode in one place. You
need `gh`, installed and logged in.

## Turning it on

- `jflow <command> #42`, or the issue URL in place of `#42`, always runs in this mode.
- For a plain slug, set `git config jflow.mode github` in the clone, or `"mode": "github"` in the
  `--config` or `$JFLOW_CONFIG` file. `.jflow/config.json` cannot set it. Without either, a plain
  slug runs in `.jflow/` mode as before.
- A plain slug's issue is the one titled `jflow: <slug>`. `record spec` opens it when it is missing.

## Where the run lives

| `.jflow/` file | Here |
|---|---|
| `spec.md` | a `jflow:spec` comment on the issue |
| `## Accepted` lines | `jflow:accepted` comments on the issue |
| `notes.md`, `Yes:` and `Checks allowed:` lines | `jflow:notes` comments on the pull request |
| `receipts/check-N.md` | `jflow:receipt` comments on the pull request |
| `run.jsonl` | `jflow:record` comments: the spec's, and learnings and recall lookups saved before a pull request, on the issue; the rest on the pull request |
| `drive.py` | `$(git rev-parse --git-dir)/jflow/<issue>/drive.py`: inside `.git`, so never committed |

The pull request is the draft whose head branch is `jflow/<issue>`, in this repo or in a fork.
Its body says `Closes #<issue>` so merging the pull request closes the issue; a fork's pull request is
found through that reference. `jflow.py` reads comments in the order they were posted, and only
from the `gh` user and people with write access to the repo. An organization member with read
access does not count.

Write each text to a temporary file outside the repo, then let `jflow.py` post it. It adds the
comment's first line, the marker, so never post a jflow comment by hand:

- `jflow.py validate <slug> <step> --file F` checks a spec, receipt or Accepted lines before posting.
- `jflow.py record <slug> spec|check|accept --file F ...` validates and posts the text, then the record.
- `jflow.py note <slug> --file F` posts a notes comment: an `## Approach`, a judgement call, a
  `Yes:` line, `Checks allowed:` or `Live done:`.
- `jflow.py show <slug>` prints the run's trusted comments read-only, under the `.jflow/` file
  names: `retro` and `memory.remember` read GitHub-mode runs through it.
- `jflow.py learn <slug> --event fix|accepted|correction|inline --symptom S --cause C --fix F`
  posts a learning as a `jflow:record` comment: on the pull request, or on the issue before one
  exists. It needs the issue. Save one for each resolved check defect, accepted defect and human
  correction, unless [restricted.md](restricted.md) keeps it private; a clean run needs none.
  `show` lists learnings under `run.jsonl`; `show --spec` does not.
- `jflow.py recall <slug> --step spec|build|check|fix --query Q` reads the `knowledge` provider
  (`command`, optional `person` and `budgets`) named in `.jflow/config.json`, `--config` or
  `$JFLOW_CONFIG`. Spec gets preferences, lessons, memory and research in
  4,000 tokens; build, check and fix get lessons and memory in 1,500. It posts
  its `retrieval` record like a learning, and without an issue yet it warns and only prints. For
  spec, the person defaults to the issue's first assignee, which `stage` saves. `show` lists
  lookups under `run.jsonl`; `show --spec` does not.
- `jflow.py recall <slug> --step S --decide REV:no_change|rejected_outdated|superseded|used:E|confirmed:E`, with `--decide` once per entry, posts one decision on each recalled entry from this run's lookups: spec after `record spec`, check after `record check`. `no_change` means considered, did not change the work. `used` and `confirmed` need E: `row:N`, `check-N#D` or `commit:SHA`. One refused item posts nothing, and a retry posts only what is missing. `--decide DECISION --rev R [--evidence E]` still posts one.
- `jflow.py recall <slug> --status [--json]` posts nothing: it prints each entry's layer and decision as recorded evidence. Each step attempt that was shown an entry and gave no decision has its own `unknown` row, which does not mean unused. `record build|fix`, and a plain `next` after a check, print one stderr line while entries lack a decision. No credit is evaluated or awarded. Records hold only opaque IDs; what they stand for stays in `<git-common-dir>/jflow-recall/`, and without that file they read as `unknown`.
- `jflow.py usage <slug> --step S` posts a `step: "usage"` record like a learning: on the pull
  request, or on the issue before one exists. [Usage](#usage) lists its options. `show` lists usage
  under `run.jsonl`; `show --spec` does not.

`validate` and `next` refuse the run when the branch has `.jflow/` run files (anything under
`.jflow/` other than `.jflow/config.json`), staged or committed, and
when anyone has edited, unmarked or deleted the spec comment since `record spec`. To change the
spec, run `jflow spec` again: it posts a new spec comment and records it, and `next` then asks for a
check, so every row runs again. A spec with any `live` Proof row must declare a non-none `Gate:`;
existing ambiguous runs with `WAITING` rows and `Gate: none` stop for the human instead of running
`live`, and `Ask first` blocks premature code committed without an approved approach.

`pr ready`, `record done`, `validate done`, `sync`, and comment replay validate the candidate tree
and working tree against the newest applicable clean receipt using `done_policy` in config, merged
key by key across config layers (`bookkeeping_paths`, default `["WORKLOG.md"]`; `protected_paths`,
default `["PRODUCT.md", "DESIGN.md", "docs/"]`; `exact_head`, default `false`; `required_suites`,
default `[]` of `{name, command}` entries). A single config object declaring both `exact_head: true`
and non-empty `bookkeeping_paths` is rejected.

- Under `exact_head: true`, local and published `HEAD` must equal the newest clean check commit. Any
  post-check commit, including `WORKLOG.md` or an empty commit, blocks completion, routes `next`
  back to `check`, and causes replay to ignore stale `done` records. Finish `WORKLOG.md` bookkeeping
  before the final independent check and never add another worklog commit at `done`. Standalone
  `.jflow/` projects and projects with `exact_head: false` keep existing `bookkeeping_paths`
  behavior.
- Under non-empty `required_suites`, run `jflow.py suites <slug>` on clean `HEAD`. It stores results
  bound to `HEAD` in `<git-dir>/jflow/<id>/suites.json` with no extra `outbox.jsonl` record step
  types. Any missing, failing, incomplete, or stale-revision suite blocks `validate done`,
  `pr ready`, `record done`, `sync`, and replay, naming the command, commit SHA, and retry command.
- Completion checks report local and published commits separately and reject a queued `pr ready` or
  `done` record whose commit disagrees with the pushed head, or a direct `pr ready` whose remote PR
  head differs from local `HEAD`. Valid `Live done:` evidence stays reusable on recheck without
  repeating live actions.
- Unverified code, tests, config, uncommitted changes, or unapproved protected paths fail
  `pr ready`/`record done` and return `next` to `check`, and a stale queued or posted `done` record
  never suppresses a recheck.

## Spec

Never edit the issue body. On an existing issue, post the spec as a comment with `record spec`; it
also adds the `ready-for-agent` label (and removes `next` if present) so the board moves the issue
to Ready. For a plain slug, `record spec` opens the issue first. Set `Base:` to the default branch's
`HEAD`. `record spec` stops when `Base:` is behind `origin`'s default branch and allows
re-speccing forward onto a pulled default branch.
Before a pull request exists, `record spec` also stops unless it runs from a checkout at Base.
While the pull request is open, `record spec` stops unless it runs from the run's branch.

## Build

Create branch `jflow/<issue>` from `Base` and make an empty first commit. Then run
`jflow.py pr <slug> create --title T`: it pushes the branch and opens a draft pull request with
`Closes #<issue>` in its body. Do this before anything else,
because notes, including an `## Approach` for **Ask first**, go on that pull request. Later pushes
wait for done, as in `.jflow/` mode.

## Check

Work on branch `jflow/<issue>`. Read the spec and its Accepted lines with `jflow.py show <slug> --spec`:
it prints nothing from the pull request. The builder's notes are on the pull request: read no pull
request comment, and no full `jflow.py show <slug>`, until your findings are drafted. The key check is done for you: `validate` and
`next` refuse a spec comment that was edited, or added without `record spec`. Keep `drive.py` at
the path in the table: later checks in the same clone reuse it, and git never tracks it. Post the
receipt with `record check --file`.

## Done

Follow [done.md](done.md) and its last section. `next` sends a run to done without stopping for
`[edge]`-only defects, Human checks, Maybes or proposed edits: the pull request is the review gate.
`PRODUCT.md` and `DESIGN.md` edits go straight into the pull request diff, and unfixed `[edge]`
defects become caveats. `TODO.md` stays untouched: kept open items and reusable `drive.py` verbs go
in their own optional `md` code block under `Backlog spillovers, optional:`, separate from required
post-merge chores, with each line marked Backlog only (`todo`, never `next`, never started) to
triage later with `roadmap tidy`. Leave the spec comment as it is: `record done` marks the run
done. Under `exact_head: true`, finish `WORKLOG.md` bookkeeping before the final independent check
and do not add another `WORKLOG.md` commit here. Under non-empty `required_suites`, run
`jflow.py suites <slug>` on clean `HEAD` before `pr ready` and `record done`. Delete `drive.py`
from `.git/jflow/<issue>/`. Push with `jflow.py pr <slug> push` and write
the pull request description with the `plain` skill under **What changed**, **What was proved** and
**What you need to do**. The last one says `Nothing for you to test.` when no step needs a person,
puts required post-merge chores for this merge only in one `md` code block under `After merge, tell
an agent:` (never chaining into the next issue), and puts any Backlog spillovers in a second `md`
code block under `Backlog spillovers, optional:` (omit either when empty). Update it with `jflow.py pr <slug> edit --body-file F`, ending it with
`Closes #<issue>`, then run `jflow.py pr <slug> ready`. Never merge it: the repo's own review does that. The step ends when the
pull request is ready for review.

## Public repos

By default, normal branch pushes, draft PRs and `jflow` comments on a public repo run without an
extra confirmation prompt (merging the PR remains the human review gate). An instance or repo that
wants per-write confirmation on public repos can opt in with `"confirm_public_writes": true` in its
config or `git config jflow.confirmPublicWrites true`; when enabled, ask the human before each
GitHub write and pass `--confirmed`.

## Under an outer host

A host such as `conductor` runs each step in a sandbox that holds no GitHub login. The step then
reads and writes only `<git-dir>/jflow/<id>/`, where `<id>` is the issue number, or the slug for a
plain slug. The handshake has three parts:

1. Before the step, the host runs `jflow.py stage <slug>` with live access. It saves the repo
   facts, the issue and pull request numbers, the issue's first assignee and the trusted jflow comments to `snapshot.json`.
2. The step runs with `JFLOW_GH_LOCAL=1`. `show`, `next`, `validate`, `summary`, `checklist`,
   `note`, `record`, `learn`, `recall`, `usage` and `pr` read the snapshot plus the queued writes, append new writes to
   `outbox.jsonl`, and never run `gh` or `git push`. A `pr create` counts as the linked pull
   request until GitHub numbers it. Without a usable snapshot they stop, queue nothing and name `stage`. Under
   `JFLOW_GH_LOCAL=1`, `note` refuses wait-point `Yes:` directives and `record spec` is refused.
3. After the step, the host runs `jflow.py sync <slug>` with live access (optionally passing
   `--expected-sha`, `--expected-branch`, `--expected-nwo`, `--expected-issue`,
   `--expected-remote-sha`, and `--allow-pushed-sha` from host-side provenance). It validates the
   checkout, explicit commit SHA, remote ref and candidate-tree proof before sending any queued
   write, pushes `<sha>:refs/heads/jflow/<issue>` after a `gitleaks` scan, and drops each item once
   GitHub has it so retries send only the rest. Before the first write it saves the queued comments in
   `snapshot.json`, so a local retry also sees what an interrupted sync sent. When the host sets `JFLOW_TRUSTED_DECISIONS` outside
   `JFLOW_GH_LOCAL=1`, `jflow.py next` honors only decisions bound in that trusted ledger.

`stage` and `sync` refuse to run under `JFLOW_GH_LOCAL=1`. Without it, `next` and `stage` refuse
while the outbox holds writes, and tell you to run `sync` first. `record spec` for a plain slug
with no issue yet needs live access, because it opens the issue.

## Usage

Both modes. `record` takes these optional flags, and a record without them stays as before:

- `--input-tokens`, `--cached-input-tokens`, `--cache-write-input-tokens` and `--output-tokens`:
  integers of 0 or more, stored under `tokens` as `input`, `cached_input`, `cache_write_input` and
  `output`. A count you do not give is left out, and `0` stays `0`.
- `--active-seconds`: a finite number of 0 or more.
- `--lane` and `--harness`: one non-empty line each, checked by `no_secrets`.
- `--selection-policy`: `incumbent`, `challenger`, `fallback` or `manual`.
- `--usage-json FILE`: a UTF-8 JSON object with any of `tokens`, `active_seconds`, `lane`,
  `harness` and `selection_policy`. `null` counts as not given. Flags override the file, token by
  token. Unknown keys, bad types and secret-like values stop the command before it writes.

A headless CLI runs `record` before it exits, so its runner adds the counts afterwards with
`jflow.py usage <slug> --step S [--n N] [--model M] [--effort E]` and the same flags; it needs at
least one. It writes one record with `step: "usage"` and `for_step: S`: in `.jflow/` mode it
appends to `run.jsonl`, in this mode it posts as above and follows `confirm_public_writes`.
`summary`, `next` and the step counts ignore usage records.

## When gh fails

`jflow.py` runs `gh` in the clone that `--repo` names. A missing `gh`, a `gh` that is not logged
in, or a missing pull request stops `jflow.py` with one
line naming the cause, and nothing is posted. Fix the cause and run the same command again.
