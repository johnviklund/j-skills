#!/usr/bin/env python3
"""Mechanical checks for a roadmap file in the `roadmap` skill's format.

Usage:
    roadmap.py check [FILE] [--repo PATH ...] [--product PATH] [--github]
    roadmap.py next [FILE] [--github] [--repo OWNER/NAME ...] [--ignore-label LABEL ...]
    roadmap.py wiki [--wiki PATH] [--since YYYY-MM-DD] [--repo OWNER/NAME ...] [--ignore-label LABEL ...]

`check` prints one line per finding and exits 1 when any `error:` line was printed, 0 otherwise.
`error:` lines are format problems a script reading the file would trip on. `stale:` lines are
freshness findings for `roadmap tidy` to raise with the human; they do not fail the check.
`--repo PATH` names a repo whose `.jflow/SLUG/` run folders show which items started or finished.
`--product PATH` names the north-star file; it defaults to PRODUCT.md beside FILE. When it exists,
every item's `Serves:` must name one of its headings, and each `###` outcome under its
`## The desired state` section should have at least one open item.

`next` prints the Next up list with each item's status. FILE defaults to ROADMAP.md.

GitHub mode, on `--github`, or on `git config jflow.mode github` when no FILE is named, reads the
open issues of the current repo through `gh` instead of a file. An issue labelled `next` is in Next, one labelled
ready-for-agent, in-progress or needs-human is in flight, every other open issue is in Backlog.
`next` lists Next in `Order:` order, then Backlog; `check` reports loose issue bodies, except on a
Backlog issue labelled `todo`, a Next issue
without its confidence fields or a valid, unique `Order:`, an `After:` issue that Next starts later
or that waits in Backlog, and a `next` label on an in-flight issue as `stale:`. It never writes.
In GitHub mode `--repo OWNER/NAME`, repeated, or else `git config --local --get-all roadmap.repo`,
reads those repos through `gh -R` as one board, and output names each issue `NAME#N`, or
`OWNER/NAME#N` when two listed repos share a NAME. An `After:` may name `#N`, `NAME#N` or
`OWNER/NAME#N`. `--ignore-label LABEL`, repeated, or else `git config --local --get-all
roadmap.ignoreLabel`, leaves out every issue that carries one of those labels.

`wiki` lists Markdown pages in the wiki folder (`--wiki` or `git config roadmap.wikiPath`) changed
since `--since`, `git config roadmap.wikiLastScan` or seven days ago, leaving out pages that an open
issue or its comments already name by its path inside the wiki, in every listed repo. With no wiki
folder set it prints nothing.

Python 3.9 or later, standard library only.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import urllib.parse

GROUPS = ("Features", "Bugs", "Design", "Architecture", "Tooling", "Measurement")
REQUIRED = ("Status", "Problem", "Impact", "Solved when", "Budget", "Run")
OPTIONAL = ("Serves", "Why now", "Out of scope", "After", "Open for spec")
# Older items chose a fix here, before jflow spec grilled the problem. It still parses, so an old
# roadmap passes `check`, and `roadmap tidy` turns it into `Open for spec` questions.
LEGACY = ("Options",)
OUTCOMES = "The desired state"  # the PRODUCT.md section whose ### headings are the outcomes
# Next up answers "where do I start". Past five lines it turns into a second backlog.
NEXT_MAX = 5

SLUG = r"[a-z0-9][a-z0-9.-]*"
ITEM_RE = re.compile(rf"^### ({SLUG}) · (\S.*)$")
NEXT_RE = re.compile(rf"^\d+\. ({SLUG}) · (\S.*)$")
# A field is a list line with a bold label: "- **Problem:** text". The plain "Problem: text" of older
# roadmaps still parses, but it renders as one paragraph, so `check` reports it as stale.
FIELD_RE = re.compile(r"^- \*\*([A-Z][a-z]*(?: [a-z]+)*):\*\* (.*)$")
PLAIN_FIELD_RE = re.compile(r"^([A-Z][a-z]*(?: [a-z]+)*): (.*)$")
STATUS_RE = re.compile(r"^(open|started|blocked: \S.*|done \d{4}-\d{2}-\d{2} [0-9a-f]{7,40})$")
SECTION_RE = re.compile(r"^## (.+?)\s*$")


class Roadmap:
    def __init__(self):
        self.next = []  # (line number, slug)
        self.items = {}  # slug -> dict(line, group, fields)
        self.errors = []
        self.stale = []
        self.plain = []  # slugs whose fields are plain lines


def parse(text):
    rm = Roadmap()
    section = None
    item = None
    last_field = None
    seen_next = False
    for n, line in enumerate(text.splitlines(), 1):
        m = SECTION_RE.match(line)
        if m:
            section, item, last_field = m.group(1), None, None
            if section == "Next up":
                seen_next = True
            elif section not in GROUPS:
                rm.errors.append(f"line {n}: section '## {section}' is not a group; groups: {', '.join(GROUPS)}")
            elif not seen_next:
                rm.errors.append(f"line {n}: '## {section}' comes before '## Next up'")
            continue
        if section == "Next up":
            m = NEXT_RE.match(line)
            if m:
                rm.next.append((n, m.group(1)))
            elif line.strip() and not line.startswith("  "):
                rm.errors.append(f"line {n}: Next up lines read '1. SLUG · why it is next'")
            continue
        if section not in GROUPS:
            continue  # preamble or an unknown section, already reported
        if line.startswith("### "):
            m = ITEM_RE.match(line)
            if not m:
                rm.errors.append(f"line {n}: item headings read '### SLUG · outcome', with a kebab-case slug")
                item = None
                continue
            slug = m.group(1)
            if slug in rm.items:
                rm.errors.append(f"line {n}: slug '{slug}' is used twice, first at line {rm.items[slug]['line']}")
            item = {"line": n, "group": section, "fields": {}}
            rm.items[slug] = item
            last_field = None
            continue
        if item is None or not line.strip():
            continue
        if line.startswith("  ") and last_field:
            item["fields"][last_field] += " " + line.strip()
            continue
        m = FIELD_RE.match(line)
        if not m:
            m = PLAIN_FIELD_RE.match(line)
            if m and m.group(1) in REQUIRED + OPTIONAL + LEGACY and slug not in rm.plain:
                rm.plain.append(slug)
        if m and m.group(1) in REQUIRED + OPTIONAL + LEGACY:
            last_field = m.group(1)
            item["fields"][last_field] = m.group(2).strip()
        else:
            rm.errors.append(f"line {n}: unknown item line; fields read '- **Field:** value', fields: {', '.join(REQUIRED + OPTIONAL)}")
    if not seen_next:
        rm.errors.append("no '## Next up' section")
    if rm.plain:
        rm.stale.append(f"{len(rm.plain)} items write fields as plain lines, which render as one paragraph; "
                        f"write '- **Field:** value' (first: {rm.plain[0]})")
    return rm


def archive_slugs(path):
    stem, ext = os.path.splitext(path)
    archive = f"{stem}_ARCHIVE{ext}"
    if not os.path.exists(archive):
        return set()
    with open(archive, encoding="utf-8") as f:
        return {m.group(1) for m in (ITEM_RE.match(line) for line in f) if m}


def done(item):
    return item["fields"].get("Status", "").startswith("done ")


def after(item):
    raw = item["fields"].get("After", "none")
    return [] if raw.strip() == "none" else [s.strip() for s in raw.split(",") if s.strip()]


def check_items(rm, archived):
    for slug, item in rm.items.items():
        where = f"line {item['line']} {slug}"
        for field in REQUIRED:
            if not item["fields"].get(field):
                rm.errors.append(f"{where}: missing '{field}:'")
        status = item["fields"].get("Status")
        if status and not STATUS_RE.match(status):
            rm.errors.append(f"{where}: Status reads open, started, 'blocked: why' or 'done YYYY-MM-DD SHA'")
        for dep in after(item):
            if dep not in rm.items and dep not in archived:
                rm.errors.append(f"{where}: After names '{dep}', which is in neither the roadmap nor its archive")
        if "Options" in item["fields"]:
            rm.stale.append(f"{where}: 'Options:' picks a fix before jflow spec; make its ideas 'Open for spec' questions")
        if done(item):
            rm.stale.append(f"{where}: done, move it to the archive")


def check_next(rm):
    if len(rm.next) > NEXT_MAX:
        rm.errors.append(f"Next up holds {len(rm.next)} items; at most {NEXT_MAX}")
    earlier = set()
    for n, slug in rm.next:
        item = rm.items.get(slug)
        if item is None:
            rm.errors.append(f"line {n}: Next up names '{slug}', which is not an item")
            continue
        if done(item):
            rm.stale.append(f"line {n}: Next up names '{slug}', which is done")
        for dep in after(item):
            dep_item = rm.items.get(dep)
            if dep_item and not done(dep_item) and dep not in earlier:
                rm.stale.append(f"line {n}: '{slug}' waits for '{dep}', which is open and not earlier in Next up")
        earlier.add(slug)


def run_status(repo, slug):
    """'done', 'started' or None, from the repo's jflow run folder for this slug."""
    spec = os.path.join(repo, ".jflow", slug, "spec.md")
    if not os.path.exists(spec):
        return None
    with open(spec, encoding="utf-8") as f:
        head = f.read(2000)  # Status sits in the first lines; 2 KB is well past it
    return "done" if re.search(r"^Status: done\b", head, re.M) else "started"


