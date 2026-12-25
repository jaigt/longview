"""`longview tracker set`: create or update one watched name in the levels file and its prose section
in one step, then run the levels-vs-prose check.

The levels file is edited as text, one key of one name's block at a time, so its comments, key order and
every other name stay as they were. The result is parsed back and compared with the intended entry before
anything is written. Both edits are checked on staged copies first; the real files are written only when
the check finds nothing new.
"""
from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import math
import os
import re
import shutil
import tempfile
import textwrap
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from .config import Config, ConfigError, load_notes_config
from .tracker import fmt_level

TYPES = ("ADD", "ENTRY")
KEY_ORDER = ("name", "type", "bucket", "sleeves", "status", "fair", "fair_label", "tiers", "markers", "no_add", "note")
BLOCK_LISTS = ("tiers", "markers")
QUOTED = ("fair_label", "note")
OWNED = ("status", "bucket / type", "tiers", "anchor")
ON_TRIP = ("- **On trip — check:** is the drop sentiment or the thesis breaking? Any filing, rating change or "
           "earnings date inside 5 trading days? Sizing headroom from the tracker.")

DESCRIPTION = """\
Create or update one name in the levels file and in its `### SYM — Name` section of the prose file,
then run the check `tracker check` runs. Nothing is written when an input is invalid or the two files
would disagree. Exit 0 when they agree, 1 when they do not, 2 on a usage error.

Arm:   --name --bucket --type --fair N --tier "NAME=LEVEL" [--tier ...] --anchor TEXT   (status: active)
Pend:  --pending --reason TEXT with --name --bucket --type; drops fair, fair_label and tiers

Updating an existing name: a flag not given keeps its current value. --tier adds a tier or changes the
level of the tier with that name; other tiers stay (--remove-tier drops one). A tier whose level changes
loses clock_reset, resolved_by and reopen_below; everything else in the entry is kept.

After a logged pass, on an existing tier (these work alone, without the flags above):
  --resolve TIER --by ENTRY --reopen-below PRICE   suspend the tier until a close <= PRICE
  --unresolve TIER                                 lift that suspension
To restart a tier's clock use `tracker reset-clock SYM TIER [--on DATE]`, which changes nothing else.

Section lines this command owns and rewrites: Status, Bucket / type, Tiers, and Anchor (rewritten only
when --anchor is given, removed when the name is pended). --note writes the Note line. An "On trip —
check" line is added when a name is armed and has none. Every other line in the section is left alone.
The section moves between `## Active` and `## Pending` with the status."""


# ----------------------------------------------------------------------------- inputs
def _number(flag: str, raw: str) -> float:
    try:
        x = float(str(raw).replace(",", "").lstrip("$"))
    except ValueError:
        raise ConfigError(f"{flag}: '{raw}' is not a number")
    if not math.isfinite(x) or x <= 0:
        raise ConfigError(f"{flag}: '{raw}' must be a positive number")
    x = round(x, 2)
    return int(x) if x.is_integer() else x


def _line(s: Optional[str]) -> Optional[str]:
    return " ".join(s.split()) if s else None


def _tier_args(items: List[str]) -> List[Tuple[str, float]]:
    out: List[Tuple[str, float]] = []
    for it in items:
        name, eq, level = it.rpartition("=")
        name = _line(name)
        if not eq or not name:
            raise ConfigError(f"--tier: '{it}' must be NAME=LEVEL, e.g. \"fat pitch=235\"")
        if name in [n for n, _ in out]:
            raise ConfigError(f"--tier: '{name}' is given twice")
        out.append((name, _number(f"--tier {name}", level)))
    return out


def _entry_link(raw: str) -> str:
    name = raw.strip().strip("[]").strip()
    name = name[:-3] if name.endswith(".md") else name
    if not name or "/" in name:
        raise ConfigError(f"--by: '{raw}' is not a journal entry file name, e.g. 2026-03-02-AAA-pass")
    return f"[[{name}]]"


def _tier_marks(sym: str, tiers: List[dict], a) -> None:
    """Apply reset-clock, --resolve and --unresolve to the named tiers, in place."""
    if (a.by or a.reopen_below) and not a.resolve:
        raise ConfigError("--by and --reopen-below go with --resolve")
    if a.resolve and not (a.by and a.reopen_below):
        raise ConfigError("--resolve needs --by and --reopen-below together")
    if a.resolve and a.resolve == a.unresolve:
        raise ConfigError(f"--resolve and --unresolve both name '{a.resolve}'")

    def tier(flag: str, raw: str) -> dict:
        name = _line(raw)
        for t in tiers:
            if t.get("name") == name:
                return t
        have = ", ".join(str(t.get("name")) for t in tiers) or "none"
        raise ConfigError(f"{flag}: {sym} has no tier named '{name}' (tiers: {have})")

    if a.reset_clock:
        t = tier("reset-clock", a.reset_clock)
        try:
            on = dt.date.fromisoformat(a.on) if a.on else dt.date.today()
        except ValueError:
            raise ConfigError(f"--on: '{a.on}' is not a date (YYYY-MM-DD)")
        if on > dt.date.today():   # a reset dated ahead would stop the clock counting until then
            raise ConfigError(f"--on: {on} is in the future; a clock is reset from today or an earlier date")
        t["clock_reset"] = on
    if a.resolve:
        t = tier("--resolve", a.resolve)
        t["resolved_by"] = _entry_link(a.by)
        t["reopen_below"] = _number("--reopen-below", a.reopen_below)
    if a.unresolve:
        t = tier("--unresolve", a.unresolve)
        t.pop("resolved_by", None)
        t.pop("reopen_below", None)


