Command: workflow wrap slop-guards
Created: 2026-10-08
Base:    f6f0b79d09c8cc8f1bae6396b329a5eeae7796b9
Inputs:  review.md @ f6f0b79
Status:  done

## Outcome
The workflow now pushes back on run size. Plans carry a `Size:` block and a `Budget:` per ticket; `check-run.py` warns on overruns and errors on test bloat, missing review `Size:` and missing wrap `Retired:`. The docs teach smallest diff, search-before-writing, proportional tests, and retiring obsolete code.

## Shipped (ticket → commit)
T1 c54ca2e · T2 8633f0d · T3 d699ed7 · T4 ddc45e6 · T5 c1c2672 · T6 7550f96 · T7 12bd852 · T8 fd9da4d
Patch cycle: C1-T1 dd0eb1d/6871816 (empty `Risk:` crash) · C1-T3 62625fb/ed4d766 (zero `Budget`).

## Review
Cross-vendor (OpenAI reviewer, Opus 5.5 writer). 2 cycles; C1 found 2 P1s, both fixed; C2 ship as-is, 0 open.

## Deferred / routed
- Learnings (2, `unittest -k` keyword rules) → `references/tests.md` "Verify keywords".
- No TODO.md, PRODUCT.md, DESIGN.md; ROADMAP.md has no slop-guards item: no changes. No feature map. No eval cases.
- Only warning: plan.md 131 lines vs ~120 budget (plan predates the gate).

## Receipts
`receipts/c1-verification.md`, `receipts/c2-verification.md`, `notes/seed-review-and-plan.md`.

Final checks: 20 unit tests pass; shortcut grep clean.
Retired: none — the run only added checks and docs; nothing it replaced