def product_headings(path):
    """(every heading, the outcomes under OUTCOMES) of PRODUCT.md, lower-cased; None when it is missing."""
    if not os.path.exists(path):
        return None
    headings, outcomes, in_outcomes = set(), [], False
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = re.match(r"^(#{1,6}) (.+?)\s*$", line)
            if not m:
                continue
            level, text = len(m.group(1)), m.group(2)
            headings.add(text.lower())
            if level <= 2:
                in_outcomes = level == 2 and text == OUTCOMES
            elif level == 3 and in_outcomes:
                outcomes.append(text)
    return headings, outcomes


def check_product(rm, path):
    found = product_headings(path)
    if found is None:
        rm.stale.append(f"no {os.path.basename(path)} beside the roadmap: the bootstrap skill writes one")
        return
    headings, outcomes = found
    served = set()
    for slug, item in rm.items.items():
        serves = item["fields"].get("Serves")
        if not serves:
            rm.errors.append(f"line {item['line']} {slug}: missing 'Serves:', the PRODUCT.md outcome it moves")
        elif serves.lower() not in headings:
            rm.errors.append(f"line {item['line']} {slug}: Serves '{serves}' is not a heading in PRODUCT.md")
        elif not done(item):
            served.add(serves.lower())
    for outcome in outcomes:
        if outcome.lower() not in served:
            rm.stale.append(f"PRODUCT.md outcome '{outcome}' has no open item")


