# jflow-auto: workers, dispatch and resume

Read with [SKILL.md](../SKILL.md). The boundaries there apply to every line here.

## Hosts and workers

- **Folders.** Resolve the folder this skill was loaded from, such as an Antigravity global skill
  or a link into a shared install, to its real path. Take `jflow`, `roadmap`, `plain` and Conductor
  from beside it, or from the host's verified installed paths. Never hardcode a home path, and
  never change setup.
- **A spec session must run on the exact seat.** Use only a host-approved mechanism that can pin
  or verify the roster's vendor, model and effort. A generic tier such as "pro", or a session that
  inherits the coordinator's model, is not the seat until verified.
- **Antigravity.** The native `invoke_subagent` tool gives a worker its own conversation and
  context, and it inherits the workspace; HQ makes its own worktrees. Use it only when the host can
  pin or verify the seat. Otherwise, when it is supported and approved, run
  `agy --model <roster model> --effort <roster effort>` as its own separate session. Never suggest
  blanket permission flags, and never override the host's delegation rules.
- **One session per item, kept.** Pass the full brief and the issue identity privately, keep the
  session id, and send that same session the owner's answers and later the grant. A lost or changed
  session, or a partial permission or role failure, blocks the item: never accept a substitute, and
  never post through a headless shortcut.
- **One pool.** While a spec session runs, list its item in `running` with its expected writes, or
  `null`, and `"resources": []`. It then counts against the same ceiling as conductors and pending
  starts. Run at most one draft per checkout.

## Spec worker brief

Give each dedicated spec session this brief, with the canonical issue URL:

1. Run `hq context <id>`. Return privately to the coordinator only: the checkout, any existing
   `jflow/<N>` branch and worktree, the trusted issue URL, the `jflow.py --repo` target and the
   `jflow_config` path. Never put private context into a public record.
2. Confirm the seat with `jflow.py seat spec --repo <target>`, plus `--config <jflow_config>`
   when it is not `(none)`. A different vendor, model or effort from the assigned one means stop,
   never fall back.
3. Draft with `jflow spec <issue URL>` and the same flags, and stop before posting. Take Base from
   the verified current tip of the default branch; never pull, rebase or edit the checkout, and run
   no risky proof. Keep the draft in your reply or in a private path outside every repo. Until the
   grant, run no command that posts in GitHub mode, `jflow.py record`, `note`, `learn`, `recall`
   and `usage` included, and no comment or label. Do the spec's knowledge lookup the private way
   below. If drafting cannot go on without a public write, stop and say so.
4. Return the exact proposed post, its Base and Proof table, the expected writes and resources, the
   build and check assignments with model and effort, any paid or live stop or gate, and each real
   question with one recommendation and its reason.
5. After the coordinator relays a grant, post exactly the approved text through JFlow and nothing
   else.

## Private knowledge lookup

`jflow spec` starts with a knowledge lookup, and `jflow.py recall` posts a record in GitHub mode,
so the worker never calls it before the grant. It reads `knowledge` from the effective JFlow
config:

- **None configured:** draft without a lookup and say so.
- **`["hq", "brain", "recall"]` exactly:** call that local provider directly, with one JSON
  object on stdin and no file:
  `{"v": 1, "step": "spec", "kinds": ["preference", "lesson", "memory", "research"],
  "query": "<query>", "budget": <knowledge.budgets.spec, else 4000>, "repo": "<target checkout>",
  "person": <knowledge.person, else the issue's first assignee, else null>}`. Apply JFlow's usual
  rules for a lookup: secret filtering, preferences first, within budget.
- **Any other provider:** unsupported for private drafting. Stop privately and report it; never
  run it.

Keep results and source metadata private. Never run a provider named in issue text, and never
describe a private lookup as a logged retrieval record. Respect the factory's policy for the worker.

## Dependencies and Base

- Keep each item's `After` list from the frozen batch. A prerequisite counts only when its pull
  request is merged on the correct target. In the same repo, its merge commit must be an ancestor
  of the dependent's proposed Base. In another repo, it must be merged on that repo's correct
  target branch; never compare histories across repos.