def build_entry(cfg: Config, sym: str, cur: Optional[dict], a) -> dict:
    """The name's new levels entry: the current one with the given flags applied. Raises on bad input."""
    was = None if cur is None else cur.get("status", "active")
    if a.pending and (a.fair is not None or a.tier or a.remove_tier or a.anchor):
        raise ConfigError("--pending takes --reason, not --fair, --tier, --remove-tier or --anchor")
    if a.reason and not a.pending:
        raise ConfigError("--reason goes with --pending")
    new = dict(cur or {})
    for key, val in (("name", _line(a.name)), ("type", a.type), ("bucket", a.bucket)):
        if val:
            new[key] = val
    if a.sleeves is not None:
        new["sleeves"] = [s.strip() for s in a.sleeves.split(",") if s.strip()]
    elif cur is None:
        new["sleeves"] = [next(iter(cfg.sleeves))]
    missing = [f"--{k}" for k in ("name", "bucket", "type") if not new.get(k)]
    if missing:
        raise ConfigError(f"{sym}: {'a new name' if cur is None else 'this name'} needs {', '.join(missing)}")
    if new["type"] not in TYPES:
        raise ConfigError(f"{sym}: type '{new['type']}' must be one of {', '.join(TYPES)}")
    if new["bucket"] not in cfg.buckets:
        raise ConfigError(f"{sym}: bucket '{new['bucket']}' is not defined in longview.yaml (buckets: {', '.join(cfg.buckets)})")
    if a.sleeves is not None and not new["sleeves"]:
        raise ConfigError("--sleeves: name at least one sleeve")
    for s in new.get("sleeves") or []:
        if s not in cfg.sleeves:
            raise ConfigError(f"{sym}: sleeve '{s}' is not defined in longview.yaml (sleeves: {', '.join(cfg.sleeves)})")

    marking = bool(a.reset_clock or a.resolve or a.unresolve or a.by or a.reopen_below)
    if marking and (a.pending or (cur is not None and cur.get("status", "active") != "active")):
        raise ConfigError(f"{sym}: a pending name has no tiers to mark")
    arming = a.fair is not None or bool(a.tier)
    status = "pending" if a.pending else "active" if (arming or cur is None) else was
    if cur is None or "status" in cur or status != "active":
        new["status"] = status
    if status == "pending":
        for key in ("fair", "fair_label", "tiers"):
            new.pop(key, None)
        return new

    fair_changed = False
    if a.fair is not None:
        fair = _number("--fair", a.fair)
        fair_changed = cur is None or cur.get("fair") != fair
        new["fair"], new["fair_label"] = fair, "~" + fmt_level(fair)
    tiers = [dict(t) for t in new.get("tiers") or []]
    for name in a.remove_tier:
        if _line(name) not in [t.get("name") for t in tiers]:
            raise ConfigError(f"--remove-tier: {sym} has no tier named '{name}'")
        tiers = [t for t in tiers if t.get("name") != _line(name)]
    for name, level in _tier_args(a.tier):
        at = next((i for i, t in enumerate(tiers) if t.get("name") == name), None)
        if at is None:
            tiers.append({"name": name, "level": level})
        elif tiers[at].get("level") != level:
            tiers[at] = {"name": name, "level": level}
    if marking:
        _tier_marks(sym, tiers, a)
    if tiers or "tiers" in new:
        new["tiers"] = tiers
    if (was != "active" or arming or a.remove_tier) and not ((new.get("fair") or new.get("fair_cad")) and tiers):
        raise ConfigError(f"{sym}: arming needs --fair and at least one --tier (or pend it with --pending --reason)")
    if (was != "active" or fair_changed) and not a.anchor:
        raise ConfigError(f"{sym}: --anchor is needed when a name is armed or its fair value changes (the reasoning for the number)")
    return new