def check_repos(rm, repos):
    for repo in repos:
        if not os.path.isdir(repo):
            rm.errors.append(f"--repo {repo}: no such folder")
            continue
        name = os.path.basename(os.path.abspath(repo))
        for slug, item in rm.items.items():
            state = run_status(repo, slug)
            status = item["fields"].get("Status", "")
            if state == "done" and not done(item):
                rm.stale.append(f"line {item['line']} {slug}: its jflow run in {name} is done, the item says '{status}'")
            elif state == "started" and status == "open":
                rm.stale.append(f"line {item['line']} {slug}: its jflow run in {name} has started, the item says 'open'")


IN_FLIGHT = ("ready-for-agent", "in-progress", "needs-human")
ISSUE_FIELDS = ("Problem", "Solved when")
# A Next issue is about to steer a jflow spec, so it also says who it helps, what it moves or
# challenges, what it rests on and how sure it is. Backlog issues may stay rough.
NEXT_FIELDS = ("Helps", ("Moves", "Challenges"), "Grounded in", "Confidence", "Order")
CONFIDENCE_RE = re.compile(r"(?i)^(high|medium|low)\b")


REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
# An After reference: "#12", "beta#12" or "owner/beta#12".
REF_RE = re.compile(r"(?:([A-Za-z0-9_.-]+)/)?([A-Za-z0-9_.-]+)?#(\d+)")