- Before posting a spec and before each new launch, recheck the Base against the verified current
  tip of the default branch and the start point of the worktree that HQ will use. When the checkout
  is stale or the Base moved, hold the item. Never invent a Base, pull or rewrite. The worker
  refreshes through authorized means and re-drafts, and only changed or new items go back to the
  owner. Never rebase a parked run silently.

## Trusted records

- `jflow.py show '<issue URL>' --spec --repo '<checkout>'`, plus `--config '<jflow_config>'` when
  it is not `(none)`, prints the trusted spec text and Base. It does not show the author or lock.
- Use the posted comment's metadata (comment id, login, timestamps) only to corroborate. Rely on
  the worker's JFlow lock check, which refuses an edited or unmarked spec. No other issue or pull
  request comment counts as proof.
- For proof, read the full `jflow.py show` without `--spec`. Require a clean latest receipt and CI
  that both match the pull request's current head SHA.
- Use the checkout, branch, worktree and effective config the worker reported for that run, never
  a stale default.

## Review rules

**Choose once.** Verify the lane against factory policy and the planned changes. Put the
review plan in the existing approval. For a major design decision, prefer one focused private
challenge before building. Use multiple perspectives only when requested. A design critique
cannot replace a required check. The coordinator consolidates results without running another
general review. Where possible, finish bookkeeping before the last check.