# ----------------------------------------------------------------------------- levels file (text edit)
def _flow(v: Any, quote: bool = False) -> str:
    s = yaml.safe_dump(v, default_flow_style=True, allow_unicode=True, sort_keys=False, width=10 ** 9,
                       default_style='"' if quote else None).strip()
    return s[:-3].strip() if s.endswith("\n...") else s


def _rank(key: str) -> int:
    return KEY_ORDER.index(key) if key in KEY_ORDER else len(KEY_ORDER)


def _key_lines(key: str, value: Any, pad: str) -> List[str]:
    if key in BLOCK_LISTS and value and all(isinstance(x, dict) for x in value):
        return [f"{pad}{key}:"] + [f"{pad}  - {_flow(x)}" for x in value]
    return [f"{pad}{key}: {_flow(value, quote=key in QUOTED and isinstance(value, str))}"]


def _entry_lines(sym: str, entry: dict, indent: int) -> List[str]:
    pad = " " * (indent + 2)
    return [f"{' ' * indent}{_flow(sym)}:"] + [ln for k in sorted(entry, key=_rank) for ln in _key_lines(k, entry[k], pad)]


def _content(line: str) -> bool:
    s = line.strip()
    return bool(s) and not s.startswith("#")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _keep_item_lines(key: str, old_lines: List[str], value: Any, pad: str) -> List[str]:
    """`_key_lines`, except a list item that did not change keeps its old line, comment and all."""
    new = _key_lines(key, value, pad)
    if key not in BLOCK_LISTS or len(new) < 2:
        return new
    kept: Dict[str, str] = {}
    for ln in old_lines[1:]:
        if re.match(r"\s*-\s", ln):
            try:
                item = yaml.safe_load(ln.strip()[1:])
            except yaml.YAMLError:
                continue
            if isinstance(item, dict):
                kept.setdefault(_flow(item), ln)
    return new[:1] + [kept.get(_flow(x), ln) for x, ln in zip(value, new[1:])]


def _rewrite_block(block: List[str], old: dict, entry: dict) -> Optional[List[str]]:
    """Rewrite only the keys whose value changed in one name's block (`block[0]` is its `SYM:` line).
    None when the block is not laid out one key per line, so the caller re-renders it whole."""
    body = [ln for ln in block[1:] if _content(ln)]
    if not body or not re.fullmatch(r"\s*\S+\s*:\s*(#.*)?", block[0]):
        return None
    fi = _indent(body[0])
    chunks: List[Tuple[Optional[str], List[str]]] = []
    for ln in block[1:]:
        m = re.match(r"(\w+)\s*:(\s|$)", ln.strip()) if _content(ln) and _indent(ln) == fi else None
        if m:
            chunks.append((m.group(1), [ln]))
        elif chunks:
            chunks[-1][1].append(ln)
        else:
            chunks.append((None, [ln]))
    if [k for k, _ in chunks if k] != [str(k) for k in old]:
        return None
    pad = " " * fi
    out: List[Tuple[Optional[str], List[str]]] = []
    for key, lines in chunks:
        if key is None or (key in entry and entry[key] == old[key]):
            out.append((key, lines))
        elif key in entry:
            # comment lines that trail a rewritten key sit above the next key: keep them
            n = len(lines)
            while not _content(lines[n - 1]):
                n -= 1
            out.append((key, _keep_item_lines(key, lines[:n], entry[key], pad)))
            if lines[n:]:
                out.append((None, lines[n:]))
    for key in sorted((k for k in entry if k not in old), key=_rank):
        after = [i for i, (k, _) in enumerate(out) if k and _rank(k) <= _rank(key)]
        out.insert(after[-1] + 1 if after else 0, (key, _key_lines(key, entry[key], pad)))
    return [block[0]] + [ln for _, lines in out for ln in lines]


def edit_levels(text: str, sym: str, old: Optional[dict], entry: dict) -> str:
    lines = text.split("\n")
    top = next((i for i, ln in enumerate(lines) if re.match(r"names\s*:", ln)), None)
    if top is None:
        raise ConfigError("the levels file needs a `names:` mapping (use `names: {}` when nothing is tracked yet)")
    end = next((i for i in range(top + 1, len(lines)) if _content(lines[i]) and _indent(lines[i]) == 0), len(lines))
    children = [i for i in range(top + 1, end) if _content(lines[i])]
    head = re.fullmatch(r"names\s*:\s*([^#]*?)\s*(#.*)?", lines[top])
    if head is None or head.group(1) not in ("", "{}", "null", "~"):
        raise ConfigError("the levels file writes `names:` on one line; put each name on its own lines first")
    if not children:
        lines[top] = "names:" + (f"  {head.group(2)}" if head.group(2) else "")
        lines[top + 1:top + 1] = _entry_lines(sym, entry, 2)
        return "\n".join(lines)
    ci = _indent(lines[children[0]])
    key_re = re.compile(r" {%d}([\"']?)%s\1\s*:(\s|$)" % (ci, re.escape(sym)))
    k = next((i for i in children if key_re.match(lines[i])), None)
    if k is None or old is None:
        last = max(i for i in range(top + 1, end) if lines[i].strip() and _indent(lines[i]) > 0)
        lines[last + 1:last + 1] = _entry_lines(sym, entry, ci)
        return "\n".join(lines)
    body = [i for i in children if k < i < next((j for j in children if j > k and _indent(lines[j]) <= ci), end)]
    e = body[-1] + 1 if body else k + 1
    lines[k:e] = _rewrite_block(lines[k:e], old, entry) or _entry_lines(sym, entry, ci)
    return "\n".join(lines)


