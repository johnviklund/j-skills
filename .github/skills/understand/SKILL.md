---
name: understand
description: >
  Human-friendly explainer for a finished jflow run or an area of a codebase: one HTML page
  with plain-English prose, inline SVG diagrams, screenshots (before/after for every changed
  screen, unrequested UI changes flagged), decisions, and open questions and
  risks; every claim cites a file:line or commit; optionally a narrated 3Blue1Brown-style video
  of the same story. Run only on an explicit "understand SLUG" or "understand AREA" message,
  typically after "jflow done"; never on casual mentions of understanding something.
---

# understand

An **explainer** is a page a human reads to understand work an agent did. The reader is the user
in six months, or a colleague with little context: they know how to code, not this repo. The page
answers three questions: what is this, why does it exist, how does it work. When the work changed
what users see, the page shows it before it tells it, and it shows every visible change, asked
for or not. Every claim is pinned to code, so the page stays honest after its author is gone.

**Invocation:**

| Command | Target | Output folder |
|---|---|---|
| `understand <slug>` | a done `.jflow/<slug>/` run | `.jflow/<slug>/understand/` |
| `understand <area>` | a path, feature or question about the repo | `docs/understand/<topic>/` (`<topic>` = kebab-case of the area) |
| `understand` | — | list the three most recently done runs, lettered, and ask |

The page is `explainer.html` in the output folder; screenshots this skill takes go in its
`screens/`, a video in its `video/`. `--video` or `--no-video` after the target answers the
video question in advance. `<skill>` below is this skill's folder.

## Steps

1. **Resolve the target.** Done when the output folder, the evidence set and the pinned `HEAD` sha
   are named.
   - **Slug:** `spec.md` must carry `Status: done`; a live run routes to `jflow <slug>`, which
     says what is next.
   - **Area:** resolve it to files with grep/glob. More than one plausible reading: list them
     lettered with a recommended default and ask.
   - An existing explainer is regenerated from scratch; git keeps the old version. Exception:
     with `--video` and an existing page pinned at `HEAD`, build the video for that page: step 7,
     then step 8.

2. **Gather evidence.** Done when every section of the template has evidence, or is marked n/a
   with a reason, and the video question is settled. The run's artifacts say what was
   *intended*; code and tests say what *is*: every behaviour the page states is seen at a line
   you can cite.
   - **Slug:** `spec.md` (problem, goals, non-goals, Proof rows, `Base:`, `## Accepted`),
     `notes.md` (judgement calls, what was left open), `receipts/check-*.md` (row verdicts,
     defects, Maybes) and `run.jsonl` (step → commit). Then `git diff --stat <spec Base>..<done
     commit>` and read the hunks that carry the goals. This skill reads a done run in full.
   - **Area:** entry points and the path a request or record takes through them; the tests that pin
     the behaviour; `git log --oneline -20 -- <paths>`, traced back past the latest commit
     (`git log --follow`), because the current shape is often several decisions old; done runs that touched it
     (`grep -l '<path>' .jflow/*/spec.md`, their `spec.md` only); `PRODUCT.md`/`DESIGN.md` at the
     top of the current worktree by heading, the sections naming the area; and repo memory pages
     whose `Applies when` matches in `<mem>`, found with `memory.remember`'s *Where memory lives*
     rule (`brain/` at the top of the current git worktree when it is an ordinary folder, even if
     empty, otherwise the top of the worktree; skip a `brain/` that is a symlink, a nested repo, or
     a git submodule, initialized or uninitialized, and leave the other layout alone):

     ```sh
     (
       top=$(git rev-parse --show-toplevel) && mem=$top
       if [ -d "$top/brain" ] && [ ! -L "$top/brain" ] && [ ! -e "$top/brain/.git" ] \
         && [ -z "$(git -C "$top" ls-files -s -- brain | awk '$1 == 160000 && $4 == "brain"')" ]; then
         mem=$top/brain
       fi
       echo "$mem"
       cd "$mem" || exit 1
       [ -f MEMORY.md ] && cat MEMORY.md
       grep -H '^Applies when:' memory/*.md 2>/dev/null || true
     )
     ```
   - **Why, from review** (both): for the commits that shaped the cited code, find their PRs (`(#N)`
     in the subject, or `gh pr list --state merged --search <sha>`) and read the body and review
     discussion with `gh pr view N --json title,body,comments,reviews`. Reviewers often wrote down
     the trade-off the code never states. Cite a PR by its merge commit (`data-sha`) with `href`
     to the PR, so the checker still verifies it. A reason found only in discussion is stated as
     the author's stated intent, not as fact. No `gh`, no remote, or no PR: say "PR discussion
     not searched" under *Open questions & risks*.
   - **Screens changed** (slug): UI files in the run's diff — components, pages, styles, templates;
     tests excluded. Map each to the screen a user reaches and to the goal or Proof row that asked
     for it. A visible change no goal or row asked for is **unrequested**.
   - **Screens shown** (area with a UI): the screens and states a user meets the area through,
     each with its route and how to reach that state, from the feature map of the repo's verify
     skill when one exists. A reader understands a UI feature from seeing it, so an area page
     shows it even though nothing changed.
   - **Pictures question:** when a capture is needed and the app cannot run here, follow
     [references/pictures.md](references/pictures.md) and ask alongside the video question.
   - **Video question:** for changed screens, several parts or steps, or `--video`, follow
     [references/video.md](references/video.md) to check fit and settle the options; otherwise no video.