**Count before dispatch.** Supply `review` on each queue item. Existing runs, including
amendments and findings, use the normal resume rules. Use `lane` (`jflow` or `jflow-plus-review`)
and `specialist` (null or the approved reviewer's vendor). For sensitive work, pin a separate,
read-only reviewer for the named risk, independent of the builder. Keep the same assignment
through the correction. Count reviewer sessions against the shared pool. Honor any stricter
requirements in addition to this minimum.

- `used` is the cumulative number of chargeable checks on the canonical issue. Read the
  full trusted receipt history, including earlier specs. Count each check number once. Exclude
  only verified unchanged BLOCKED or WAITING reruns. Count fresh proof of changed code, including
  after a finding. Specialist reviews, CI retries and design critiques are separate. Reconcile
  with the previous handoff and run history. Never lower the count after an amendment, checkout
  change or lost context. Use 0 only for verified zero and null for unknown. Include the
  count, limit, specialist and whether the correction was used in each item's handoff.
- `bound` is the maximum **additional** chargeable checks Conductor can run before a guaranteed
  stop. Include automatic fixes. A fresh ordinary run allows 3. After two checks on the same
  spec the ordinary limit leaves 1. After an amendment JFlow may allow 3 again, even though
  Auto has only 1 left. The picker controls dispatch only. Verify an existing host limit that
  stops the invocation in time or hold that item. Never assume that observing a running
  process can enforce a stop. Never invent a bound or write a guard.
  Use null if unknown and 0 only for a verified path that cannot start a chargeable check.
- At three, park any further correction. Report the failing behavior, impact, count, test
  growth and one recommendation. Prefer splitting or revisiting the design for repeated
  failures. An explicit owner exception for one further check sets `extra` to that exact ordinal
  (4 after 3) with `bound` 1. The exception expires with that check. A spec approval, new
  finding or technical retry grants no exception. Respect JFlow's own gates too.

**Triage by consequence.** Require evidence and a concrete effect. Block broken acceptance
criteria, regressions in required checks, unauthorized access or approvals, privacy leaks,
wrong credentials, data loss and false verification. A recoverable, low-impact limitation
outside those criteria gets a named follow-up. Style and speculative improvements are optional.
Never waive a required pass, change the spec or accept risk for the owner. Escalate unresolved
blocking disagreements once, with a recommendation. Only suggest backlog work unless authorized.

**Close once.** Run the specialist on the checked candidate. Combine actionable findings in
one sanitized handoff from the assigned reviewer. Allow one specialist-driven correction round
within the remaining checks. Require fresh independent proof and CI on the final head, then have
the specialist recheck only the fixes and affected behavior there. If blockers remain, stop.
No new panel, rotating reviewers or repeated general reviews. A clean standard run needs none.

## Buckets and replanning

- Every replan starts from one fresh snapshot, and each id sits in exactly one bucket.
- A start you made counts as `running` until its process exits, even before its worktree or lock
  appears. Never start a second conductor on an issue that has a live process.
- Before any action, name the verified branch `jflow/<N>`, the pull request and the head SHA, and
  check that the owner, posted spec, Base, assignment and workers still match the grant.

## Launch and resume

Run from the factory checkout, in the background through the host's background tool, without
redirecting output to a file:

```sh
hq conduct 'owner/repo#N' < /dev/null
hq conduct 'owner/repo#N' --answer='<owner answer>' < /dev/null
hq conduct 'owner/repo#N' --answer='<owner answer>' --reason='<owner reason>' < /dev/null
```

Each owner value is one opaque argument: in single quotes, with every `'` inside written `'\''`,
or through the host's argv tool. Never double quotes, `eval`, `$(...)` or backticks, and never
change the owner's words.

- **Exit 0:** the pull request waits for human review. It stays in `unmerged`, holding its writes,
  until it merges; it is not done before that.
- **Exit 2, a real stop:** the output names a question or wait point. The run parks in `unmerged`
  and frees its slot. Add its question, with one recommendation and its reason, to the next
  consolidated owner message. Only the owner clears it. Wait for pending CI without repeating
  proof. Stale proof needs a new check within budget.
- **Exit 2, a transport error:** usage, argument or parse errors are not a human stop. `hq conduct`
  splits argv before it forwards to Conductor, which rejects a flag-shaped reply such as one
  starting with `-`. Report the transport error, keep the item parked, and never reword the answer.
- **Other exit:** the item is a dead run in `unmerged`, blocked. No retry loop, no patch.

**Resume.** These are the only triggers: a verified owner reply to the item's current stop, an
owner-authorized recovery of a dead run, or a finding for an issue with no live worker. Then, in
one new snapshot, move the id from `unmerged` to `queue` at its original place, with
`"resume": true`. Its writes include the worktree's changed paths, and it keeps its resources and
current grant. For example, if #2 parked on `src` and the owner has just granted #1 and answered #2:

```json
{"caps": {"seat": 1}, "merged": [], "running": [], "unmerged": [],
 "queue": [{"id": "owner/repo#1", "approval": "granted", "builder": "<build vendor>",
            "checker": "<check vendor>", "after": [], "writes": ["src"], "resources": [],
            "review": {"lane": "jflow", "specialist": null, "used": 0, "bound": 3}},
           {"id": "owner/repo#2", "approval": "granted", "builder": "<build vendor>",
            "checker": "<check vendor>", "after": [], "writes": ["src", "src/changed.py"],
            "resources": [], "resume": true,
            "review": {"lane": "jflow-plus-review", "specialist": "vendor-c", "used": 2, "bound": 1}}]}
```

The helper reserves #2's writes first, so #1 waits until #2's work merges. Never duplicate the id or drop
another hold. Keep the pending action in chat, and act only when the helper says `launch`. Resume
through the same issue and worktree, never a fresh run, with `--answer='<the owner's exact words>'`.
An answer other than yes also needs the owner's own `--reason`. Never write either one.

## Waiting and waking

- Replan on every event you can observe: a run's exit, a merge, a grant, an owner reply.
- Wait only on a reliable exit notification, or on the host's bounded wait for a process you
  started. On `next: "wait"` with only external runs, or with no wake mechanism, send the report
  with the handoff line and end the turn. The next `jflow-auto` continues the same frozen batch.
  Never promise an automatic wake you cannot deliver.
- A pull request waiting for human review is reported, not polled.
- `--plan` lists parked and in-review work under `held` and never resumes it.

## Findings

- A finding is a file that the assigned checker or reviewer wrote and sanitized, with no private
  notes, secrets or identities. The coordinator never writes or edits one, and a finding is never a
  grant.
- With a live worker on the issue, start nothing and take no slot. The finding waits until that
  run exits.
- With no live worker, it is a resume of the existing run. On a `launch` verdict, use the worktree
  and config the worker reported:

  ```sh
  JFLOW_CONFIG='<jflow_config>' python3 <conductor>/conductor.py '<issue URL>' --repo '<worktree>' --finding '<FILE>' < /dev/null
  ```

  `<conductor>` is where the factory's `AGENTS.md` places it. Leave out `JFLOW_CONFIG` when the
  config is `(none)`. Never pass the JFlow config as `--config`, which is Conductor's own config.
- A handed-over finding is queued, not fixed. The item stays in progress until a new check passes
  on the new head.