def git_config(key):
    r = subprocess.run(["git", "config", "--local", "--get", key], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def git_config_all(key):
    try:
        r = subprocess.run(["git", "config", "--local", "--get-all", key], capture_output=True, text=True)
    except FileNotFoundError:  # no git means no repo-local setting
        return []
    return [v.strip() for v in r.stdout.splitlines() if v.strip()] if r.returncode == 0 else []


def gh_json(args, repo=None):
    """Parsed JSON from a read-only gh call; exits with one line naming the cause when gh fails."""
    try:
        r = subprocess.run(["gh", *args], capture_output=True, text=True)
    except FileNotFoundError:
        sys.exit("error: gh is not installed or not on PATH")
    if r.returncode != 0:
        first = next((l.strip() for l in r.stderr.splitlines() if l.strip()), f"exit {r.returncode}")
        sys.exit(f"error: gh failed{' on ' + repo if repo else ''}: {first}")
    return json.loads(r.stdout)


def repo_list(flags):
    """The OWNER/NAME repos to read: the --repo flags, else roadmap.repo; [] means the current repo."""
    repos, source = (flags, "--repo") if flags else (git_config_all("roadmap.repo"), "roadmap.repo")
    for repo in repos:
        if not REPO_RE.match(repo):
            sys.exit(f"error: {source} {repo} is not OWNER/NAME")
    # GitHub repo names ignore case, so A/Beta and a/beta are one repo; the first spelling stays.
    return list({r.lower(): r for r in reversed(repos)}.values())[::-1]


def current_repo():
    """OWNER/NAME of the repo gh reads with no -R, found as gh finds it: GH_REPO, then the remote
    `gh repo set-default` marked, then the remotes upstream, github and origin, then any other.
    None when there is none to read."""
    slug = lambda url: (re.search(r"([^/:]+/[^/]+?)(?:\.git)?/?$", url.strip()) or [None, None])[1]
    if os.environ.get("GH_REPO"):
        return slug(os.environ["GH_REPO"])
    try:
        r = subprocess.run(["git", "config", "--local", "--get-regexp", r"^remote\..*\.(url|gh-resolved)$"],
                           capture_output=True, text=True)
    except FileNotFoundError:
        return None
    urls, chosen = {}, None
    for line in r.stdout.splitlines():
        name, _, value = line.partition(" ")
        remote, field = name[len("remote."):].rsplit(".", 1)
        if field == "url":
            urls[remote] = value
        else:
            chosen = (remote, value)
    if chosen:
        return slug(urls.get(chosen[0], "")) if chosen[1] == "base" else slug(chosen[1])
    ranked = [n for n in ("upstream", "github", "origin") if n in urls] + list(urls)
    return slug(urls[ranked[0]]) if ranked else None


def open_issues(repos, ignore, fields="number,title,labels,body"):
    """Open issues of every repo, read before anything prints, each tagged with its repo and its name
    in output; issues with an ignored label are left out."""
    names = [r.split("/")[1].lower() for r in repos]
    issues = []
    for index, repo in enumerate(repos or [None]):
        args = ["issue", "list", "--state", "open", "--limit", "1000", "--json", fields]
        for issue in gh_json(args + (["-R", repo] if repo else []), repo):
            if ignore & {l["name"] for l in issue.get("labels", [])}:
                continue
            prefix = "" if repo is None else repo if names.count(names[index]) > 1 else names[index]
            issue.update(_repo=repo and repo.lower(), _index=index, _ref=f"{prefix}#{issue['number']}")
            issues.append(issue)
    return issues


def key(issue):
    return issue["_repo"], issue["number"]


def after_keys(issue, repos, here):
    """The (repo, number) of each issue the After field names, when it is a repo this run reads.
    With no repos listed, `here` is the OWNER/NAME gh reads; when that is unknown too, every
    reference counts as the current repo's."""
    keys = []
    for owner, name, num in REF_RE.findall(field_value(issue.get("body"), "After") or ""):
        pool = [r.lower() for r in repos or ([here] if here else [])]
        if not name or not pool:
            keys.append((issue["_repo"], int(num)))
            continue
        ref = f"{owner}/{name}".lower() if owner else name.lower()
        found = [r for r in pool if r == ref or (not owner and r.split("/")[1] == ref)]
        if len(found) == 1:
            keys.append((found[0] if repos else None, int(num)))
    return keys


def board(issues):
    """(Next, In flight, Backlog) lists of issues, by label, by repo, lowest number first."""
    nxt, flight, backlog = [], [], []
    for issue in sorted(issues, key=lambda i: (i["_index"], i["number"])):
        labels = {l["name"] for l in issue.get("labels", [])}
        if labels & set(IN_FLIGHT):
            flight.append(issue)
        elif "next" in labels:
            nxt.append(issue)
        else:
            backlog.append(issue)
    return nxt, flight, backlog


def has_field(body, field):
    # "Problem:", "- **Problem:** x" and a "## Problem" heading all count.
    return re.search(rf"(?im)^[\s#>*-]*\**{re.escape(field)}\**\s*(:|$)", body or "") is not None


def field_value(body, field):
    """The text after 'Field:' on its line, or the next non-blank line under a '## Field' heading."""
    lines = (body or "").splitlines()
    for i, line in enumerate(lines):
        m = re.match(rf"(?i)^[\s#>*-]*\**{re.escape(field)}\**\s*(?::\**\s*(.*)|$)", line)
        if m and m.group(1) is not None:
            return m.group(1).strip()
        if m and line.lstrip().startswith("#"):
            value = next((l.strip() for l in lines[i + 1:] if l.strip()), "")
            return "" if value.startswith("#") else value
    return None


def order(issue, top=NEXT_MAX):
    """The card's place in Next, a whole number from 1 to top, or None."""
    words = (field_value(issue.get("body"), "Order") or "").split()
    if words and re.fullmatch(r"\d+", words[0]) and 1 <= int(words[0]) <= top:
        return int(words[0])
    return None


def next_order(nxt):
    """Next issues in the order to start them: by Order, then issue number; unordered ones last."""
    # GitHub mode has no cap on Next, so a batch past NEXT_MAX numbers up to its own size.
    top = max(NEXT_MAX, len(nxt))
    return sorted(nxt, key=lambda i: (order(i, top) is None, order(i, top) or 0, i["_index"], i["number"]))


def next_findings(nxt, backlog, repos):
    stale, seen, top = [], {}, max(NEXT_MAX, len(nxt))
    ordered = next_order(nxt)
    position = {key(i): n for n, i in enumerate(ordered)}
    waiting = {key(i): i for i in backlog}
    here = None if repos else current_repo()
    for issue in ordered:
        body, num = issue.get("body"), issue["_ref"]
        missing = []
        for f in NEXT_FIELDS:
            alts = f if isinstance(f, tuple) else (f,)
            if not any(field_value(body, a) for a in alts):  # an empty field counts as missing
                missing.append(" or ".join(repr(a + ":") for a in alts))
        if missing:
            stale.append(f"{num}: in Next but body has no {', '.join(missing)}")
        conf = field_value(body, "Confidence")
        if conf and not CONFIDENCE_RE.match(conf):
            stale.append(f"{num}: Confidence '{conf}' is not High, Medium or Low")
        rank = order(issue, top)
        if rank is None and field_value(body, "Order"):
            stale.append(f"{num}: Order '{field_value(body, 'Order')}' is not a whole number from 1 to {top}")
        elif rank in seen:
            stale.append(f"{num}: Order {rank} is also {seen[rank]}'s; give each Next issue its own")
        elif rank is not None and rank > len(nxt):
            stale.append(f"{num}: Order {rank} is past the {len(nxt)} issues in Next; number Next from 1")
        elif rank is not None:
            seen[rank] = num
        for dep in after_keys(issue, repos, here):
            if position.get(dep, -1) > position[key(issue)]:
                ref = ordered[position[dep]]["_ref"]
                stale.append(f"{num}: After {ref}, but Next starts {ref} later; raise its Order")
            elif dep in waiting:
                ref = waiting[dep]["_ref"]
                stale.append(f"{num}: After {ref}, which waits in Backlog; promote it to Next or move {num} out")
    return stale


def github_next(issues):
    nxt, _, backlog = board(issues)
    nxt = next_order(nxt)
    for title, group in (("Next", nxt), ("Backlog", backlog)):
        print(f"{title}:")
        if not group:
            print("  none")
        for issue in group:
            print(f"  {issue['_ref']} · {issue['title']}")
    return 0


def github_check(issues, product, repos):
    nxt, flight, backlog = board(issues)
    stale = []
    for issue in flight:
        if "next" in {l["name"] for l in issue.get("labels", [])}:
            stale.append(f"{issue['_ref']}: in flight but still labelled 'next'; remove the label")
    has_product = os.path.exists(product)
    # A `todo` Backlog issue is a one-line scratchpad idea, so it needs no item fields until it joins Next.
    rough = [i for i in backlog if "todo" not in {l["name"] for l in i.get("labels", [])}]
    for issue in nxt + rough:
        # A card that challenges PRODUCT.md is evidence for `bootstrap update`, so it serves no outcome.
        challenges = ("challenges" in {l["name"] for l in issue.get("labels", [])}
                      and has_field(issue.get("body"), "Challenges"))
        fields = ISSUE_FIELDS + (("Serves",) if has_product and not challenges else ())
        missing = [f for f in fields if not has_field(issue.get("body"), f)]
        if missing:
            stale.append(f"{issue['_ref']}: body has no {', '.join(repr(f + ':') for f in missing)}")
    stale += next_findings(nxt, backlog, repos)
    for line in stale:
        print(f"stale: {line}")
    return 0


def wiki_refs(text):
    """Every path a text could name a page by: link targets, `code` spans and words, URL-decoded."""
    # A link target is "<any text>" or runs to the first space, where a "title" may follow.
    raw = [a or b for a, b in re.findall(r"\]\(\s*(?:<([^>]+)>|([^)\s]+))", text)]
    raw += re.findall(r"`([^`]+)`", text)
    raw += [w.lstrip("([<\"'*").rstrip(")]>\"'.,;:!?*") for w in text.split()]
    # A URL's ?query and #anchor are not part of the page's path.
    return {re.split(r"[?#]", urllib.parse.unquote(r))[0].strip().removeprefix("./") for r in raw}


def wiki_scan(path, since, repos, ignore):
    path = path or git_config("roadmap.wikiPath")
    if not path:
        return 0
    if not os.path.isdir(path):
        sys.exit(f"error: wiki folder {path} does not exist")
    since = since or git_config("roadmap.wikiLastScan")
    try:
        start = (datetime.datetime.strptime(since, "%Y-%m-%d") if since
                 else datetime.datetime.now() - datetime.timedelta(days=7)).timestamp()
    except ValueError:
        sys.exit(f"error: since date '{since}' does not read YYYY-MM-DD")
    pages = []
    for root, _, files in os.walk(path):
        for name in files:
            full = os.path.join(root, name)
            if name.endswith(".md") and os.path.getmtime(full) >= start:
                pages.append(os.path.relpath(full, path))
    if not pages:
        return 0
    texts = []
    for issue in open_issues(repos, ignore, "number,labels,body,comments"):
        texts += [issue.get("body") or ""] + [c.get("body") or "" for c in issue.get("comments", [])]
    refs = set()
    for text in texts:
        refs.update(wiki_refs(text))
    base = os.path.basename(os.path.abspath(path))
    for page in sorted(pages):
        rel = page.replace(os.sep, "/")
        if rel not in refs and not any(r == f"{base}/{rel}" or r.endswith(f"/{base}/{rel}") for r in refs):
            print(page)
    return 0


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError as e:
        sys.exit(f"error: cannot read {path}: {e.strerror}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check a roadmap file.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("file", nargs="?")
    c.add_argument("--repo", action="append", default=[])
    c.add_argument("--product")
    c.add_argument("--github", action="store_true")
    nx = sub.add_parser("next")
    nx.add_argument("file", nargs="?")
    nx.add_argument("--github", action="store_true")
    w = sub.add_parser("wiki")
    w.add_argument("--wiki")
    w.add_argument("--since")
    for p in (c, nx, w):
        p.add_argument("--ignore-label", action="append", default=[])
    for p in (nx, w):
        p.add_argument("--repo", action="append", default=[])
    args = ap.parse_args(argv)
    ignore = set(args.ignore_label or git_config_all("roadmap.ignoreLabel"))

    if args.cmd == "wiki":
        return wiki_scan(args.wiki, args.since, repo_list(args.repo), ignore)
    # A FILE named on the command line always means file mode, unless --github overrides it.
    if args.github or (args.file is None and git_config("jflow.mode") == "github"):
        repos = repo_list(args.repo)  # in GitHub mode --repo names OWNER/NAME, not a local folder
        if args.cmd == "next":
            return github_next(open_issues(repos, ignore))
        return github_check(open_issues(repos, ignore), args.product or "PRODUCT.md", repos)

    args.file = args.file or "ROADMAP.md"
    rm = parse(load(args.file))
    if args.cmd == "next":
        if not rm.next:
            print("Next up is empty")
        for i, (_, slug) in enumerate(rm.next, 1):
            item = rm.items.get(slug)
            status = item["fields"].get("Status", "?") if item else "not an item"
            print(f"{i}. {slug} · {status}")
        return 0

    check_items(rm, archive_slugs(args.file))
    check_next(rm)
    check_repos(rm, args.repo)
    check_product(rm, args.product or os.path.join(os.path.dirname(os.path.abspath(args.file)), "PRODUCT.md"))
    for line in rm.errors:
        print(f"error: {line}")
    for line in rm.stale:
        print(f"stale: {line}")
    return 1 if rm.errors else 0


if __name__ == "__main__":
    sys.exit(main())
