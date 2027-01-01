# Worklog

A bounded, rolling, git-pointing index of what was built or changed in this repo, newest first.
Not a source of truth and not an archive — canonical docs and the git history own
that; entries only point at commits. Cap: keep roughly the 15 most recent entries; delete the
oldest when appending would exceed that.

## 2027-01-01 · #79 · Answer every recalled entry in one call, and tell no change from no answer · claude-opus-5-6
- `jflow.py recall --decide` repeats as `REV:DECISION[:EVIDENCE]`, checks every item before it writes, and skips what is already on record. `no_change` replaces `retrieved_only` and leaves an earlier `used` claim standing. `recall --status` shows each entry's layer and one `unknown` row per step attempt that gave no answer. `record build|fix` and a plain `next` after a check print one reminder line from the same list of missing answers.
- Interrupted sync: before `sync` sends anything it saves the queued comments in `snapshot.json`, so local `show`, `next` and `recall` still see what was sent and a retry posts nothing twice. A missing, damaged or outdated snapshot stops a local command before it queues anything and names `stage`; it never stops `sync`. A finished sync leaves only the empty outbox.
- Commits: e4a8b46, 5dc3737, 735be94
- jflow: 5 rows · 0 accepted · net code +59 · tests +80 · docs +0

## 2026-12-30 · #62 · Record what each step did with a recalled lesson, as evidence that awards no credit · claude-opus-5-6
- `jflow.py recall --decide` logs one decision per attempt and lesson revision, with a pointer to a Proof row, a defect or a commit. A check may record `confirmed` only after a maker's `used` claim and its own later lookup of that revision. `recall --status` shows the decisions and reports credit 0, `not_evaluated`: evaluating finished runs is johnviklund/hq#385. `record check` stores a SHA-256 fingerprint of the receipt's bytes, with CRLF read as LF and one final newline ignored. Public lookup records hold opaque IDs instead of refs, the query and the person; the map behind the IDs stays in `<git-common-dir>/jflow-recall/`.
- Commits: 7d95776, ca92ead, 67e7c85, 81667c7, 231107e, ea481b9, 011dd72
- jflow: 5 rows · 0 accepted · net code +174 · tests +183 · docs +4

## 2026-12-29 · #61 · Keep restricted lessons private until the owner reviews one proposal · claude-opus-5-6
- An owner can restrict a clone. `memory.remember` and `memory.compact` then save only to a private store under the common Git directory, `jflow.py learn --event correction` refuses, and one owner-reviewed proposal file is the only way out. After five outside reviews the last check before the write reads only the live policy and the clone's identity, origin and branch, redaction covers every worktree and the whole file name and refuses when tracked files change meanwhile, compaction merges only lessons whose histories fit and never files a pending edit as replaced, the store is refused inside another repo's linked worktree and below a broken worktree link, and `memory.compact` works on its own in an ordinary clone. Setup is in `memory.remember/references/restricted.md`.
- Commits: 9249cf3, 5987cb5, 475c359, 1cfd521, 0f00da3, d48b4bd, 754c08c
- jflow: 12 sessions · 5 fix rounds · 10 rows · 0 accepted · check 4 defects · net code +767 · tests +1023 · docs +222

## 2026-12-23 · #70 · Refuse record spec off the run's branch while the PR is open · gemini-4-neon
- While a run's pull request is open, `record spec` stops before any GitHub write unless the checkout is on `jflow/<issue>`, so off-branch specs can no longer skip build or trigger the `Ask first` stop. `github.md` states the rule.
- Commits: 99506b2
- jflow: 3 sessions · 0 fix rounds · 4 rows · 0 accepted · check clean · net code +10 · tests +108 · docs +1

## 2026-12-22 · #68 · Refuse a jflow spec recorded from a checkout that is not at Base · claude-opus-5-6
- `record spec` stops before any GitHub write when no pull request exists and `HEAD` is not `Base:`, so already merged work is no longer counted as code written before an **Ask first** approach. `github.md` states the rule.
- Commits: da806f6
- jflow: 3 sessions · 0 fix rounds · 4 rows · 0 accepted · check clean · net code +5 · tests +42 · docs +1

## 2026-12-21 · #57 · Enforce exact-head proof, required suites, and published head checks before jflow done · gemini-4-neon
- Extended `done_policy` with key-by-key merged `exact_head` and `required_suites`, added `jflow.py suites` storing clean-HEAD results in `<git-dir>/jflow/<id>/suites.json`, rejected post-check commits, published-head drift, and queued SHA drift across completion checks and replay, kept `Live done:` reusable on recheck, and updated `done.md` and `github.md`.
- Commits: 05aca05, ebd6d5b
- jflow: 4 sessions · 1 fix rounds · 7 rows · 0 accepted · check 2 defects · net code +454 · tests +383 · docs +25

## 2026-12-21 · #58 · Normalize UTC Z %cI timestamps in jflow summary · gemini-4-neon
- Added shared `parse_iso` in `jflow.py` `summary` so start and end `%cI` reads parse trailing `Z`, `+00:00`, and nonzero offsets identically on Python 3.9 and 3.14 while rejecting malformed dates, with regression tests for completed, in-progress, and staged GitHub completion runs.
- Commits: 7849f15
- jflow: 3 sessions · 0 fix rounds · 5 rows · 0 accepted · check clean · net code +12 · tests +158 · docs +0

