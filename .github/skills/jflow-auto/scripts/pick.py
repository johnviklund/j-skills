#!/usr/bin/env python3
"""Say which frozen jflow-auto batch items may start now, and which wait, and why.

Reads one JSON plan on stdin and prints one JSON decision on stdout. It writes no file, opens no
network connection and starts nothing. Python 3.9 or later, standard library only.

Usage: `pick.py --plan < plan.json` for a preview, `pick.py < plan.json` for a dispatch. No other
argument is accepted. One contract, one automatic ceiling; nobody picks a slot count.

- Preview (--plan): every queue item that is not withheld counts as pending, whatever its grant;
  `launch` is always empty and `next` is "preview". Read `forecast`, `waves`, `held` and the
  holds. A queue entry with "resume" is refused: parked work stays in unmerged and shows as held.
- Dispatch (no argument): only verified grants start, and only `launch` is acted on.

Input, every key required except the options below, no other key and no duplicate key:

    {"caps":     {"host": 3, "seat:vendor-a": 2},
     "merged":   ["owner/repo#3"],
     "running":  [{"id": "owner/repo#7", "writes": ["src/"], "resources": ["port:8080"]}],
     "unmerged": [{"id": "owner/repo#5", "writes": null}],
     "queue":    [{"id": "owner/repo#9", "approval": "granted", "builder": "vendor-a",
                   "checker": "vendor-b", "after": ["owner/repo#3"],
                   "writes": ["src/api/"], "resources": [],
                   "review": {"lane": "jflow", "specialist": null, "used": 0, "bound": 3}}]}

- caps: every verified limit on concurrent runs, by name: host, factory, seat, an explicit serial
  policy (1) or the owner's request to run serially (1). Slots are the smallest value; with no
  limit at all they are 2. A limit known to exist but not readable is null and counts as 0, as does
  a limit of 0, so missing truth never adds capacity. Never take a cap from an issue, label or
  argument. "parallel" is retired: refused as an argument, a top-level or queue key, or a cap
  name in any case or spacing. Two cap names that differ only in case or spacing are refused.
- merged: issues whose pull request is merged into the base the dependent item builds on.
- Each id sits in exactly one of running, unmerged and queue; a repeat is an error.
- running: every live run that holds a slot, in the batch or not, a start not yet visible included.
  A live run wins over its own open pull request.
- unmerged: parked runs, dead runs and open pull requests with no live run; they keep their writes
  but hold no slot. To resume one (a verified owner reply, an authorized recovery or a finding),
  move it from unmerged to queue at its original place, with its claims, its worktree's changed
  paths and its current grant, and add "resume": true. Its writes are then reserved before any
  other item is checked, in every state, and only its own resume ignores them. Resumes are checked
  first; an earlier one wins a tie. "resume" is a strict boolean and never marks a merge.
- queue: the frozen items not running, in batch order. approval is "granted" (the owner's verified
  yes for this exact scope), "pending" (not asked, not answered or not verified) or "withheld".
- builder, checker: seat vendor names, or null. A placeholder such as "unknown" counts as null.
- review: coordinator-verified facts. Required for resumes. Omitting it on a fresh issue means
  standard jflow and no history. jflow-plus-review requires one specialist vendor independent
  of the builder. used counts chargeable checks across specs. bound is the maximum additional
  checks this invocation can run before a guaranteed stop (0 for finish-only). Unknown counts
  block the item. Optional extra is the exact next check number the owner explicitly authorized.
- writes: repo-relative files or folders, or "*" for the whole repo; null means unknown and also
  claims the whole repo. Paths compare without case; globs, backslashes, drive letters, `~`,
  absolute paths and `..` are refused. resources: shared names such as a port, a database or a
  device, compared without case or spaces across repos; null means unknown and clashes with every
  other run that holds a slot.

Output:

    {"slots": 1, "limited_by": "seat:vendor-a", "free": 1, "launch": [...], "held": [...],
     "next": "launch" | "wait" | "stop" | "preview",
     "items": [{"id", "state", "reason"}], "forecast": [...same shape...], "waves": [[...], ...]}

- slots, limited_by: the ceiling and the cap that set it, or "default" for the fallback of 2.
- launch: the starts or resumes permitted now, in batch order. Only granted items appear here.
- held: unmerged ids, parked or in review; they hold their writes until merged or resumed.
- next: "launch" the list; "wait" for a running run to exit; "stop" when every remaining item
  needs the owner or a merge, so report and end the turn instead of polling; "preview" always
  with --plan, which never says to launch or wait.
- items, in batch order, state one of: launch, slot (waits for a free slot), conflict (overlaps
  running, parked, in-review or earlier batch work), dependency (waits for a merge), approval
  (pending), withheld (out of the batch, holds nothing), blocked (seat, cycle, unknown
  dependency, or a dependency on a later batch item, which needs reordering; needs the owner).
- forecast: tentative only, never a grant. The same states as if every pending item were granted.
- waves: tentative only, never a grant. waves[0] is what would start now if every pending item
  were granted; each later wave assumes the work before it merged.

Holds: an item that waits keeps its place only when it is granted, has its seats and every
dependency is merged, live or itself granted; it then holds its writes, never its resources, so a
grant waiting on a merge never blocks other repos. Whatever depends on a withheld or blocked item
is blocked too, to a fixed point, and holds nothing. A pending, withheld or blocked item never holds
up independent work.

Exit 0 with a decision. Exit 2 with one `error:` line on stderr and nothing on stdout on input
that is not strict UTF-8 JSON, too large, too deep or carrying a number over six digits, or has an
unknown, missing or duplicate key, a wrong type, a malformed or repeated id, or an unsafe path.
"""
import json
import re
import sys
import unicodedata

