Command: workflow wrap run-sizing
Created: 2026-10-10
Base:    af0b2085eb804e2abfbf2a3c18c2713f8b4d4287
Inputs:  review.md @ af0b2085eb804e2abfbf2a3c18c2713f8b4d4287
Status:  done

## Outcome
The workflow now sizes work bigger: plans aim for 2–5 right-sized tickets (8 is a ceiling), execute runs up to 3 tickets per session, and review allows two cycles. `check-run.py` warns when the median code Budget is small, accepts 6 acceptance lines, and errors on a third review cycle without the human's approval.

## Shipped (ticket → commit)
T1 b2f7c5e · T2 21717fe · T3 06afa11
Patch cycle 1: C1-T1 b8e2682 (six-line boundary test) · C1-T2 20deb91 (one run-wide session ledger in plan.md)

## Review
Cross-vendor (OpenAI reviewer, Opus 5.5 writer). 2 cycles; C1 found 2 P1s, both fixed; C2 ship as-is, 0 open.

## Deferred / routed
- Learning (1) → `references/tests.md` "Test the boundary"; 1 dropped (already in the rules).
- Human-only, optional: `ROUTING-NOTES.md:11` lists the `Run:` fields without `sessions`; `ROUTING.md` *Modes* still says tickets of different lanes can share a session.
- No TODO.md, PRODUCT.md, DESIGN.md, ROADMAP.md: no changes. No feature map. No eval cases.
- Trial: `SKILL-IMPACT.md` logs run-sizing; judge it on the next runs' ticket counts and cycles.

## Receipts
`receipts/c1-verification.md`, `receipts/c1-t1-mutation.md`, `receipts/c1-t2-verification.md`, `receipts/c2-verification.md`, `notes/proposal.md`.

Final checks: receipt-rule diff `af0b208..HEAD` empty, so no suite run (31 tests passed at review); shortcut grep clean.
Retired: none — the run only added checks and rules; nothing it replaced