# ----------------------------------------------------------------------------- tier marks (text edit of one tier)
MARK_KEYS = ("clock_reset", "resolved_by", "reopen_below")
_DROP = object()


def _outside_quotes(s: str):
    """(index, char) for each character of `s` that is not inside a quoted scalar."""
    q, i = None, 0
    while i < len(s):
        c = s[i]
        if q == "'":
            if c == "'":
                if s[i + 1:i + 2] == "'":
                    i += 1
                else:
                    q = None
        elif q == '"':
            if c == "\\":
                i += 1
            elif c == '"':
                q = None
        elif c in "'\"" and (i == 0 or s[i - 1] in " \t[{,:"):
            q = c
        else:
            yield i, c
        i += 1


def _split_comment(line: str) -> Tuple[str, str]:
    """The line as (code, trailing comment with the whitespace before it)."""
    for i, c in _outside_quotes(line):
        if c == "#" and (i == 0 or line[i - 1] in " \t"):
            code = line[:i].rstrip()
            return code, line[len(code):]
    return line, ""


def _flow_maps(code: str) -> List[Tuple[int, int]]:
    """(start, end) of each outermost `{...}` in `code`, `end` at its `}`; [] when the braces do not balance."""
    out: List[Tuple[int, int]] = []
    depth, start = 0, 0
    for i, c in _outside_quotes(code):
        if c == "{":
            start = i if depth == 0 else start
            depth += 1
        elif c == "}":
            depth -= 1
            if depth < 0:
                return []
            if depth == 0:
                out.append((start, i))
    return out if depth == 0 else []


def _commas(s: str) -> List[str]:
    """`s` split at its top-level commas; joining the parts with "," gives `s` back."""
    depth, cuts = 0, [-1]
    for i, c in _outside_quotes(s):
        if c in "[{":
            depth += 1
        elif c in "]}":
            depth -= 1
        elif c == "," and depth == 0:
            cuts.append(i)
    cuts.append(len(s))
    return [s[a + 1:b] for a, b in zip(cuts, cuts[1:])]


def _edit_flow_map(inner: str, changes: Dict[str, Any]) -> Optional[str]:
    """The text between a flow mapping's braces with `changes` applied, every other byte kept."""
    core = inner.rstrip()
    parts = _commas(core)
    kvs = [re.fullmatch(r"(\s*(\w+)\s*:\s*)(.*?)(\s*)", p, re.S) for p in parts]
    if not all(kvs):
        return None
    for key, val in changes.items():
        at = next((i for i, m in enumerate(kvs) if m and m.group(2) == key), None)
        if val is _DROP:
            if at == 0:
                return None
            if at is not None:
                del parts[at], kvs[at]
        elif at is None:
            parts.append(f" {key}: {_flow(val)}")
            kvs.append(None)
        else:
            m = kvs[at]
            parts[at] = m.group(1) + _flow(val) + m.group(4)
    return ",".join(parts) + inner[len(core):]


def _edit_block_item(item: List[str], changes: Dict[str, Any]) -> Optional[List[str]]:
    """One `- key: value` block-mapping list item's lines with `changes` applied, every other line kept.
    None when a key to change does not sit on one line of its own."""
    item = list(item)
    ki = len(re.match(r"\s*-\s+", item[0]).group(0))
    for key, val in changes.items():
        at = next((j for j in range(1, len(item)) if _content(item[j]) and _indent(item[j]) == ki
                   and re.match(r"%s\s*:(\s|$)" % key, item[j].strip())), None)
        if at is None:
            if re.match(r"%s\s*:(\s|$)" % key, item[0][ki:]):
                return None
            if val is not _DROP:
                last = max(j for j in range(len(item)) if _content(item[j]))
                item.insert(last + 1, f"{' ' * ki}{key}: {_flow(val)}")
            continue
        code, comment = _split_comment(item[at])
        m = re.fullmatch(r"(\s*\w+\s*:\s+)(\S.*)", code)
        nxt = next((ln for ln in item[at + 1:] if _content(ln)), None)
        if m is None or (nxt is not None and _indent(nxt) > ki):
            return None
        if val is _DROP:
            del item[at]
        else:
            item[at] = m.group(1) + _flow(val) + comment
    return item


