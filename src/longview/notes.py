"""Research notes and decision-journal entries: frontmatter parsing, the two schemas, and review dates.

The schemas here are what `longview validate` enforces; the workspace's `conventions.md` describes
them for people and agents. A test keeps the two in step.

A note is a markdown file that starts with a YAML frontmatter block between `---` lines. Files whose
name starts with `_` (templates) or `.` are not notes; nor is the journal's index (`index.md`, or the
name `paths.journal_index` gives).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import yaml

RESEARCH_TYPES = ("deep-dive", "valuation-anchor", "screen", "earnings-preview", "earnings", "comparison",
                  "sector", "thematic", "methodology", "one-pager", "pass", "review")
RESEARCH_STATUSES = ("active", "superseded", "archived")
RESEARCH_REQUIRED = ("type", "tickers", "status", "created")

JOURNAL_ACTIONS = ("buy", "sell", "add", "trim", "hold", "pass")
JOURNAL_STATUSES = ("open", "reviewed", "closed")
PASS_TYPES = ("wont-own", "own-only-cheaper")
JOURNAL_REQUIRED = ("ticker", "action", "sleeve", "decided", "status")

PLACEHOLDER_RE = re.compile(r"\{\{.*?(?:\}\}|$)")  # a placeholder may wrap; its first line is reported


class FrontmatterError(Exception):
    pass


def split_frontmatter(text: str) -> Tuple[Optional[dict], int]:
    """Return (frontmatter or None if the file has none, number of lines the block occupies)."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, 0
    for i in range(1, len(lines)):
        if lines[i].strip() in ("---", "..."):
            try:
                data = yaml.safe_load("\n".join(lines[1:i])) or {}
            except yaml.YAMLError as e:
                raise FrontmatterError(f"frontmatter is not valid YAML ({str(e).splitlines()[0]})")
            if not isinstance(data, dict):
                raise FrontmatterError("frontmatter must be a mapping of field: value")
            return data, i + 1
    raise FrontmatterError("frontmatter starts with --- but has no closing --- line")


def as_date(v: Any) -> Optional[dt.date]:
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    if isinstance(v, str):
        try:
            return dt.date.fromisoformat(v.strip())
        except ValueError:
            return None
    return None


def note_files(folder: Path, skip: Iterable[str] = ()) -> List[Path]:
    if not folder.is_dir():
        return []
    skip = set(skip)
    return sorted(p for p in folder.rglob("*.md")
                  if not p.name.startswith(("_", ".")) and p.name not in skip
                  and not any(part.startswith(".") for part in p.relative_to(folder).parts[:-1]))


