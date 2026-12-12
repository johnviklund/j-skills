"""Safety guards for jflow: gate validation, trusted decision verification, and done proof policy.

Standard library, Python 3.9+. Used by jflow.py, jflow_gh.py, jflow_local.py and conductor.py.
"""
import hashlib
import json
import os
import re
from pathlib import Path

EMPTY_CONSTRAINTS = {"", "none", "nothing", "n/a", "false", "off"}
DEFAULT_BOOKKEEPING = ("WORKLOG.md",)
DEFAULT_PROTECTED = ("PRODUCT.md", "DESIGN.md", "docs/")

# Control lines in notes that carry workflow authority.
YES_LINE_RE = re.compile(r"^[ \t]*Yes:[ \t]*([^\s·]+(?:[ \t]+check-\d+)?)", re.M | re.I)
CHECKS_ALLOWED_RE = re.compile(r"^[ \t]*Checks allowed:[ \t]*(\d+)", re.M | re.I)
LIVE_DONE_RE = re.compile(r"^[ \t]*Live done:", re.M | re.I)
WAIT_POINTS = ("approach", "gate", "done", "edits")


def constraint_value(spec, name):
    """Return the cleaned constraint value for `- <name>: ...`, or '' when absent or empty/none."""
    m = re.search(rf"^- {re.escape(name)}:[ \t]*(.*?)\.?[ \t]*$", spec or "", re.M)
    v = m[1].strip() if m else ""
    return "" if v.lower() in EMPTY_CONSTRAINTS else v


def spec_body_text(spec):
    """Spec text excluding `## Accepted`, normalized to LF and stripped of trailing whitespace."""
    norm = (spec or "").replace("\r\n", "\n")
    return re.split(r"^## Accepted[ \t]*$", norm, maxsplit=1, flags=re.M)[0].rstrip()


def spec_body_digest(spec):
    """SHA-256 hex digest of the spec body (excluding `## Accepted`)."""
    return hashlib.sha256(spec_body_text(spec).encode("utf-8")).hexdigest()


def question_digest(payload):
    """Deterministic SHA-256 hex digest of a pending question payload (dict or string)."""
    if payload is None:
        return None
    if isinstance(payload, str):
        raw = payload.replace("\r\n", "\n").strip()
    else:
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def newest_section(text, heading):
    """Return the lines of the newest `## <heading>` section in markdown text, or '' if absent."""
    lines = (text or "").replace("\r\n", "\n").splitlines()
    target = f"## {heading}"
    starts = [i for i, l in enumerate(lines) if l.strip() == target]
    if not starts:
        return ""
    start = starts[-1] + 1
    out = []
    for l in lines[start:]:
        if l.startswith("## ") or YES_LINE_RE.match(l) or CHECKS_ALLOWED_RE.match(l) or LIVE_DONE_RE.match(l):
            break
        out.append(l)
    return "\n".join(out).strip()


def validate_live_gate(spec, rows):
    """Require a valid non-none Gate constraint whenever any Proof row has Kind == 'live'."""
    has_live = any(cs[-2] == "live" for _, cs in rows.values())
    if has_live and not constraint_value(spec, "Gate"):
        return "live proof row requires a non-none Gate in Constraints"
    return None


def note_directives(text):
    """Find all control directives in a note body. Returns list of (kind, value) tuples."""
    norm = (text or "").replace("\r\n", "\n")
    found = []
    for m in YES_LINE_RE.finditer(norm):
        pt = " ".join(m.group(1).strip().lower().split())
        found.append(("yes", pt))
    for m in CHECKS_ALLOWED_RE.finditer(norm):
        found.append(("checks_allowed", int(m.group(1))))
    if LIVE_DONE_RE.search(norm):
        found.append(("live_done", True))
    return found


def validate_local_note(text):
    """Refuse worker-queued wait-point approvals in JFLOW_GH_LOCAL=1 mode; ordinary notes stay allowed."""
    for kind, val in note_directives(text):
        if kind == "yes" and val in WAIT_POINTS:
            return (f"cannot queue 'Yes: {val}' in local worker mode: wait-point approvals must come "
                    "from the host's trusted human decision channel")
    return None