def _tier_slots(lines: List[str], t: int, stop: int) -> List[Tuple[Any, ...]]:
    """Each tier of the `tiers:` key at line `t` (its value ends before line `stop`), in order:
    ("flow", line, start, end) for a `{...}` mapping, ("block", first line, last line) for a block mapping."""
    slots: List[Tuple[Any, ...]] = []
    i = t
    while i < stop:
        code = _split_comment(lines[i])[0]
        off = code.index(":") + 1 if i == t else 0
        code = code[off:]
        m = re.match(r"(\s*)-\s+(?=[^\s{])", code) if i > t else None
        if m:
            di = _indent(lines[i])
            j = i + 1
            while j < stop and (not _content(lines[j]) or _indent(lines[j]) > di):
                j += 1
            last = max(x for x in range(i, j) if _content(lines[x]))
            slots.append(("block", i, last))
            i = last + 1
            continue
        slots += [("flow", i, s + off, e + off) for s, e in _flow_maps(code)]
        i += 1
    return slots


def mark_levels(text: str, sym: str, old: dict, entry: dict) -> Optional[str]:
    """The levels text with only the clock_reset / resolved_by / reopen_below keys that differ between
    `old` and `entry` edited, on their own tiers; every other byte, comments included, stays. None when
    the entry is not laid out in a way this can edit in place."""
    lines = text.split("\n")
    top = next((i for i, ln in enumerate(lines) if re.fullmatch(r"names\s*:\s*(#.*)?", ln)), None)
    if top is None:
        return None
    end = next((i for i in range(top + 1, len(lines)) if _content(lines[i]) and _indent(lines[i]) == 0), len(lines))
    children = [i for i in range(top + 1, end) if _content(lines[i])]
    if not children:
        return None
    ci = _indent(lines[children[0]])
    key_re = re.compile(r" {%d}([\"']?)%s\1\s*:\s*(#.*)?$" % (ci, re.escape(sym)))
    k = next((i for i in children if key_re.match(lines[i])), None)
    if k is None:
        return None
    body = [i for i in children if k < i < next((j for j in children if j > k and _indent(lines[j]) <= ci), end)]
    if not body:
        return None
    fi = _indent(lines[body[0]])
    t = next((i for i in body if _indent(lines[i]) == fi and re.match(r"\s*tiers\s*:(\s|$)", lines[i])), None)
    if t is None:
        return None
    stop = next((i for i in body if i > t and (_indent(lines[i]) < fi or (_indent(lines[i]) == fi
                                               and not re.match(r"\s*-(\s|$)", lines[i])))), body[-1] + 1)
    olds, news = old.get("tiers") or [], entry.get("tiers") or []
    slots = _tier_slots(lines, t, stop)
    if len(slots) != len(olds) or len(news) != len(olds):
        return None
    for slot, ot in zip(slots, olds):
        try:
            if slot[0] == "flow":
                got = yaml.safe_load(lines[slot[1]][slot[2]:slot[3] + 1])
            else:
                got = (yaml.safe_load(textwrap.dedent("\n".join(lines[slot[1]:slot[2] + 1]))) or [None])[0]
        except yaml.YAMLError:
            return None
        if got != ot:
            return None
    for slot, ot, nt in reversed(list(zip(slots, olds, news))):
        changes = {key: v for key, v in nt.items() if key not in ot or ot[key] != v}
        changes.update({key: _DROP for key in ot if key not in nt})
        if not changes:
            continue
        if not set(changes) <= set(MARK_KEYS):
            return None
        if slot[0] == "flow":
            ln, s, e = lines[slot[1]], slot[2], slot[3]
            inner = _edit_flow_map(ln[s + 1:e], changes)
            if inner is None:
                return None
            lines[slot[1]] = ln[:s + 1] + inner + ln[e:]
        else:
            item = _edit_block_item(lines[slot[1]:slot[2] + 1], changes)
            if item is None:
                return None
            lines[slot[1]:slot[2] + 1] = item
    return "\n".join(lines)


# ----------------------------------------------------------------------------- prose file
_HEADING = re.compile(r"###[ \t]+([A-Za-z0-9.\-]+)(?![\w.\-])")
_LABEL = re.compile(r"-\s+\*{0,2}([^:*\n]+?)\s*:\*{0,2}")


def _kind(item: List[str]) -> Optional[str]:
    m = _LABEL.match(item[0])
    if not m:
        return None
    label = re.sub(r"\s*/\s*", " / ", m.group(1).strip().lower())
    if label.startswith("on trip"):
        return "on trip"
    return label if label in OWNED or label == "note" else None


