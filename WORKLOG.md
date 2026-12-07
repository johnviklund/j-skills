# Worklog

A bounded, rolling, git-pointing index of what was built or changed in this repo, newest first.
Not a source of truth and not an archive — canonical docs and the git history own
that; entries only point at commits. Cap: keep roughly the 15 most recent entries; delete the
oldest when appending would exceed that.

## 2026-12-07 · #48 summary-doc-only-done-commit · `summary()` ignores doc-only trailing commits after a clean final check · gemini-4-neon
- `jflow.py summary` now skips the trailing span from the final check commit to `end` when the final receipt has zero defects, including carried defects, every row verdict is `PROVED` or `ACCEPTED`, and every changed file outside `.jflow/` matches `DOC_EXT` and does not match `TEST_PATH`. Doc-only commits during `done` no longer inflate `fix_rounds` on clean runs while keeping `docs` line counts and `next` behavior unchanged. One `[edge]` defect from check-1 stays open: git quotes non-ASCII and tab filenames in `git diff --name-only`, so those doc names still count as a fix round.
- Commits: c3aabe4 and this done commit
- jflow: 3 sessions · 0 fix rounds · 6 rows · 0 accepted · check 1 defects · net code +10 · tests +108 · docs +0

## 2026-12-05 · #45 jflow-step-usage · `jflow.py record` and new `jflow.py usage` store token counts, active time and routing · claude-opus-5-5
- `record` takes optional `--input-tokens`, `--cached-input-tokens`, `--cache-write-input-tokens`, `--output-tokens`, `--active-seconds`, `--lane`, `--harness`, `--selection-policy` and `--usage-json FILE`, and writes them only when given. `jflow.py usage <slug> --step S` adds them after a headless CLI exits, as one `step: "usage"` record that flow counts ignore. Until now every run had null tokens and only spec-to-done wall-clock time. Two `[edge]` defects from check-1 stay open: a bad JSON type hidden by a CLI override, and an OverflowError on a huge `active_seconds`.
- Commits: e90fd44 and this done commit
- jflow: 3 sessions · 0 fix rounds · 6 rows · 0 accepted · check 2 defects · net code +123 · tests +168 · docs +23

## 2026-12-04 · #39 jflow-brain-read-loop · `jflow.py recall` reads stored knowledge for spec, build, check and fix · claude-opus-5-5
- New `jflow.py recall <slug> --step spec|build|check|fix --query Q` runs the lookup command named in an optional `knowledge` config entry and prints what fits the step's token limit. Spec gets preferences first, then lessons, memory pages and research, in 4,000 tokens; build, check and fix get only lessons and memory pages, in 1,500. Each lookup logs a `retrieval` record with refs and token counts but no text, in `run.jsonl` or as a `jflow:record` comment, and `stage` saves the issue's first assignee as the spec person. Without `knowledge` recall does nothing, and a failing provider costs one warning. The goal is that stored lessons and preferences reach each step instead of staying unread. Wiring it into hq is a follow-up.
- Commits: 61ebf0e 05cc333 1dcb648 and this done commit
- jflow: 4 sessions · 1 fix rounds · 7 rows · 0 accepted · check 2 defects · net code +188 · tests +236 · docs +15

## 2026-12-04 · #40 jflow-inline-learning-capture · `jflow.py learn` saves a lesson as it happens · claude-opus-5-5
- New `jflow.py learn <slug> --event fix|accepted|correction|inline` writes one `step: "learning"` record of at most 1 KB with the symptom, cause and fix. File mode appends it to `run.jsonl`. GitHub mode posts it as a `jflow:record` comment, on the issue before a pull request exists, and queues it under `JFLOW_GH_LOCAL=1`. `record fix` warns when no learning follows the newest check. jflow.py parse errors no longer echo secret-like values. The build, done and github references say when to save one; a clean run needs none. The goal is to save lessons when they happen, so nothing has to re-read session transcripts to find them. Reading the records in the brain repo is a follow-up.
- Commits: 768cda1 8274d00 and this done commit
- jflow: 4 sessions · 1 fix rounds · 7 rows · 0 accepted · check 3 defects · net code +82 · tests +183 · docs +20