def load_trusted_decisions(path):
    """Read trusted decision records from a JSONL file outside worker control."""
    if not path:
        return None
    p = Path(path)
    if not p.is_file():
        return []
    out = []
    try:
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            if isinstance(item, dict) and item.get("v") == 1:
                out.append(item)
    except (OSError, ValueError):
        return []
    return out


class DecisionStore:
    """Evaluates bound human/host decisions loaded from JFLOW_TRUSTED_DECISIONS."""

    def __init__(self, decisions, *, repo_id, nwo, target_id, spec_sha256):
        self.decisions = decisions
        self.repo_id = str(repo_id) if repo_id else ""
        self.nwo = (nwo or "").lower()
        self.target_id = str(target_id) if target_id is not None else ""
        self.spec_sha256 = spec_sha256 or ""

    def _matches_scope(self, d):
        if d.get("decision") != "approve":
            return False
        if d.get("spec_sha256") != self.spec_sha256:
            return False
        if d.get("repo_id") != self.repo_id:
            return False
        if str(d.get("target_id", "")) != self.target_id:
            return False
        if self.nwo and (d.get("nwo") or "").lower() != self.nwo:
            return False
        if not self.nwo and d.get("nwo"):
            return False
        return True

    def approved(self, action, question_sha256=None, require_human=False):
        for d in reversed(self.decisions):
            if not self._matches_scope(d):
                continue
            if d.get("action") != action:
                continue
            if require_human and d.get("source") != "human":
                continue
            if question_sha256 is not None and d.get("question_sha256") != question_sha256:
                continue
            return True
        return False

    def allowed_checks(self):
        vals = [d["allowed"] for d in self.decisions
                if self._matches_scope(d) and d.get("action") == "cap"
                and type(d.get("allowed")) is int and d["allowed"] >= 1]
        return vals[-1] if vals else None

    def accept_authorized(self, item_key, sha):
        """True if a trusted 'accept' decision authorizes accepting this item/sha."""
        kind, num = item_key
        target_label = f"{kind} {num}"
        for d in reversed(self.decisions):
            if not self._matches_scope(d) or d.get("action") != "accept":
                continue
            if d.get("source") != "human":
                continue
            items = d.get("accepted_items")
            if isinstance(items, list):
                if target_label in items or "*" in items:
                    d_sha = d.get("check_sha")
                    if not d_sha or not sha or d_sha.startswith(sha) or sha.startswith(d_sha):
                        return True
            else:
                return True
        return False


def trusted_store_from_env(real_repo, nwo, target_id, spec_sha256):
    """Build a DecisionStore when JFLOW_TRUSTED_DECISIONS is set (and NOT in worker local mode)."""
    if os.environ.get("JFLOW_GH_LOCAL") == "1":
        return None
    path = os.environ.get("JFLOW_TRUSTED_DECISIONS", "").strip()
    if not path:
        return None
    decisions = load_trusted_decisions(path)
    return DecisionStore(decisions, repo_id=real_repo, nwo=nwo, target_id=target_id, spec_sha256=spec_sha256)