def _items(lines: List[str]) -> List[List[str]]:
    """Group a section body into bullets (with their indented continuation lines) and other lines."""
    items: List[List[str]] = []
    for ln in lines:
        if items and items[-1][0].startswith("- ") and ln[:1] in (" ", "\t") and ln.strip():
            items[-1].append(ln)
        else:
            items.append([ln])
    return items


def _tiers_text(entry: dict) -> str:
    fair = entry.get("fair")
    return " · ".join(f"{t['name']} ≤ {fmt_level(float(t['level']))}"
                      + (" (at fair)" if fair is not None and float(t["level"]) == float(fair) else "")
                      for t in entry.get("tiers") or [])


def _section_body(body: List[str], entry: dict, was: Optional[str], anchor: Optional[str], note: Optional[str],
                  reason: Optional[str]) -> List[str]:
    items = _items(body)
    kinds = [_kind(i) for i in items]
    have = {k: i for i, k in zip(reversed(items), reversed(kinds)) if k}
    active = entry.get("status", "active") == "active"
    owned = [[f"- **Status:** {'ACTIVE' if active else 'PENDING'}"],
             [f"- **Bucket / type:** {entry['bucket']} · {entry['type']}"]]
    if active:
        owned.append([f"- **Tiers:** {_tiers_text(entry)}"])
        label = entry.get("fair_label") or ""
        if anchor:
            stated = label and label.lstrip("~").split()[0] in anchor
            owned.append([f"- **Anchor:** {anchor}" if stated or not label else f"- **Anchor:** fair {label}: {anchor}"])
        elif "anchor" in have:
            owned.append(have["anchor"])
        if was != "active" and "on trip" not in have:
            owned.append([ON_TRIP])
    elif reason:
        owned.append([f"- **Tiers:** none yet: {reason}"])
    elif was == "pending" and "tiers" in have:
        owned.append(have["tiers"])
    else:
        raise ConfigError("--pending needs --reason (why there is no level yet)")
    first = next((i for i, k in enumerate(kinds) if k in OWNED), 0)
    before = [i for i, k in zip(items[:first], kinds[:first]) if k not in OWNED]
    after = [i for i, k in zip(items[first:], kinds[first:]) if k not in OWNED]
    out = before + owned + after
    if note:
        line = [f"- **Note:** {note}"]
        if "note" in have:
            out[next(i for i, x in enumerate(out) if x is have["note"])] = line
        else:
            out.append(line)
    return [ln for item in out for ln in item]


def _one_blank(lines: List[str], at: int) -> None:
    """Make the gap between lines[at - 1] and lines[at] exactly one blank line, in place."""
    a, b = at, at
    while a > 0 and not lines[a - 1].strip():
        a -= 1
    while b < len(lines) and not lines[b].strip():
        b += 1
    if 0 < a and b < len(lines):
        lines[a:b] = [""]


def edit_prose(text: str, heading: str, entry: dict, was: Optional[str], *, rename: bool, anchor: Optional[str],
               note: Optional[str], reason: Optional[str]) -> str:
    lines = text.split("\n")
    target = "Active" if entry.get("status", "active") == "active" else "Pending"

    def is_h2(ln: str, title: Optional[str] = None) -> bool:
        # an existing file may qualify the heading: "## Pending (armed later)"
        return ln.startswith("## ") and (title is None or re.match(rf"{title}\b", ln[3:].strip(), re.I) is not None)

    h = next((i for i, ln in enumerate(lines) if (m := _HEADING.match(ln)) and m.group(1) == heading), None)
    body: List[str] = []
    head = f"### {heading} — {entry['name']}"
    under = None
    if h is not None:
        end = next((i for i in range(h + 1, len(lines)) if lines[i].startswith("### ") or is_h2(lines[i])), len(lines))
        stop = end
        while stop > h + 1 and not lines[stop - 1].strip():
            stop -= 1
        body = lines[h + 1:stop]
        if not rename:
            head = lines[h]
        under = next((lines[i] for i in range(h, -1, -1) if is_h2(lines[i])), None)
    section = [head] + _section_body(body, entry, was, anchor, note, reason)
    if h is not None and under is not None and is_h2(under, target):
        lines[h:stop] = section
        _one_blank(lines, h + len(section))
        _one_blank(lines, h)
        return "\n".join(lines)
    if h is not None:
        del lines[h:end]
        _one_blank(lines, h)
    t = next((i for i, ln in enumerate(lines) if is_h2(ln, target)), None)
    if t is None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ["", f"## {target}", ""]
        t = len(lines) - 2
    end = next((i for i in range(t + 1, len(lines)) if is_h2(lines[i])), len(lines))
    stop = end
    while stop > t + 1 and not lines[stop - 1].strip():
        stop -= 1
    lines[stop:end] = [""] + section + [""]
    return "\n".join(lines)