## 2026-12-01 · #35 checkup-github-mode-todos · checkup routes follow-ups to `todo` Backlog issues in GitHub mode · claude-opus-5-5
- `skill-trials.py` gains `--github` and reads `jflow.mode` of the first evidence repo, printing `removal candidate → todo Backlog issue` in GitHub mode. The memory, seats, workspace and report references split file mode from GitHub mode: pending tickets are checked with read-only `gh issue view`, pay-down items become `todo` issues, and `TODO.md` checks are skipped. This finishes the one-queue move #29 started. File mode keeps `TODO.md`.
- Commits: 610c291 and this done commit
- jflow: 3 sessions · 0 fix rounds · 8 rows · 0 accepted · check clean · net code +14 · tests +25 · docs +10

## 2026-11-30 · #29 github-mode-todos-as-issues · in GitHub mode, follow-ups go to `todo`-labelled Backlog issues instead of TODO.md · claude-opus-5-5
- In a repo with `jflow.mode github`, jflow done, bootstrap, memory.remember, verify maintain, understand, retro and roadmap now route undecided ideas and follow-ups to open Backlog issues labelled `todo`. GitHub-mode done proposes them under `After merge, tell an agent:`. `roadmap.py check --github` stops flagging missing item fields on a `todo` Backlog issue until it gains `next`. The goal is one queue on the board instead of a `TODO.md` the board never shows. File mode keeps `TODO.md`.
- Commits: 006ef72 84436b8 and this done commit
- jflow: 3 sessions · 0 fix rounds · 9 rows · 0 accepted · check clean · net code +3 · tests +8 · docs +28

