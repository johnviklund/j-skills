"""Usage and routing fields for jflow.py record, and the jflow.py usage command.

A step's token counts and active time are known only after its CLI exits, so an outer runner adds
them with "usage": one run.jsonl record with step "usage" that names the step it measured. In issue
and pull request mode it is a jflow:record comment: on the pull request, or on the issue before
one exists. Flow readers count only flow steps, so a usage record never moves the run.
Standard library, Python 3.9+.
"""
import argparse
import datetime as dt
import json
import math
import re

from jflow_seats import STEPS, record_value, secret

TOKENS = ("input", "cached_input", "cache_write_input", "output")
TEXT = ("lane", "harness")
POLICIES = ("incumbent", "challenger", "fallback", "manual")
FIELDS = ("tokens", "active_seconds", *TEXT, "selection_policy")


def positive(v):
    if not re.fullmatch(r"[1-9][0-9]*", v):
        raise argparse.ArgumentTypeError("must be a positive integer")
    return int(v)


def add_flags(p):
    for k in TOKENS:
        p.add_argument("--" + k.replace("_", "-") + "-tokens", dest=k + "_tokens", metavar="N")
    p.add_argument("--active-seconds", metavar="S")
    for k in TEXT:
        p.add_argument("--" + k, type=record_value)
    p.add_argument("--selection-policy", choices=POLICIES)
    p.add_argument("--usage-json", type=record_value, metavar="FILE",
                   help="a JSON object with tokens, active_seconds, lane, harness and selection_policy")


def add_args(sub, rec):
    add_flags(rec)
    p = sub.add_parser("usage", help="record a finished step's token counts, active time and routing")
    p.add_argument("slug", type=record_value)
    p.add_argument("--step", required=True, choices=STEPS)
    p.add_argument("--n", type=positive)
    p.add_argument("--model", type=record_value)
    p.add_argument("--effort", type=record_value)
    p.add_argument("--repo", default=".")
    p.add_argument("--config")
    p.add_argument("--confirmed", action="store_true", help="GitHub mode: the human approved a public write")
    add_flags(p)


def count(v, name):
    if type(v) is not int or v < 0:
        raise SystemExit(f"{name} must be a non-negative integer")
    return v


def seconds(v):
    if type(v) not in (int, float) or not math.isfinite(v) or v < 0:
        raise SystemExit("active_seconds must be a non-negative finite number")
    return v


def text(v, name):
    if not isinstance(v, str) or not v.strip() or len(v.strip().splitlines()) != 1:
        raise SystemExit(f"{name} must be one non-empty line")
    return v.strip()


def from_file(path):
    try:
        d = json.loads(open(path, "rb").read().decode("utf-8"))
    except OSError:
        raise SystemExit("usage-json: cannot read the file")
    except ValueError:
        raise SystemExit("usage-json: not UTF-8 JSON")
    if not isinstance(d, dict):
        raise SystemExit("usage-json: must hold a JSON object")
    if secret(d):
        raise SystemExit("usage-json: secret-like value refused")
    tokens = {} if d.get("tokens") is None else d["tokens"]
    if set(d) - set(FIELDS) or not isinstance(tokens, dict) or set(tokens) - set(TOKENS):
        raise SystemExit("usage-json: unknown key or a tokens value that is not an object")
    out = {k: v for k, v in d.items() if v is not None and k != "tokens"}
    tokens = {k: count(v, f"tokens.{k}") for k, v in tokens.items() if v is not None}
    return dict(out, **({"tokens": tokens} if tokens else {}))


def fields(a):
    """The usage and routing fields of a record or usage call, checked; SystemExit names a bad one."""
    d = from_file(a.usage_json) if a.usage_json else {}
    tokens = d.pop("tokens", {})
    for k in TOKENS:
        v = getattr(a, k + "_tokens")
        if v is not None:
            tokens[k] = count(int(v) if re.fullmatch(r"[0-9]+", v) else None, f"--{k.replace('_', '-')}-tokens")
    if a.active_seconds is not None:
        v = a.active_seconds
        try:
            d["active_seconds"] = int(v) if re.fullmatch(r"[0-9]+", v) else float(v)
        except ValueError:
            d["active_seconds"] = None
    d.update({k: getattr(a, k) for k in (*TEXT, "selection_policy") if getattr(a, k) is not None})
    if "active_seconds" in d:
        seconds(d["active_seconds"])
    for k in TEXT:
        if k in d:
            d[k] = text(d[k], k)
    if d.get("selection_policy", POLICIES[0]) not in POLICIES:
        raise SystemExit("selection_policy must be one of " + ", ".join(POLICIES))
    return {k: v for k, v in dict(d, tokens=tokens).items() if v != {}}


def entry(a, repo, sha):
    use = fields(a)
    if not use:
        raise SystemExit("usage: give at least one of " + ", ".join(FIELDS))
    return {"v": 1, "step": "usage", "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "sha": sha, "for_step": a.step, **{k: getattr(a, k) for k in ("n", "model", "effort") if getattr(a, k)},
            **{k: use[k] for k in FIELDS if k in use}}