# ----------------------------------------------------------------------------- command
def add_command(sub) -> None:
    p = sub.add_parser("set", help="create or update one name in the levels file and its prose section together",
                       description=DESCRIPTION, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("symbol", help="the symbol as the levels file keys it")
    p.add_argument("--name", help="company name (the section heading is `### SYM — NAME`)")
    p.add_argument("--bucket", help="a bucket from longview.yaml")
    p.add_argument("--type", type=str.upper, choices=TYPES, help="ADD = held, an add-zone watch; ENTRY = watch-only candidate")
    p.add_argument("--sleeves", help="comma-separated sleeve keys from longview.yaml (default for a new name: the first sleeve)")
    p.add_argument("--fair", help="fair value per share; fair_label is derived from it")
    p.add_argument("--tier", action="append", default=[], metavar="NAME=LEVEL", help='a trip tier, e.g. "fat pitch=235" (repeatable)')
    p.add_argument("--remove-tier", action="append", default=[], metavar="NAME", help="drop the tier with this name (repeatable)")
    p.add_argument("--resolve", metavar="TIER", help="suspend this tier after a logged pass; needs --by and --reopen-below")
    p.add_argument("--by", metavar="ENTRY", help="with --resolve: the journal entry's file name (brackets and .md optional)")
    p.add_argument("--reopen-below", metavar="PRICE", help="with --resolve: the tier reopens on a close at or below this")
    p.add_argument("--unresolve", metavar="TIER", help="lift a tier's suspension (drops resolved_by and reopen_below)")
    p.set_defaults(reset_clock=None, on=None)
    p.add_argument("--anchor", help="the reasoning behind the fair value; needed when arming or changing --fair")
    p.add_argument("--note", help="the section's Note line")
    p.add_argument("--pending", action="store_true", help="record the name without levels; needs --reason")
    p.add_argument("--reason", help="with --pending: why there is no level yet")


def add_reset_clock(sub) -> None:
    p = sub.add_parser("reset-clock", help="restart one tier's trip clock (clock_reset) after a logged decision")
    p.add_argument("symbol", help="the symbol as the levels file keys it")
    p.add_argument("tier", help="the tier's name")
    p.add_argument("--on", metavar="YYYY-MM-DD", help="the date the clock restarts (default today)")


def run_reset_clock(cfg: Config, a) -> int:
    """Set clock_reset on one existing tier through the `set` machinery, with every other flag unset."""
    sym = a.symbol.upper().replace("/", ".")
    if cfg.levels_path is None or not cfg.levels_path.is_file():
        raise ConfigError("the levels file was not found")
    try:
        names = (yaml.safe_load(cfg.levels_path.read_text()) or {}).get("names") or {}
    except (yaml.YAMLError, AttributeError):
        raise ConfigError(f"{cfg.levels_path.name}: not valid YAML")
    if not isinstance(names, dict) or sym not in names:
        raise ConfigError(f"{sym} is not in {cfg.levels_path.name}")
    args = argparse.Namespace(symbol=sym, name=None, bucket=None, type=None, sleeves=None, fair=None, tier=[],
                              remove_tier=[], anchor=None, note=None, pending=False, reason=None, resolve=None,
                              by=None, reopen_below=None, unresolve=None, reset_clock=a.tier, on=a.on)
    return run_set(cfg, args)


def _problems(cfg: Config, notes) -> List[str]:
    from .validate import Validator
    v = Validator(cfg, notes, dt.date.today())
    levels = v.levels()
    if levels is not None:
        v.prose(levels)
    return [f.message for f in v.findings]


def _rel(cfg: Config, p: Path) -> str:
    try:
        return str(p.resolve().relative_to(cfg.root))
    except ValueError:
        return str(p)


def _stage(path: Path, text: str) -> Path:
    """The new text in a sibling temp file, ready for an atomic os.replace: a crash or a full disk
    mid-write must not leave a truncated levels or prose file."""
    tmp_file = path.with_name(f".{path.name}.tmp")
    tmp_file.write_text(text)
    shutil.copymode(path, tmp_file)
    return tmp_file


def run_set(cfg: Config, a) -> int:
    sym = a.symbol.upper().replace("/", ".")
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]*", sym):
        raise ConfigError(f"'{a.symbol}' is not a symbol: use letters, digits, dots and hyphens")
    lpath, ppath = cfg.levels_path, cfg.prose_path
    for p in (lpath, ppath):
        if p is not None and not p.is_file():
            raise ConfigError(f"{_rel(cfg, p)} not found")
    levels_text = lpath.read_text()
    try:
        raw = yaml.safe_load(levels_text) or {}
    except yaml.YAMLError as e:
        raise ConfigError(f"{lpath.name}: not valid YAML ({str(e).splitlines()[0]})")
    names = (raw.get("names") if isinstance(raw, dict) else None) or {}
    cur = names.get(sym) if isinstance(names, dict) else None
    if not isinstance(names, dict) or not isinstance(cur, (dict, type(None))):
        raise ConfigError(f"{lpath.name}: needs a `names:` mapping of symbol to entry")
    was = None if cur is None else cur.get("status", "active")
    entry = build_entry(cfg, sym, cur, a)
    status = entry.get("status", "active")
    # a mark leaves the prose file alone: its Status and Tiers lines may be hand-written, the check
    # reads nothing a mark sets, and the unattended run may reset a clock but may not edit the prose
    mark_only = cur is not None and bool(a.reset_clock or a.resolve or a.unresolve) and not (
        a.name or a.bucket or a.type or a.sleeves is not None or a.fair is not None or a.tier or a.remove_tier
        or a.anchor or a.note or a.pending or a.reason)

    if mark_only:
        new_levels = mark_levels(levels_text, sym, cur, entry)
        if new_levels is None:
            raise ConfigError(f"{lpath.name}: the {sym} tiers are laid out in a way this command cannot edit in place; "
                              "nothing written")
    else:
        new_levels = edit_levels(levels_text, sym, cur, entry)
    try:
        ok = yaml.safe_load(new_levels) == {**raw, "names": {**names, sym: entry}}
    except yaml.YAMLError:
        ok = False
    if not ok:
        raise ConfigError(f"{lpath.name}: the {sym} entry is laid out in a way this command cannot edit safely; nothing written")
    prose_text = new_prose = None
    if ppath is not None:
        prose_text = new_prose = ppath.read_text()
    if ppath is not None and not mark_only:
        new_prose = edit_prose(prose_text, cfg.aliases.get(sym, sym), entry, was, rename=bool(a.name),
                               anchor=_line(a.anchor), note=_line(a.note), reason=_line(a.reason))
    if new_levels == levels_text and new_prose == prose_text:
        print(f"{sym}: no change")
        after = _problems(cfg, load_notes_config(cfg))
    else:
        notes = load_notes_config(cfg)
        before = _problems(cfg, notes)
        with tempfile.TemporaryDirectory() as tmp:
            staged = dataclasses.replace(cfg, levels_path=Path(tmp) / "levels" / lpath.name,
                                         prose_path=Path(tmp) / "prose" / ppath.name if ppath else None)
            for p, text in ((staged.levels_path, new_levels), (staged.prose_path, new_prose)):
                if p is not None:
                    p.parent.mkdir()
                    p.write_text(text)
            after = _problems(staged, notes)
        new = [p for p in after if p not in before]
        heading = cfg.aliases.get(sym, sym)
        if any(p.startswith(f"{sym}: no '### {heading} —' section") for p in new):
            raise ConfigError(f"{sym}: the heading check cannot match '### {heading}'; map the symbol to a heading "
                              "it accepts under `aliases:` in longview.yaml")
        if new:
            print(f"{sym}: nothing written; the change would leave the workspace failing its check:")
            for p in new:
                print(f"- {p}")
            return 1
        writes = [(lpath, new_levels)] + ([(ppath, new_prose)] if ppath is not None and not mark_only else [])
        for p, _ in writes:
            if not os.access(p, os.W_OK):
                raise ConfigError(f"{_rel(cfg, p)} is not writable; nothing changed")
        staged_files = []
        try:
            for p, text in writes:
                staged_files.append((_stage(p, text), p))
        except OSError as e:
            for tmp_file, _ in staged_files:
                tmp_file.unlink(missing_ok=True)
            raise ConfigError(f"could not write next to {_rel(cfg, lpath)} ({e}); nothing changed")
        os.replace(*staged_files[0])
        if len(staged_files) > 1:
            try:
                os.replace(*staged_files[1])
            except OSError as e:
                staged_files[1][0].unlink(missing_ok=True)
                os.replace(_stage(lpath, levels_text), lpath)
                raise ConfigError(f"could not write {_rel(cfg, ppath)} ({e}); {_rel(cfg, lpath)} restored, nothing changed")
        verb = f"added as {status}" if cur is None else f"moved {was} → {status}" if was != status else f"updated ({status})"
        detail = f"fair {entry.get('fair_label') or '—'} · {_tiers_text(entry)}" if status == "active" else "no levels"
        where = _rel(cfg, lpath) + (f" and {_rel(cfg, ppath)} (## {'Active' if status == 'active' else 'Pending'})"
                                    if len(writes) > 1 else "")
        print(f"{sym}: {verb} · {entry['bucket']} · {entry['type']} · {detail} → {where}")
    pname = ppath.name if ppath else "prose"
    if after:
        print(f"{lpath.name} vs {pname} — DIVERGENCE:")
        for p in after:
            print(f"- {p}")
        return 1
    print(f"{lpath.name} and {pname} agree on every level, fair label and status.")
    return 0