def placeholders(text: str) -> List[Tuple[int, str]]:
    """(line number, placeholder) for every unfilled `{{...}}` template placeholder."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        out.extend((n, m.group(0) if len(m.group(0)) <= 60 else m.group(0)[:57] + "...")
                   for m in PLACEHOLDER_RE.finditer(line))
    return out


def _allowed(fm: dict, key: str, allowed: Tuple[str, ...], problems: List[str]) -> None:
    v = fm.get(key)
    if v is not None and v not in allowed:
        problems.append(f"{key}: {v!r} is not one of {', '.join(allowed)}")


def _missing(fm: dict, required: Tuple[str, ...]) -> List[str]:
    return [f"{k}: required field is missing" for k in required if fm.get(k) is None or fm.get(k) == ""]


def link_target(v: Any) -> str:
    """`[[name#heading|alias]]`, `name.md` or `path/name` -> `name` (the stem a link resolves to)."""
    s = str(v).strip().strip('"').strip("'")
    if s.startswith("[[") and s.endswith("]]"):
        s = s[2:-2]
    s = s.split("|")[0].split("#")[0].strip()
    return Path(s).stem if s else ""


def check_research(fm: dict, stems: Dict[str, Path], self_stem: str) -> List[str]:
    """Problems with one research note's frontmatter. `stems` maps every research note's stem to its path."""
    problems = _missing(fm, RESEARCH_REQUIRED)
    _allowed(fm, "type", RESEARCH_TYPES, problems)
    _allowed(fm, "status", RESEARCH_STATUSES, problems)
    t = fm.get("tickers")
    if t is not None and (not isinstance(t, list) or not all(isinstance(x, str) for x in t)):
        problems.append("tickers: must be a list of symbols ([] for a note about no single name)")
    for k in ("created", "updated"):
        if fm.get(k) is not None and as_date(fm[k]) is None:
            problems.append(f"{k}: {fm[k]!r} is not a date (YYYY-MM-DD)")
    c, u = as_date(fm.get("created")), as_date(fm.get("updated"))
    if c and u and u < c:
        problems.append(f"updated: {u} is before created {c}")
    if fm.get("status") == "superseded":
        target = link_target(fm.get("superseded_by") or "")
        if not target:
            problems.append("superseded_by: a superseded note must name the note that replaced it")
        elif target == self_stem:
            problems.append("superseded_by: names the note itself")
        elif target not in stems:
            problems.append(f"superseded_by: '{target}' is not a note in the research folder")
    return problems


def check_journal(fm: dict, sleeves: Iterable[str]) -> List[str]:
    """Problems with one decision-journal entry's frontmatter."""
    problems = _missing(fm, JOURNAL_REQUIRED)
    _allowed(fm, "action", JOURNAL_ACTIONS, problems)
    _allowed(fm, "status", JOURNAL_STATUSES, problems)
    if fm.get("decided") is not None and as_date(fm["decided"]) is None:
        problems.append(f"decided: {fm['decided']!r} is not a date (YYYY-MM-DD)")
    if fm.get("review") is not None and as_date(fm["review"]) is None:
        problems.append(f"review: {fm['review']!r} is not a date (YYYY-MM-DD)")
    if fm.get("status") in ("open", "reviewed") and fm.get("review") is None:
        problems.append(f"review: a {fm['status']} entry needs its next review date")
    d, r = as_date(fm.get("decided")), as_date(fm.get("review"))
    if d and r and r < d:
        problems.append(f"review: {r} is before the decision date {d}")
    if fm.get("action") == "pass":
        if fm.get("pass_type") is None:
            problems.append(f"pass_type: a pass must say which kind it is ({' or '.join(PASS_TYPES)})")
        else:
            _allowed(fm, "pass_type", PASS_TYPES, problems)
    s = fm.get("sleeve")
    if s is not None:
        given = s if isinstance(s, list) else [s]
        known = set(sleeves)
        for x in given:
            if not isinstance(x, str) or x not in known:
                problems.append(f"sleeve: {x!r} is not a sleeve in longview.yaml (sleeves: {', '.join(sorted(known))})")
    return problems


@dataclass
class JournalEntry:
    path: Path
    fm: Dict[str, Any] = field(default_factory=dict)

    @property
    def review(self) -> Optional[dt.date]:
        return as_date(self.fm.get("review"))

    @property
    def open_review(self) -> bool:
        return self.fm.get("status") in ("open", "reviewed") and self.review is not None


def journal_entries(folder: Path, index: str = "index.md") -> Tuple[List[JournalEntry], List[Tuple[Path, str]]]:
    """(entries that parsed, [(path, error)] for files whose frontmatter could not be read)."""
    entries, errors = [], []
    for p in note_files(folder, skip=(index,)):
        try:
            fm, _ = split_frontmatter(p.read_text())
        except FrontmatterError as e:
            errors.append((p, str(e)))
            continue
        if fm is None:
            errors.append((p, "no frontmatter"))
            continue
        entries.append(JournalEntry(p, fm))
    return entries, errors


def reviews_due(entries: List[JournalEntry], on_or_before: dt.date) -> List[JournalEntry]:
    due = [e for e in entries if e.open_review and e.review <= on_or_before]
    return sorted(due, key=lambda e: (e.review, str(e.fm.get("ticker")), e.path.name))