## 2026-11-29 · #32 github-mode-outer-host-sync · jflow GitHub mode runs a step with no GitHub login: stage, JFLOW_GH_LOCAL=1, sync · claude-opus-5-5
- New `jflow.py stage` saves a run's issue, PR and trusted comments under `.git/jflow/<id>/`. With `JFLOW_GH_LOCAL=1`, jflow's read and write commands use that copy and queue writes in an outbox instead of running `gh` or `git push`. `jflow.py sync` then sends the queue in order: it pushes first, scans with gitleaks when there is no pre-push hook, and on a retry skips writes GitHub already has. `show --spec` and `pr create|edit|ready|push` replace raw `gh` calls in the step references. Conductor can now keep the GitHub login out of sandboxed steps (wiring it is conductor#16). The code is in `scripts/jflow_local.py`.
- Commits: efd4f10 5d1ab22 and this done commit
- jflow: 4 sessions · 1 fix rounds · 9 rows · 0 accepted · check 2 defects · net code +237 · tests +228 · docs +27

## 2026-11-28 · #27 retro-shared-lessons · retro sends approved cross-repo lessons to the hq instance through hq learn · claude-opus-5-5
- `retro/SKILL.md` adds a Shared lessons section. When `hq` is on `PATH` and `hq instance` succeeds, retro labels each kept lesson repo-specific or cross-repo. It searches for the lesson with `hq --root <root> learn search`, confirms a true repeat with `learn confirm`, and otherwise runs `learn new`, so shared lessons stop landing only in the current repo's `memory/`. A suggested duplicate is confirmed only when its cause and fix match. The `hq-brain` files stay uncommitted, and the receipt lists both destinations or the error.
- Commits: 26f1521 38f61a4 and this done commit
- jflow: 4 sessions · 2 fix rounds · 7 rows · 0 accepted · check 1 defects · net code +0 · tests +0 · docs +34

## 2026-11-28 · #28 roadmap-multi-repo-theme-tidy · roadmap reads several repos as one board and tidies them in one pass · claude-opus-5-5
- `roadmap.py` `next`, `check` and `wiki` read every repo given with `--repo OWNER/NAME` or `roadmap.repo` and name issues `NAME#N`. GitHub mode drops the five-issue Next cap. `After` resolves across repos, and `--ignore-label` or `roadmap.ignoreLabel` leaves out labels that are not roadmap items. `tidy.md` adds TODO.md intake and one themed Next batch with no conflicts, so a board that spans several repos is tidied in one pass instead of once per repo.
- Commits: 7dd374f 9d1e8e5 7ecf0ac 86cf714
- jflow: 5 sessions · 2 fix rounds · 9 rows · 0 accepted · check 5 defects · net code +97 · tests +126 · docs +47

## 2026-11-28 · #23 jflow-check-convergence · check cap offers Step back; checker reports bug classes once and drops answered defects · claude-opus-5-5
- The check-cap stop in `jflow.py` now lists `C. Step back`, which means pause fixing and agree a new plan or rerun `jflow spec`, and ends `Reply A, B or C.`; option letters now work for any count. `references/check.md` has the checker report a repeating pattern once as a class and drop earlier defects that were fixed or answered. This cuts review rounds that re-flag the same code.
- Commits: da925ec
- jflow: 3 sessions · 0 fix rounds · 6 rows · 0 accepted · check clean · net code +1 · tests +4 · docs +8

## 2026-11-28 · #24 diff-triggered-reliability-checklist · jflow.py checklist prints the RELIABILITY.md items a run's diff triggers · claude-opus-5-5
- New `jflow.py checklist <slug>` or `--base <sha>` reads an optional `RELIABILITY.md`, matches each item's `Paths:` globs and `Match:` regex against `Base..HEAD`, and prints only the items that fire. A bad item fails and names its line. `references/check.md` has the checker run it during Attack, so past-incident rules no longer need room in the size-capped prompt. The code is in `scripts/jflow_checklist.py`.
- Commits: 31a0c1b 88b0195
- jflow: 4 sessions · 1 fix rounds · 7 rows · 0 accepted · check 4 defects · net code +128 · tests +133 · docs +3

## 2026-11-27 · #4 retro-reads-scores · retro and memory.compact read each run's run.jsonl and optional hq scores · claude-opus-5-5
- `retro` treats `run.jsonl` as its first source and opens a run's report with a `Run:` line of measured sessions, checks, fix rounds, defects, accepted, escaped, hours and seat models; a bare session with no `run.jsonl` omits the line. `memory.compact` picks the 10 newest done runs by their `done` line and reads `escaped` lines as signals; a `done` line counts only after the run's last `spec` line. Both read GitHub-mode runs through `jflow.py show` and run `hq scores` only when `hq` is on `PATH`.
- Commits: 691f55b dd332e9
- jflow: 4 sessions · 1 fix rounds · 7 rows · 0 accepted · check 1 defects · net code +0 · tests +0 · docs +20

## 2026-11-27 · #20 issue-card-confidence · Next cards state who they help, their sources and confidence, and Next prints in start order · claude-opus-5-5
- `roadmap check --github` now reports a Next card without `Helps`, `Moves` or `Challenges`, `Grounded in`, `Confidence` or an `Order` from 1 to 5, plus bad `Confidence` values, duplicate `Order`s and `After` inversions. All of these are `stale:` findings. A `challenges` card needs no `Serves:`, and `next --github` sorts Next by `Order`. The roadmap docs define the fields and a three-tier source rank. `jflow spec` opens on the weakest field, `jflow done` writes an `Impact check` line, and `bootstrap` has an optional `Weighs more:` line.
- Commits: 9aa7474 017afe9
- jflow: 4 sessions · 1 fix rounds · 9 rows · 0 accepted · check 3 defects · net code +69 · tests +49 · docs +56

## 2026-11-26 · #13 jflow-size-headroom · room under jflow's size caps for the next changes · claude-opus-5-5
- `jflow.py` drops from 30,179 to 26,895 of its 30,200 bytes: the seat, config and secret code moved unchanged into `scripts/jflow_seats.py`. `SKILL.md` plus `references/check.md` drops from 13,999 to 12,971 of 14,000 bytes by cutting repeated prose, with every rule kept. Three `TODO.md` items were waiting for this room.
- Commits: 48c1506
- jflow: 3 sessions · 0 fix rounds · 5 rows · 0 accepted · check clean · net code +8 · tests +0 · docs -14

## 2026-11-26 · #11 jflow-wrong-branch-error · GitHub mode names a wrong checkout instead of asking for a draft PR · claude-opus-5-5
- With no linked pull request and code past `Base`, `jflow_gh.py` now says `HEAD is on <branch>` (or `HEAD is detached`), `not jflow/<issue>`, and tells the user to check out `Base` or `jflow/<issue>`. Before this, it asked for a draft PR, which led agents to open blank pull requests from the wrong branch.
- Commits: 08c436f
- jflow: 3 sessions · 0 fix rounds · 6 rows · 0 accepted · check clean · net code +6 · tests +18 · docs +0