def repo_common_id(git_fn, repo):
    """Canonical resolved common git dir identifying a repository across linked worktrees."""
    try:
        common = git_fn(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
        return str(Path(common).resolve())
    except Exception:
        return str(Path(repo).resolve())


def next_meta(spec_sha, qhash, bkind, ask, gate, base_sha, newest, clean, pr_hub, repo_id, target_id):
    """Structured metadata attached to `jflow.py next --json --meta` for host-side binding."""
    return {
        "spec_sha256": spec_sha,
        "question_sha256": qhash,
        "blocker_kind": bkind,
        "ask_first": ask,
        "gate": gate,
        "base_sha": base_sha,
        "checked_sha": newest["sha"] if newest else None,
        "checked_clean": bool(clean),
        "check_n": newest["n"] if newest else None,
        "nwo": pr_hub.nwo if pr_hub else None,
        "issue": pr_hub.issue if pr_hub else None,
        "pr": pr_hub.pr if pr_hub else None,
        "repo_id": repo_id,
        "target_id": target_id,
    }


def path_matches(rel_path, pattern):
    p = rel_path.lstrip("./")
    if pattern.endswith("/"):
        return p.startswith(pattern)
    return p == pattern


def classify_post_check_files(files, policy, *, edits_approved=False, file_mode=False):
    """Classify files changed after a clean check into (unverified_files, protected_violations)."""
    bookkeeping = policy.get("bookkeeping_paths", DEFAULT_BOOKKEEPING)
    protected = policy.get("protected_paths", DEFAULT_PROTECTED)
    unverified, prot_bad = [], []
    for f in files:
        if not f:
            continue
        if file_mode and f.startswith(".jflow/") and f != ".jflow/config.json":
            continue
        if any(path_matches(f, pat) for pat in protected):
            if not edits_approved:
                prot_bad.append(f)
        elif any(path_matches(f, pat) for pat in bookkeeping):
            continue
        else:
            unverified.append(f)
    return unverified, prot_bad


def parse_porcelain_paths(output):
    """Extract repo-relative paths from `git status --porcelain --untracked-files=all`."""
    paths = []
    for line in (output or "").splitlines():
        if len(line) < 4:
            continue
        raw = line[3:]
        if " -> " in raw:
            a, b = raw.split(" -> ", 1)
            for part in (a, b):
                paths.append(part.strip().strip('"'))
        else:
            paths.append(raw.strip().strip('"'))
    return [p for p in paths if p]


def relevant_dirty_files(git_fn, real_repo, policy, *, file_mode=False):
    """Return uncommitted tracked/untracked files relevant to candidate-tree validation."""
    p = git_fn(real_repo, "--no-optional-locks", "status", "--porcelain", "--untracked-files=all", check=False)
    if p.returncode != 0:
        return ["<git status failed>"]
    paths = parse_porcelain_paths(p.stdout)
    if not file_mode:
        return paths
    out = []
    for f in paths:
        if f.startswith(".jflow/") and f != ".jflow/config.json":
            continue
        out.append(f)
    return out


def _section_bullets(text, heading):
    m = re.search(rf"^## {heading}\s*$(.*?)(?=^## |\Z)", text or "", re.M | re.S)
    return [l for l in (m[1].splitlines() if m else [])
            if l.startswith("- ") and not re.match(r"- (none\.?|<none\b[^>]*>)\s*$", l, re.I)]


def _spec_proof_rows(spec_text):
    m = re.search(r"^## Proof\s*$(.*?)(?=^## |\Z)", spec_text or "", re.M | re.S)
    if not m:
        return []
    return [int(x) for x in re.findall(r"^\|\s*(\d+)\s*\|", m[1], re.M)]


def _receipt_is_clean(receipt_text, spec_rows, accepted_lines, pr_mode=True):
    """Check whether receipt_text proves every spec row with no blocking defects open."""
    sha_m = re.match(r"^# check-(\d+) @ ([0-9a-fA-F]{7,40})\b", receipt_text or "")
    if not sha_m:
        return False, None, None, "latest receipt has an invalid header"
    check_n, checked_sha = int(sha_m.group(1)), sha_m.group(2)
    verdicts = {int(r): v for r, v in re.findall(r"^\|\s*(\d+)\s*\|\s*([A-Z]+)\s*\|", receipt_text, re.M)}
    missing = [r for r in spec_rows if r not in verdicts]
    if missing:
        return False, check_n, checked_sha, f"check-{check_n} is missing proof row(s) {missing}"
    accepted_rows = set()
    accepted_defs = set()
    for l in accepted_lines:
        am = re.match(r"- (Row|Defect) (\d+) ·.*· ([0-9a-fA-F]{7,40})\s*$", l)
        if am:
            if am.group(1) == "Row":
                accepted_rows.add(int(am.group(2)))
            else:
                accepted_defs.add(am.group(2))
    defects = _section_bullets(receipt_text, "Defects")
    edge_ids = set()
    open_non_edge = []
    open_edge = []
    for d in defects:
        dm = re.match(r"- (\d+)\. (?:\[([^]]*)\]\s)?", d)
        if not dm:
            continue
        did, tag = dm.group(1), dm.group(2)
        if tag == "edge":
            edge_ids.add(did)
        if did in accepted_defs:
            continue
        if tag == "edge":
            open_edge.append(did)
        else:
            open_non_edge.append(did)
    if open_non_edge:
        return False, check_n, checked_sha, f"check-{check_n} still has open defect(s): {', '.join(open_non_edge)}"
    if open_edge and not pr_mode:
        return False, check_n, checked_sha, f"check-{check_n} still has unaccepted [edge] defect(s): {', '.join(open_edge)}"
    for r, v in verdicts.items():
        if v in ("PROVED", "ACCEPTED") or r in accepted_rows:
            continue
        if v == "BROKEN" and pr_mode:
            # Allow BROKEN in PR mode only if every referenced defect is [edge].
            row_m = re.search(rf"^\|\s*{r}\s*\|[^|]*\|([^|]*)\|", receipt_text, re.M)
            ev = row_m.group(1).strip() if row_m else ""
            refs = set(re.findall(r"defect (\d+)", ev, re.I))
            if refs and refs <= edge_ids:
                continue
        return False, check_n, checked_sha, f"check-{check_n} has unproved row {r} ({v})"
    return True, check_n, checked_sha, None


def verify_tree_against_receipt(git_fn, real_repo, checked_sha, check_n, head_sha, policy, *,
                                check_dirty=True, pr_mode=True, edits_approved=False, base_sha=None):
    """Validate candidate commit head_sha (and optional working tree) against checked_sha using policy."""
    if base_sha:
        if git_fn(real_repo, "merge-base", "--is-ancestor", base_sha, checked_sha, check=False).returncode != 0:
            return False, f"check-{check_n} commit {checked_sha[:12]} does not descend from Base {base_sha[:12]}"
    if git_fn(real_repo, "merge-base", "--is-ancestor", checked_sha, head_sha, check=False).returncode != 0:
        return False, f"check-{check_n} commit {checked_sha[:12]} is not an ancestor of candidate {head_sha[:12]}"
    diff_p = git_fn(real_repo, "diff", "--name-only", "--no-renames", f"{checked_sha}..{head_sha}", check=False)
    if diff_p.returncode != 0:
        return False, f"cannot diff {checked_sha[:12]}..{head_sha[:12]}"
    changed = [f for f in diff_p.stdout.splitlines() if f]
    unverified, prot_bad = classify_post_check_files(
        changed, policy, edits_approved=edits_approved, file_mode=not pr_mode)
    if prot_bad:
        return False, (f"protected path(s) changed after check-{check_n} @ {checked_sha[:12]} without explicit permission: "
                       f"{', '.join(prot_bad)}")
    if unverified:
        return False, (f"unverified change(s) after check-{check_n} @ {checked_sha[:12]}: "
                       f"{', '.join(unverified)}; run a new check before done/ready")
    if check_dirty:
        dirty = relevant_dirty_files(git_fn, real_repo, policy, file_mode=not pr_mode)
        if dirty:
            if pr_mode:
                return False, f"uncommitted working-tree change(s) block done/ready: {', '.join(dirty)}"
            d_unv, d_prot = classify_post_check_files(dirty, policy, edits_approved=edits_approved, file_mode=True)
            if d_prot:
                return False, f"uncommitted protected path(s) block done: {', '.join(d_prot)}"
            if d_unv:
                return False, f"uncommitted change(s) block done: {', '.join(d_unv)}"
    return True, None


def verify_done_proof_events(git_fn, real_repo, events, head_sha, policy, *,
                             check_dirty=True, pr_mode=True, edits_approved=False):
    """Validate candidate tree head_sha against the latest applicable clean receipt in GitHub events.
    Returns (ok, error_or_None, checked_sha_or_None)."""
    last_spec_idx = max((i for i, e in enumerate(events) if e[2] == "spec"), default=-1)
    if last_spec_idx < 0:
        return False, "no spec comment found", None
    spec_text = events[last_spec_idx][4]
    base_m = re.search(r"^Base:\s*(\S+)", spec_text, re.M)
    base_sha = base_m.group(1) if base_m else None
    spec_rows = _spec_proof_rows(spec_text)
    accepted_lines = [l for e in events if e[2] == "accepted" for l in e[4].splitlines() if l.startswith("- ")]
    in_scope_receipts = [e for e in events[last_spec_idx + 1:] if e[2] == "receipt"]
    if not in_scope_receipts:
        return False, "no check receipt after the latest spec; run check before done/ready", None
    newest_text = in_scope_receipts[-1][4]
    ok, check_n, checked_sha, err = _receipt_is_clean(newest_text, spec_rows, accepted_lines, pr_mode=pr_mode)
    if not ok:
        return False, err, checked_sha
    ok2, err2 = verify_tree_against_receipt(
        git_fn, real_repo, checked_sha, check_n, head_sha, policy,
        check_dirty=check_dirty, pr_mode=pr_mode, edits_approved=edits_approved, base_sha=base_sha)
    return ok2, err2, checked_sha


def verify_done_proof_local(git_fn, repo, run, head_sha, policy, *, check_dirty=True, edits_approved=False):
    """Validate candidate tree head_sha in .jflow/ file mode against the newest clean receipt."""
    spec_path = run / "spec.md"
    if not spec_path.is_file():
        return False, f"no {spec_path}", None
    spec_text = spec_path.read_text("utf-8")
    base_m = re.search(r"^Base:\s*(\S+)", spec_text, re.M)
    base_sha = base_m.group(1) if base_m else None
    spec_rows = _spec_proof_rows(spec_text)
    accepted_lines = _section_bullets(spec_text, "Accepted")
    rpaths = sorted(run.glob("receipts/check-*.md"), key=lambda p: int(re.sub(r"\D", "", p.stem) or 0))
    if not rpaths:
        return False, "no check receipt found; run check before done", None
    newest_text = rpaths[-1].read_text("utf-8")
    ok, check_n, checked_sha, err = _receipt_is_clean(newest_text, spec_rows, accepted_lines, pr_mode=False)
    if not ok:
        return False, err, checked_sha
    ok2, err2 = verify_tree_against_receipt(
        git_fn, repo, checked_sha, check_n, head_sha, policy,
        check_dirty=check_dirty, pr_mode=False, edits_approved=edits_approved, base_sha=base_sha)
    return ok2, err2, checked_sha


def validate_run(repo, run, step, *, git_fn, born_fn, receipts_of_fn, receipt_fields_fn):
    """Validate spec, check receipt, or Accepted lines. Returns list of error lines."""
    import subprocess
    errs, path = [], run / "spec.md"

    def need(ok, n, msg):
        if not ok:
            errs.append(f"{path.relative_to(repo)}:{n}: {msg}")

    def read():
        try:
            return path.read_text("utf-8")
        except (OSError, UnicodeError):
            need(False, 1, "cannot read file")
            return ""

    def sha(v, n=1):
        need(re.fullmatch(r"[0-9a-f]{7,40}", v)
             and git_fn(repo, "rev-parse", "--verify", v + "^{commit}", check=False).returncode == 0, n, "unknown commit sha")

    def body(t, h):
        on = False
        for n, l in enumerate(t.splitlines(), 1):
            if l.startswith("## "):
                on = l.strip() == "## " + h
            elif on and l.strip():
                yield n, l

    def table(lines, hdr):
        rows, seen, cols = {}, False, hdr.split("|")
        for n, l in lines:
            if not l.startswith("|"):
                continue
            cs = [c.strip() for c in re.split(r"(?<!\\)\|", l.strip())[1:-1]]
            if not seen:
                need(cs == cols, n, "expected columns " + hdr)
                seen = True
            elif all(re.fullmatch(r":?-+:?", c) for c in cs):
                continue
            elif len(cs) != len(cols) or not cs[0].isdigit():
                need(False, n, "bad table row")
            else:
                need(cs[0] not in rows, n, "duplicate row " + cs[0])
                rows[cs[0]] = (n, cs)
        need(rows, 1, "missing table rows")
        return rows

    spec = read()
    rows = table(body(spec, "Proof"), "#|Claim|Surface|Check|Pass signal|Kind|Base")
    if step == "spec":
        need(re.search(r"^Status: (ready|done)[ \t]*$", spec, re.M), 1, "invalid Status")
        base = re.search(r"^Base: (\S+)[ \t]*$", spec, re.M)
        sha(base[1] if base else "")
        for h in ("Problem", "Goals", "Non-goals", "Constraints", "Proof", "Human checks"):
            need(re.search(rf"^## {h}[ \t]*$", spec, re.M), 1, "missing section " + h)
        need(any(re.fullmatch(r"- Gate: .+", l) for _, l in body(spec, "Constraints")), 1, "missing Gate line")
        if (repo / "PRODUCT.md").exists():
            head = spec.split("\n## ")[0]
            m = re.search(r"^Serves: (.+?)[ \t]*$", head, re.M)
            outs, fence = ["none"], ""
            for l in (repo / "PRODUCT.md").read_text("utf-8").splitlines():
                f = re.match(r" {0,3}(`{3,}|~{3,}|<!--)", l)
                if fence:
                    fence *= not ("-->" in l if fence == "<!--" else re.fullmatch(rf" {{0,3}}{fence[0]}{{{len(fence)},}}\s*", l))
                elif f:
                    fence = "" if f[1] == "<!--" and "-->" in l else f[1]
                elif h := re.fullmatch(r" {0,3}###[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*", l):
                    outs.append(h[1])
            need(m and m[1] in outs, head[:m.start()].count("\n") + 1 if m else 1, "Serves names no ### outcome in PRODUCT.md")
        for n, cs in rows.values():
            k, b = cs[-2:]
            need(k in ("new", "keep", "live") and b == ("green" if k == "keep" else "red"), n, "invalid Kind or Base")
        if live_err := validate_live_gate(spec, rows):
            need(False, 1, live_err)
    elif step == "accept":
        for n, l in body(spec, "Accepted"):
            m = re.fullmatch(r'- (Row|Defect) (\d+) · .+ · ".+" · \d{4}-\d{2}-\d{2} · (\S+)', l)
            need(m, n, "invalid Accepted line")
            if m:
                sha(m[3], n)
                need(m[1] != "Row" or m[2] in rows, n, "Accepted names unknown row " + m[2])
    else:
        rs = receipts_of_fn(run)
        path = rs[-1] if rs else run / "receipts/check-N.md"
        text = read()
        m = re.match(r"# check-(\d+) @ (\S+) · .+", text)
        need(m and path.stem == "check-" + m[1], 1, "missing receipt or bad header " + path.stem)
        if m:
            sha(m[2])
        need(not path.exists() or path.stat().st_size <= 3000, 1, "receipt over 3,000 bytes")
        if len(rs) > 1:
            rel, files = os.fsencode(run.relative_to(repo).as_posix()), []
            try:
                prev = born_fn(repo, rs[-2]) or receipt_fields_fn(rs[-2])["sha"]
                files = subprocess.check_output(
                    ["git", "-C", str(repo), "diff", "--name-only", "--no-renames", "-z", f"{prev}", "HEAD"],
                    stderr=subprocess.PIPE).split(b"\0")
            except (OSError, UnicodeError):
                need(False, 1, f"cannot read {rs[-2].stem}")
            except subprocess.CalledProcessError:
                pass
            need(any(f and (not f.startswith(b".jflow/") or f in (b".jflow/config.json", rel + b"/notes.md", rel + b"/spec.md")) for f in files),
                 1, f"no new input since {rs[-2].stem}: commit code, notes.md or spec.md first")
        need(re.findall(r"^## (.+)$", text, re.M) == ["Defects", "Maybes"], 1, "missing or extra section: Defects, Maybes")
        defs = set()
        for n, l in body(text, "Defects"):
            m = re.match(r"- (\d+)\. (?:\[([^]]*)\]\s)?.+? Evidence: (.+)$", l)
            need(m and m[1] not in defs and len(m[3]) <= 240 and m[2] in (None, "use", "edge") or re.fullmatch(
                r"- (none\.?|<none[^>]*>)", l, re.I), n, "invalid defect (or repeat), tag or Evidence >240")
            defs.add(m and m[1])
        vs = table(enumerate(text.split("\n## ", 1)[0].splitlines(), 1), "#|Verdict|Evidence")
        for k in rows.keys() - vs.keys():
            need(False, 1, "missing row " + k)
        acc = {m[1] for _, l in body(spec, "Accepted") if (m := re.fullmatch(r"- Row (\d+) ·.*· [0-9a-f]{7,40}", l))}
        for k, (n, cs) in vs.items():
            _, v, ev = cs
            need(k in rows and v in ("PROVED", "BROKEN", "BLOCKED", "UNREACHABLE", "WAITING", "ACCEPTED"), n, "unknown row or verdict " + k)
            need(0 < len(ev) <= 240, n, "Evidence empty or over 240")
            if v == "BROKEN" and re.fullmatch(r"(?i)defect \d+(,\s*defect \d+)*", ev):
                for d in re.findall(r"\d+", ev):
                    need(d in defs, n, f"unknown defect {d}")
            need(v != "ACCEPTED" or k in acc, n, "row " + k + " not under Accepted")
    return errs
