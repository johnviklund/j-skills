Command: workflow wrap run-worktrees
Created: 2026-10-28
Base:    27c1691
Inputs:  review.md @ 27c1691
Status:  done

## Outcome
Runs can now execute in their own git worktree (`.worktrees/<slug>` on `run/<slug>`), so two runs no longer mix uncommitted edits. `run-worktree.py` has `open`, `where`, `land` and `doctor`; every phase resolves its checkout from the slug; wrap lands the branch with a conflict pre-check and a push guard. A second clone rebuilds a worktree from `origin/run/<slug>`. Proved on scratch repos through the test harness; no live parallel run.

## Shipped
- T1 `bde29cb` open and recover worktrees · T2 `52388e2` land without disturbing the primary checkout
- T3 `856a605` recognize run checkouts, diagnose orphans · T4 `4d5110b` route phases through worktrees (incl. `SKILL.md` live-run grep fix)
- T5 `ca1f203` parallel lifecycle proved on a scratch repo
- Patch cycles 1–6: `a1a0771` `a625c2d` `adb909c` `ffc3deb` `89c63cb` `6c5568e` `1536a96` `c66a5de` `370f691` `5cf26d5` `863001f`

## Review
Cross-vendor (writer GPT-6.1 Sol, reviewer Opus 5.5). 7 cycles; ship as-is at `9fc3f7a`. 17 findings, all resolved or settled (P3s stay in `review.md`). 81/81 tests at wrap.

## Final checks
Suite 81/81 · shortcut grep clean · no product docs exist (PRODUCT.md, DESIGN.md) and workflow ROADMAP.md says nothing on worktrees · no verify skill.
Retired: none — the run replaced no existing code path.

## Learnings
7 lines routed: one eval case (`strict-reviewer/missed-shared-parser-swap-changes-section-end.md`, private repo, replaces the oldest) and six into `references/phase-4-review.md` and `references/tests.md` (`dc8cf1a`, logged in `SKILL-IMPACT.md`).

## Deferred
None to `TODO.md`. The `SKILL.md:54` grep P2 was fixed in T4 and archived.

## Receipts and leftovers
`receipts/` (execution per cycle, mutation and dry-run output) · `notes/P1-nested-worktree.md` · `prototypes/P1-nested-worktree/` · `scripts/make-fixture.sh`, `scripts/mutate.py` (one-off, reviewed).
check-run warnings: plan 128 lines (budget 120); T2 and T3 test ratio (run-level ratio waived under Deviations).