3. **Pictures.** Follow [references/pictures.md](references/pictures.md) when the page shows screens.

4. **Draw.** Done when 1–3 diagrams are in the page, or the receipt says why there are none. Each
   diagram answers one question the prose asks: what the parts are, the order of steps, who calls
   whom, where data moves, or which states a thing passes through.
   - Hand-write inline SVG with the template's diagram kit (classes listed in its `How it works`
     comment); the template's CSS styles it. Copy the example `<figure>` and grow it.
   - Lay nodes on a grid before writing coordinates: 150×52 boxes, columns 190 px apart, rows
     90 px apart, at most 10 nodes. Keep the `viewBox` at most 760 wide, the page's text column,
     so labels render at full size: that fits four columns, and a longer chain wraps to a second
     row. Edges are straight or right-angled `path`s from box edge to box edge; the main path uses
     `.edge.main`. Labels stay under ~18 characters per line.
   - Give every `<svg>` a `viewBox` that contains all of its shapes, a `width` equal to the
     viewBox width (so it renders 1:1 and shrinks only on narrow screens), and a `<title>`.

5. **Write the page** from `<skill>/assets/explainer.html` into the output folder. Done when no
   placeholder is left and each section meets its line below. Prose follows *Writing* and *Look*;
   every factual claim about code, behaviour or history carries an `a.cite` (markup in the
   template's header comment; permalink base from `gh repo view --json url`).
   - **In short** — three sentences: what it is, what it does for the user, the one thing to keep.
     When screens changed, one of them says how many, and how many were unrequested.
   - **Screens** (only when screens changed) — one figure per changed screen, unrequested ones
     first: tag, before/after pair, one-sentence caption with a cite. Side by side when each crop
     is under ~400 px wide; `.stack` otherwise. An area page titles the section *What it looks
     like* instead: its screens in the order a user meets them, two to a figure, each caption
     citing the code that draws it.
   - **Why it exists** — slug: the spec's problem. Area: its purpose and who relies on it.
   - **How it works** — diagrams, each followed by the prose it illustrates; depth that a first
     read can skip goes in `<details>`. On a UI run the pictures carry the story: keep this to
     one diagram and two short paragraphs.
   - **What changed** (slug only) — before/after in behaviour terms (from the goals, as shipped),
     then a table of Proof row → verdict → commit cite.
   - **Decisions** — from the spec, `notes.md`, check receipts and PR discussion: the choice, why,
     the rejected alternative.
   - **Open questions & risks** — `## Accepted` lines, Maybes, related `TODO.md` lines (in GitHub mode, related open Backlog issues, `todo` ones included), out-of-scope items,
     known fragility, any claim you could not verify, and any doc statement the code contradicts.
   - **Glossary** — every repo term the page uses, `PRODUCT.md` vocabulary first.
   - **Sources** — every artifact and doc read.

   Process history (seats, cycles, who ran what) appears only where it explains a decision.

6. **Verify.** Done when the checker exits 0 and every cite supports its sentence.
   - `python3 <skill>/scripts/check-explainer.py <page> --repo <root>`: fix every `ERROR`
     (placeholders, network-loaded resources, cites to a missing commit, file or line range, broken
     SVG, missing image); fix every `WARN`, except a long sentence whose split would hide a cause
     and its effect.
   - **Fidelity pass:** re-open every cited range and confirm the sentence says what the lines
     show. Correct a claim that fails, or move it to Open questions as "not verified".
   - With a browser tool, screenshot the page at desktop width and look at it against *Look*.

7. **Video** (a or b only). Follow [references/video.md](references/video.md), telling the story chosen in step 2. Done when its build exits 0, the page's
   Watch section plays it, and the checker of step 6 still exits 0.

8. **Commit.** `git add <output folder>` only, then commit
   `understand: <slug|topic> — <what it explains>` and push when the branch tracks a remote.
   Leave other dirt in the tree alone.

**Receipt:** path · size · screens (changed / unrequested / pictures missing) · diagrams (count, or
why none) · video (the line from `references/video.md`, or why none) · cites checked · `WARN`s left ·
commit sha · contradictions found (lettered, routed to the human) · `open <path>` to read it.

## Writing

Prose follows the Rules of the `plain` skill: invoke it before step 5 and apply every rule. Two additions for this page:

- Put each term the page keeps in the Glossary, `PRODUCT.md` vocabulary first.
- Technical names stay in `code`; the rules apply to the prose around them.

`scripts/check-explainer.py` enforces the rules it can count: 25 words per sentence, six
sentences per paragraph, no em dashes, no parentheses in prose. If those limits change in
`plain`, change the checker's constants in the same commit.

## Look — simple and beautiful

The page is a calm, light document in a Scandinavian report style: white space does the
separating, one blue carries the structure, and colour appears only where it means something.
Keep the template's palette, type and spacing; add no CSS beyond small layout tweaks.

- Colour has one meaning each: blue for titles, structure and the main path; red for a risk or an
  unrequested change; green for what is new or better; gray for everything secondary. Use no
  other colours.
- Prose in paragraphs of two to six related sentences; a run of one-sentence paragraphs reads as
  a list, so make it one.
- Cites are numbered `[n]` in reading order and trail the sentence they support; the `title`
  attribute carries the path.
- Open questions & risks: `.risk` for what can go wrong, `.question` for what is unknown or
  unverified. Red stays rare enough to mean something.
- Diagrams: few nodes, generous space, at most one `.main` node; every label legible at the
  page's width. A diagram that needs a legend is two diagrams.

## Boundaries

- Writes only its output folder. Run artifacts, the run's `screens/`, product docs, repo memory
  (`<mem>/MEMORY.md`, `<mem>/memory/`), `TODO.md` and GitHub issues stay untouched: a contradiction
  goes to Open questions and the receipt, and the human decides who fixes it (`memory.remember`, a
  `TODO.md` line or, in GitHub mode, a Backlog issue labelled `todo`, a doc edit).
- Budget: page ~150 KB, each screenshot ≤ ~400 KB, a video ≤ ~25 MB; one explainer per run or
  topic.
- Narration text leaves the machine only for ElevenLabs, and only after the human chose a voiced
  video or typed `--video` with the key set: it describes code that may be private.
