# roadmap tidy

Reviews the whole roadmap, proposes every change with its evidence, and applies only what the human
says yes to.

## 1. Check

Run `check` with `--repo` for every repo an item's `Run` names. Look for each repo beside the
current one; list any you cannot find as unchecked. When the file is not yet in the format, `check`
reports errors on most lines: that is the starting point for a conversion, below.

## 2. Review every open item

Read `PRODUCT.md` and `DESIGN.md` first. Then read each open item, and verify at least one fact
in it against git, the code or a run. Look for:

- **Stale:** the problem no longer holds, or the item names a branch, file, skill or item that has
  changed. Quote the commit or line that shows it.
- **Overlap:** two items that solve the same problem.
- **Conflict:** two items that pull in opposite directions, or an item that contradicts a decision
  recorded in the repo.
- **No why:** a `Problem` that names a solution, or holds no evidence; an `Impact` with no size,
  or in a unit the items beside it do not use.
- **Fix chosen early:** an `Options` line, or a `Problem` or `Solved when` that only one fix can
  meet. Turn each idea into an `Open for spec` question.
- **Rank:** items in a group out of priority order, by `Impact` for `Budget`, then `Why now`.
- **Off course:** an item whose `Serves` outcome it does not really move, or that works against a
  principle or non-goal in `PRODUCT.md`, or against a decision in `DESIGN.md`.
- **Gap:** an outcome in `PRODUCT.md` that no open item moves. Propose an item, or ask whether the
  outcome still holds.
- **Wrong group**, by the table in `SKILL.md`.
- **Hard to read:** fields as plain lines, which render as one paragraph, or a field longer than
  two sentences. Converting the layout is a fact; shortening a field changes what it says.
- **Next up:** whether the order still holds, whether each line says why it goes before the next,
  and whether the first item can start today.

**Converting a roadmap** that is not yet in the format: each item takes its fields from the text
that already exists, quoted or condensed. A required field with no source becomes a question;
an `Impact` the repo can measure is measured first. A list of fixes becomes `Open for spec`
questions.
Prose that is not an item, such as a plan or a decision, stays in its own document, and the
roadmap's preamble links to it.

Done when every open item has been read and each finding has its evidence.

## 3. Propose

Write the change list to a temp file: one numbered change per line, each with its finding and its
evidence. Then ask, in rounds of at most five questions:

- **Facts first, as one question:** status from a done run with its sha, format fixes, done items
  moving to the archive.
- **One question per change in meaning:** merge, drop, rewrite a `Problem`, move to another group,
  reorder a group or Next up. Recommend an answer for each.

A conversion with many items asks group by group. Done when every change has an answer.

## 4. Apply

Apply the changes the human said yes to, and only those. Finish as `SKILL.md` says under
*Changing the file*. The final message lists what changed, what the human declined, and what is
still open, then Next up. Done when the roadmap is committed and `check` prints no `error:` line.

## GitHub mode

The same four steps run on the open issues instead of the file. When the board spans several
repos, one pass covers them all: list them once with `git config --local --add roadmap.repo
OWNER/NAME`, or pass `--repo OWNER/NAME` to every command below. Set
`git config --local --add roadmap.ignoreLabel LABEL`, or pass `--ignore-label LABEL`, for each
label that marks an issue as not a roadmap item. `SKILL.md`, *GitHub mode*, has both settings.

1. **Check:** run `check --github` and `next --github` once, for all listed repos.
2. **Review:** read every open issue in Next and Backlog, in every listed repo, with its comments,
   and look for the same findings as above. Also look for an `After` link that crosses repos. An
   in-flight issue that still carries the `next` label loses it.
3. **Wiki scan, when the repo has a wiki.** Run `roadmap.py wiki` once. It reads the folder from
   `--wiki` or the repo-local `git config roadmap.wikiPath`. It lists the Markdown pages changed since
   `git config roadmap.wikiLastScan`, or since `--since`, or in the last seven days. It leaves out
   pages an open issue or its comments already name in any listed repo, and prints nothing when no
   wiki folder is set. Read each listed page against `PRODUCT.md` and the open issues, and keep only
   what bears on an outcome. Keep the wiki path out of every committed file, because it is private
   to this machine.
4. **`todo` triage.** Read the open Backlog issues labelled `todo` in every listed repo, through
   `gh`; no clone needs to be on disk. For each, find the other open issue that covers the same
   problem. When one does, propose a scope note on that issue and closing the `todo` one. When none
   does and the idea is roadmap-sized, propose rewriting its body as `roadmap item` would and
   removing the `todo` label. Leave an idea that is a small fix or not roadmap work as it is.
5. **Pick a theme and a batch.** Ask the human for the theme of the next batch, or propose one from
   the review with its evidence. Then propose the issues to add to Next for that theme, from every
   listed repo. The batch has no fixed size: it holds as many issues as the theme needs and the team
   can start soon. A batch is conflict-free when:
   - no two issues in it pull in opposite directions or redo the same problem;
   - every `After` issue is closed, in flight, or earlier in the batch by `Order`;
   - two issues that touch the same files or area without an `After` link between them get one, or
     only one of them goes in.
   Number the whole Next from `Order: 1`, and say which issues can run side by side and which wait
   for another. Keep each issue already in Next as it is, in place and in order, unless the review
   found it stale or it conflicts with the batch; then propose its change as its own question. The
   batch says what to do and why now. It never says how to build an issue: that belongs to
   `jflow spec`.
6. **Propose at most three updates from the wiki**, the ones with the strongest evidence, besides
   the review's findings, the `todo` triage and the batch. Prefer a scope note on an existing issue,
   a comment that says what the page changes about it, over a new Backlog issue. Propose a new issue
   only when no open issue covers the problem, and write it as `roadmap item` would.
   Ask as *3. Propose* says: facts as one question, then one question per scope note, new issue,
   `todo` issue, added `next` label or removed `next` label. The batch may go as one question when
   it changes no issue already in Next.
7. **Apply** only what the human said yes to, in each repo it concerns: `gh issue comment N -R
   OWNER/NAME --body-file F` for a scope note, `gh issue create -R OWNER/NAME` for a new issue,
   `gh issue edit N -R OWNER/NAME --add-label next` or `--remove-label next` for Next, and the
   `Order:` line in each Next body. Leave out `-R` when no repos are listed. Each is a public write,
   so none runs before that yes. Close or relabel each agreed `todo` issue with `gh issue close` or
   `gh issue edit --remove-label todo`. Once the human has answered, whatever they chose, record the scan with
   `git config roadmap.wikiLastScan <today as YYYY-MM-DD>`. That setting lives in `.git/config`, so
   nothing tracked changes. The final message lists what changed, what the human declined and what
   is still open, then `next --github`. Done when every yes is applied and `check --github` prints
   no `error:` line.

Run `roadmap tidy` this way on a schedule, such as weekly, to keep the board and the wiki in step.