MAX_BYTES = 1 << 20
DEFAULT_SLOTS = 2  # the conservative total when no verified limit exists
RETIRED = {"parallel": "slots are automatic now; put verified limits in caps"}
USAGE = "usage: pick.py [--plan] < plan.json"
OWNER = r"[A-Za-z0-9][A-Za-z0-9-]{0,38}"
REPO = r"(?!\.\.?#)[A-Za-z0-9_.-]{1,100}"
ID_RE = re.compile(rf"{OWNER}/{REPO}#[1-9][0-9]{{0,9}}")  # always fullmatch, never match
VENDOR_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
PLACEHOLDERS = {"unknown", "none", "null", "nil", "na", "n-a", "tbd", "todo", "unset", "missing",
                "any", "default", "placeholder", "vendor", "same", "auto", "x"}
GLOB = set("*?[]{}")
APPROVALS = ("granted", "pending", "withheld")
IDS, PATHS, NAMES, VENDOR, CAPS = "ids", "paths", "names", "vendor", "caps"
SHAPES = {
    "plan": {"caps": CAPS, "merged": IDS, "running": list, "unmerged": list,
             "queue": list},
    "running": {"id": str, "writes": PATHS, "resources": NAMES},
    "unmerged": {"id": str, "writes": PATHS},
    "queue": {"id": str, "approval": str, "builder": VENDOR, "checker": VENDOR, "after": IDS,
              "writes": PATHS, "resources": NAMES},
}
OPTIONAL = {"queue": {"resume": bool, "review": dict}}


class PlanError(Exception):
    pass