## 2026-12-20 · #43 · Isolate test suites in linked worktrees and inherited environments · gemini-4-neon
- Resolved shared Git objects through `git rev-parse --git-path objects` in `test_validate.py`, forced file mode for historical `next` and `summary` tests under `jflow.mode=github`, and stripped inherited `GIT_*`, `JFLOW_*`, and `GH_REPO` settings with skill-local test helpers and regression tests across `checkup`, `jflow`, and `roadmap` so parallel worktree runs pass without setup noise.
- Commits: 473bd1b
- jflow: 5 sessions · 0 fix rounds · 5 rows · 0 accepted · check clean · net code +0 · tests +259 · docs +0

## 2026-12-13 · #55 · Switch board workflow from pull_request_target to pull_request · gemini-4-neon
- Moved `.github/workflows/board.yml` from `pull_request_target` to `pull_request` with default-branch checkout, `HQ_SKIP_LABELS` forwarding, and a boolean `HAS_BOARD_TOKEN` checkout guard so same-repo PRs sync board cards without `startup_failure` and fork PRs skip cleanly.
- Commits: 9e308e0, e6b080e
- jflow: 8 sessions · 1 fix rounds · 7 rows · 0 accepted · check 1 defects · net code +0 · tests +0 · docs +0

## 2026-12-13 · #53 · Memory layout rule for checkup, retro, and understand · gemini-4-neon
- Updated checkup, retro, and understand to follow #51's layout rule in the active git worktree, choosing an ordinary brain/ folder even when empty and skipping foreign brains, with regression tests for both layouts and worktree isolation.
- Commits: 82a3e09
- jflow: 3 sessions · 0 fix rounds · 2 rows · 0 accepted · check clean · net code +0 · tests +185 · docs +54

## 2026-12-12 · #51 · Both memory skills follow the active worktree’s layout · claude-opus-5-5
- Keep the index, pages, archive and proposals together. Stale proposals leave both layouts intact, and new pages resolve after the last page was archived.
- Commits: a2c296c, 7a3489c, a0c065c, 180e7e9, 213bfb4
- jflow: 5 sessions · 2 fix rounds · 5 rows · 0 accepted · check 1 defects · net code +0 · tests +191 · docs +50

## 2026-12-07 · #48 summary-doc-only-done-commit · `summary()` ignores doc-only trailing commits after a clean final check · gemini-4-neon
- `jflow.py summary` now skips the trailing span from the final check commit to `end` when the final receipt has zero defects, including carried defects, every row verdict is `PROVED` or `ACCEPTED`, and every changed file outside `.jflow/` matches `DOC_EXT` and does not match `TEST_PATH`. Doc-only commits during `done` no longer inflate `fix_rounds` on clean runs while keeping `docs` line counts and `next` behavior unchanged. One `[edge]` defect from check-1 stays open: git quotes non-ASCII and tab filenames in `git diff --name-only`, so those doc names still count as a fix round.
- Commits: c9ad8a0 and this done commit
- jflow: 3 sessions · 0 fix rounds · 6 rows · 0 accepted · check 1 defects · net code +10 · tests +108 · docs +0

## 2026-12-05 · #45 jflow-step-usage · `jflow.py record` and new `jflow.py usage` store token counts, active time and routing · claude-opus-5-5
- `record` takes optional `--input-tokens`, `--cached-input-tokens`, `--cache-write-input-tokens`, `--output-tokens`, `--active-seconds`, `--lane`, `--harness`, `--selection-policy` and `--usage-json FILE`, and writes them only when given. `jflow.py usage <slug> --step S` adds them after a headless CLI exits, as one `step: "usage"` record that flow counts ignore. Until now every run had null tokens and only spec-to-done wall-clock time. Two `[edge]` defects from check-1 stay open: a bad JSON type hidden by a CLI override, and an OverflowError on a huge `active_seconds`.
- Commits: d7dd770 and this done commit
- jflow: 3 sessions · 0 fix rounds · 6 rows · 0 accepted · check 2 defects · net code +123 · tests +168 · docs +23

## 2026-12-04 · #39 jflow-brain-read-loop · `jflow.py recall` reads stored knowledge for spec, build, check and fix · claude-opus-5-5
- New `jflow.py recall <slug> --step spec|build|check|fix --query Q` runs the lookup command named in an optional `knowledge` config entry and prints what fits the step's token limit. Spec gets preferences first, then lessons, memory pages and research, in 4,000 tokens; build, check and fix get only lessons and memory pages, in 1,500. Each lookup logs a `retrieval` record with refs and token counts but no text, in `run.jsonl` or as a `jflow:record` comment, and `stage` saves the issue's first assignee as the spec person. Without `knowledge` recall does nothing, and a failing provider costs one warning. The goal is that stored lessons and preferences reach each step instead of staying unread. Wiring it into hq is a follow-up.
- Commits: 58b6318 b708728 a4f68a8 and this done commit
- jflow: 4 sessions · 1 fix rounds · 7 rows · 0 accepted · check 2 defects · net code +188 · tests +236 · docs +15

## 2026-12-04 · #40 jflow-inline-learning-capture · `jflow.py learn` saves a lesson as it happens · claude-opus-5-5
- New `jflow.py learn <slug> --event fix|accepted|correction|inline` writes one `step: "learning"` record of at most 1 KB with the symptom, cause and fix. File mode appends it to `run.jsonl`. GitHub mode posts it as a `jflow:record` comment, on the issue before a pull request exists, and queues it under `JFLOW_GH_LOCAL=1`. `record fix` warns when no learning follows the newest check. jflow.py parse errors no longer echo secret-like values. The build, done and github references say when to save one; a clean run needs none. The goal is to save lessons when they happen, so nothing has to re-read session transcripts to find them. Reading the records in the brain repo is a follow-up.
- Commits: 0d34272 6fb96d0 and this done commit
- jflow: 4 sessions · 1 fix rounds · 7 rows · 0 accepted · check 3 defects · net code +82 · tests +183 · docs +20
