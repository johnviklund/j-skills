# Private lessons and human corrections in a restricted repo

Read this at the start of build and of fix, and at the first human correction of any step, before you
write any of it down. A repo's owner can restrict its memory with the `memory.remember` skill. Then the
lessons the owner approved are recalled from private memory, and a human correction is saved there,
once, and appears nowhere else.

At the start of build and of fix, do step 1. In a restricted repo, then run
`python3 <memory.remember skill>/scripts/private_memory.py --repo <repo> recall`. It prints only the
lessons the owner made active: use them, and keep them private as step 3 says. If it exits non-zero,
stop and tell the human which error it printed. For a human correction, do all three steps.

1. Run `python3 <skill>/scripts/jflow_learn.py <repo>`, where `<repo>` is the source repo, the one
   you pass to `jflow.py` as `--repo`. `standalone` means nothing here applies: go back to your step
   and save the correction as it says. Anything else means the rest of this page applies.
2. Save the correction with `memory.remember`'s script. Its `evidence` is the run slug or `#N`, the
   same at build, fix and done, so saving it again changes nothing:

   ```sh
   python3 <memory.remember skill>/scripts/private_memory.py --repo <repo> capture <<'LESSON'
   {"lesson": "<the claim in one line>", "evidence": "<run slug or #N>", "cause": "<why>", "fix": "<what to do>"}
   LESSON
   ```

   If it exits non-zero, nothing was saved. Tell the human which error it printed, keep the correction
   out of every file, and run it again once the owner has repaired the policy or store.
3. Put none of that material, quoted or reworded, in a learn event of any kind, note, `Yes:` or
   `## Accepted` line, receipt, recall query, `WORKLOG.md`, commit message, issue or pull request.

This page wins over every other instruction to record, backfill or quote:

- `jflow.py learn --event correction` refuses here. Do not save the correction as `fix`, `accepted`
  or `inline` instead.
- When the correction also resolved a check defect, the defect has no `fix` record. Leave it missing
  at done, and ignore the warning from `record fix`. Commit messages say what the code does now.
- When a `Yes:` or `## Accepted` line must quote the human and their words hold such material, ask
  for a separate reply that may be published, and quote only that.
- At done, `memory.remember` finds the correction already saved. It has nothing more to do.

A lesson you found yourself, with no private material in it, still uses the other events.