def no_duplicates(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise PlanError(f"duplicate key {k!r}")
        obj[k] = v
    return obj


def no_constant(name):
    raise PlanError(f"{name} is not a number")


def small_int(digits):
    if len(digits.lstrip("-")) > 6:
        raise PlanError(f"number {digits[:12]}... is too large")
    return int(digits)


def load(raw):
    if len(raw) > MAX_BYTES:
        raise PlanError(f"input is over {MAX_BYTES} bytes")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        raise PlanError(f"input is not UTF-8: {e.reason}") from None
    try:
        return json.loads(text, object_pairs_hook=no_duplicates, parse_constant=no_constant,
                          parse_int=small_int)
    except json.JSONDecodeError as e:
        raise PlanError(f"input is not JSON: {e.msg} at line {e.lineno}") from None
    except ValueError as e:
        raise PlanError(f"input is not valid: {e}") from None
    except RecursionError:
        raise PlanError("input is nested too deep") from None


def strings(v, at, nullable):
    if v is None and nullable:
        return None
    if not isinstance(v, list) or not all(isinstance(s, str) and s for s in v):
        raise PlanError(f"{at}: expected a list of non-empty strings" + (" or null" if nullable else ""))
    for s in v:
        if any(ord(c) < 32 or ord(c) == 127 for c in s):
            raise PlanError(f"{at}: {s!r} holds a control character")
    return v


def shaped(obj, kind, where):
    """obj, after checking it has exactly the keys of SHAPES[kind], each of the right type."""
    if not isinstance(obj, dict):
        raise PlanError(f"{where}: expected an object")
    shape, extra = SHAPES[kind], OPTIONAL.get(kind, {})
    for k in sorted(obj):
        if k in RETIRED:
            raise PlanError(f"{where}: {k!r} is retired: {RETIRED[k]}")
        if k not in shape and k not in extra:
            raise PlanError(f"{where}: unknown key {k!r}")
        if k in extra and type(obj[k]) is not extra[k]:
            raise PlanError(f"{where}.{k}: expected {extra[k].__name__}")
    for k, want in shape.items():
        if k not in obj:
            raise PlanError(f"{where}: missing key {k!r}")
        v, at = obj[k], f"{where}.{k}"
        if want in (IDS, PATHS, NAMES):
            strings(v, at, nullable=want != IDS)
        elif want is VENDOR:
            if v is not None and not (isinstance(v, str) and v.strip()):
                raise PlanError(f"{at}: expected a vendor name or null")
        elif want is CAPS:
            if not isinstance(v, dict) or not all(
                    k2.strip() and (n is None or type(n) is int and n >= 0) for k2, n in v.items()):
                raise PlanError(f"{at}: expected names mapped to whole numbers of 0 or more, or null")
            names = ["".join(k2.split()).casefold() for k2 in v]
            for k2, name in zip(v, names):
                if name in RETIRED:
                    raise PlanError(f"{at}: cap {k2!r} is retired: {RETIRED[name]}")
                if names.count(name) > 1:
                    raise PlanError(f"{at}: cap {k2!r} repeats another name up to case or spacing")
        elif type(v) is not want:  # type(), so true never passes as an int
            raise PlanError(f"{at}: expected {want.__name__}")
    return obj


def issue_id(text, where):
    if not ID_RE.fullmatch(text):
        raise PlanError(f"{where}: {text!r} is not owner/repo#N")
    return text.lower()  # GitHub ignores case in owner and repo names


def norm_path(raw, where):
    """One canonical claim for a path, so aliases of one file compare equal."""
    if raw == "*":
        return "*"
    if "\\" in raw:
        why = "has a backslash"
    elif GLOB & set(raw):
        why = 'is a glob; write "*" for the whole repo'
    elif raw != raw.strip():
        why = "has spaces at an end"
    elif raw.startswith(("/", "~")) or re.match(r"^[A-Za-z]:", raw):
        why = "is not repo-relative"
    elif ".." in raw.split("/"):
        why = "has a '..' segment"
    else:
        parts = [p for p in raw.split("/") if p not in ("", ".")]  # a//b, ./a/ and a/./b are a/b
        return unicodedata.normalize("NFC", "/".join(parts)).casefold() if parts else "*"
    raise PlanError(f"{where}: {raw!r} {why}")


def overlap(a, b):
    return a == "*" or b == "*" or a == b or a.startswith(b + "/") or b.startswith(a + "/")


def vendor_problem(name, seat):
    if name is None:
        return f"no {seat} seat"
    v = name.strip().casefold()
    if v in PLACEHOLDERS or not VENDOR_RE.match(v):
        return f"{seat} seat {name!r} is a placeholder, not a vendor"
    return None


def review_problem(review, builder, resume):
    """Apply the issue-wide budget to the whole launch, including a Conductor auto-retry."""
    if review is None:
        return "review history required before resuming"
    if review.keys() - {"lane", "specialist", "used", "bound", "extra"}:
        return "unknown review field"
    lane, specialist = review.get("lane"), review.get("specialist")
    if lane == "jflow-plus-review":
        if not isinstance(specialist, str) or vendor_problem(specialist, "specialist"):
            return "one eligible specialist vendor required"
        if specialist.strip().casefold() == builder.strip().casefold():
            return "specialist vendor matches builder vendor"
    elif lane != "jflow" or specialist is not None:
        return "standard jflow uses only the independent checker; verify the review lane"
    used, bound = review.get("used"), review.get("bound")
    if any(type(n) is not int or n < 0 for n in (used, bound)):
        return "verify cumulative checks and the bound on new checks"
    if not resume and (used or not bound):
        return "a fresh issue starts with zero checks used and needs a check; resume existing work"
    if "extra" in review:
        extra = review["extra"]
        if type(extra) is not int or used < 3 or extra != used + 1 or bound != 1:
            return "an exception covers only the next check after the cap"
    elif bound > max(0, 3 - used):
        return f"{used} checks used across specs; launch could exceed the three-check cap"
    return None


class Claim:
    def __init__(self, cid, writes, resources, where, kind):
        self.id, self.repo, self.kind = cid, cid.split("#")[0], kind
        self.writes = None if writes is None else [norm_path(p, f"{where}.writes") for p in writes]
        if self.writes == []:
            raise PlanError(f"{where}.writes: name at least one path, \"*\", or null if unknown")
        self.resources = None if resources is None else {"".join(r.split()).casefold() for r in resources}
        if self.resources is not None and "" in self.resources:
            raise PlanError(f"{where}.resources: a name is only spaces")

    def held_as(self, kind):
        """This claim held as `waiting` (a place in line) or `existing` (work to resume): writes only."""
        held = Claim.__new__(Claim)
        held.__dict__.update(self.__dict__, kind=kind)
        return held

    def clash(self, other):
        """Why self cannot start beside other, or None."""
        where = {"running": f"running {other.id}", "unmerged": f"{other.id}, parked or in review",
                 "batch": f"{other.id}, starting now", "waiting": f"{other.id}, earlier in the batch",
                 "existing": f"{other.id}, existing work to resume"}[other.kind]
        if self.repo == other.repo:
            if self.writes is None or other.writes is None:
                who = self.id if self.writes is None else other.id
                return f"overlaps {where}: {who} writes are unknown, so it claims the repo"
            for a in self.writes:
                for b in other.writes:
                    if overlap(a, b):
                        return f"overlaps {where}: {a} and {b}"
        if other.kind in ("unmerged", "waiting", "existing"):
            return None  # only work that runs holds a resource
        if self.resources is None or other.resources is None:
            who = self.id if self.resources is None else other.id
            return f"overlaps {where}: {who} resources are unknown"
        shared = sorted(self.resources & other.resources)
        return f"overlaps {where}: both use {shared[0]}" if shared else None


def select(queue, base, merged, free, assume_granted):
    """One pass: (launch ids, item states), both in batch order.

    Resume items go first, in batch order: existing work outranks new work, and an earlier resume
    wins a tie. Each resume item reserves its writes for every later check, whatever its state;
    only its own check skips that reservation.
    """
    live = {c.id for c in base}
    eff = {q.id: "granted" if assume_granted and q.approval == "pending" else q.approval for q in queue}
    ready = {q.id for q in queue if eff[q.id] == "granted" and not q.blocked}
    changed = True
    while changed:  # an item whose dependency is not granted yet holds no place
        changed = False
        for q in queue:
            if q.id in ready and any(a not in merged | live | ready for a in q.after):
                ready.discard(q.id)
                changed = True
    held, launch, states = list(base), [], {}
    for q in [q for q in queue if q.resume] + [q for q in queue if not q.resume]:
        unmet = [a for a in q.after if a not in merged]
        if eff[q.id] == "withheld":
            state, why = "withheld", "the owner withheld it" + ("" if q.resume else "; it holds nothing")
        elif q.blocked:
            state, why = "blocked", q.blocked
        elif eff[q.id] == "pending":
            state, why = "approval", "waits for the owner's verified approval"
        elif q.id not in ready:
            dep = next(a for a in unmet if a not in live | ready)
            state, why = "dependency", f"waits for {dep}, which is not approved yet; holds nothing"
        else:
            clash = None if unmet else next(filter(None, (q.claim.clash(h) for h in held)), None)
            if unmet:
                state, why = "dependency", f"waits for {unmet[0]} to merge"
            elif clash:
                state, why = "conflict", clash
            elif free <= 0:
                state, why = "slot", "waits for a free slot"
            else:
                state, why = "launch", "may resume now" if q.resume else "may start now"
                launch.append(q.id)
                free -= 1
            if state == "launch":
                held.append(q.claim)
            elif not q.resume:
                held.append(q.claim.held_as("waiting"))  # granted and startable: keeps its place
        if q.resume:
            held.append(q.claim.held_as("existing"))  # existing work, in every state
        states[q.id] = {"id": q.id, "state": state, "reason": why}
    order = [q.id for q in queue]
    return sorted(launch, key=order.index), [states[i] for i in order]


class Item:
    pass


def plan(data, preview=False):
    shaped(data, "plan", "plan")
    slots, limited_by = ceiling(data["caps"])
    seen = {}

    def note(cid, kind, where):
        if cid in seen:
            raise PlanError(f"{where}: {cid} is also in {seen[cid]}")
        seen[cid] = kind

    merged = set()
    for n, m in enumerate(data["merged"]):
        mid = issue_id(m, f"merged[{n}]")
        note(mid, "merged", f"merged[{n}]")
        merged.add(mid)
    base = []
    for kind in ("running", "unmerged"):
        for n, e in enumerate(data[kind]):
            where = f"{kind}[{n}]"
            shaped(e, kind, where)
            cid = issue_id(e["id"], f"{where}.id")
            note(cid, kind, f"{where}.id")
            base.append(Claim(cid, e["writes"], e.get("resources", []), where, kind))
    queue = []
    for n, e in enumerate(data["queue"]):
        where = f"queue[{n}]"
        shaped(e, "queue", where)
        q = Item()
        q.id = issue_id(e["id"], f"{where}.id")
        note(q.id, "queue", f"{where}.id")
        if e["approval"] not in APPROVALS:
            raise PlanError(f"{where}.approval: expected one of {', '.join(APPROVALS)}")
        q.approval = e["approval"]
        q.after = [issue_id(a, f"{where}.after") for a in e["after"]]
        if q.id in q.after:
            raise PlanError(f"{where}.after: {q.id} cannot wait for itself")
        q.claim = Claim(q.id, e["writes"], e["resources"], where, "batch")
        q.resume, q.index = e.get("resume", False), n
        if preview and q.resume:
            raise PlanError(f"{where}.resume: --plan never resumes; keep parked work in unmerged")
        if preview and q.approval == "granted":
            q.approval = "pending"  # a preview models every live item as not yet approved
        q.blocked = vendor_problem(e["builder"], "builder") or vendor_problem(e["checker"], "checker")
        if not q.blocked and e["builder"].strip().casefold() == e["checker"].strip().casefold():
            q.blocked = "checker vendor matches builder vendor"
        if not q.blocked and (q.resume or "review" in e):
            q.blocked = review_problem(e.get("review"), e["builder"], q.resume)
        queue.append(q)

    by_id = {q.id: q for q in queue}
    live = {c.id for c in base}
    for q in queue:
        for a in q.after:
            if a in merged or a in live:
                continue
            if a not in by_id:
                q.blocked = q.blocked or f"depends on {a}, which is not merged, running, in review or in this batch"
            elif by_id[a].approval == "withheld":
                q.blocked = q.blocked or f"depends on {a}, which is withheld"
        path = cycle(q.id, by_id)
        if path:
            q.blocked = q.blocked or "dependency cycle " + " -> ".join(path)
        later = [a for a in q.after if a in by_id and by_id[a].index > q.index and not q.resume]
        if later:  # it would hold its place against its own prerequisite forever
            q.blocked = q.blocked or f"depends on {later[0]}, which comes later; reorder the batch"
    changed = True
    while changed:  # whatever waits on a blocked or withheld item is blocked too, to a fixed point
        changed = False
        for q in queue:
            for a in q.after:
                dep = by_id.get(a)
                if not q.blocked and dep and (dep.blocked or dep.approval == "withheld"):
                    q.blocked = f"depends on {a}, which is {'withheld' if dep.approval == 'withheld' else 'blocked'}"
                    changed = True

    free = max(0, slots - sum(c.kind == "running" for c in base))
    launch, items = select(queue, base, merged, free, assume_granted=False)
    now, forecast = select(queue, base, merged, free, assume_granted=True)
    waves = [now]
    done = merged | live | set(now)
    while True:
        rest = [q for q in queue if q.id not in done]
        wave, _ = select(rest, [], done, slots, assume_granted=True)
        if not wave:
            break
        waves.append(wave)
        done |= set(wave)
    nxt = ("preview" if preview else "launch" if launch else
           "wait" if any(c.kind == "running" for c in base) else "stop")
    held = [c.id for c in base if c.kind == "unmerged"]
    return {"slots": slots, "limited_by": limited_by, "free": free,
            "launch": [] if preview else launch, "held": held, "next": nxt, "items": items,
            "forecast": forecast, "waves": waves}


def ceiling(caps):
    """(slots, the cap that set them): the tightest verified limit, a null limit as 0, else 2."""
    if not caps:
        return DEFAULT_SLOTS, "default"
    name = min(caps, key=lambda k: (0 if caps[k] is None else caps[k]))
    return (0, f"{name} (unknown, so 0)") if caps[name] is None else (caps[name], name)


def cycle(start, by_id):
    """The dependency path from start back to itself through batch items, or None."""
    stack, seen = [(start, [start])], set()
    while stack:
        node, path = stack.pop()
        for a in by_id[node].after:
            if a == start:
                return path + [start]
            if a in by_id and a not in seen:
                seen.add(a)
                stack.append((a, path + [a]))
    return None


def main(argv):
    if argv not in ([], ["--plan"]):
        names = [a.lstrip("-").split("=")[0].casefold() for a in argv]
        retired = [n for n in names if n in RETIRED]
        why = f"--{retired[0]} is retired: {RETIRED[retired[0]]}" if retired else USAGE
        print(f"error: {why}", file=sys.stderr)
        return 2
    try:
        result = plan(load(sys.stdin.buffer.read()), preview=argv == ["--plan"])
    except PlanError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
