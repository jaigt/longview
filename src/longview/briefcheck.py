"""Checks on a daily brief: word budgets, unfilled placeholders, and the number check.

A brief is a markdown file with frontmatter (`type: brief`, `date`, `day: quiet|signal`, optional
`model_free`, `failed_stages`), the read, then a horizontal rule (a line of three or more `-`, `*` or
`_`), then the working record.

Blocks between `<!-- longview:generated ... -->` and `<!-- /longview:generated -->` (and the same for
`longview:record`) are written by `longview daily`. A generated block above the rule is not counted
against the read's word budget, but its numbers are checked like the rest of the read.

The read is the agent's: unless the frontmatter says `model_free: true`, it must have a
`## Your calls today` heading and no unfilled placeholder. A model-free brief waives both for the read
(placeholders below the rule still fail). A non-empty `failed_stages` list always fails.

Words: a word is a whitespace-separated token containing a letter or digit, counted outside the
frontmatter and outside HTML comments. Table pipes and rule lines are not words.

The number check. Every *data number* in the read must match a number in the evidence log or in that
day's tracker output, within the rounding its own display implies (half a unit of its last digit, so
"$95" matches 94.5..95.5 and "5.2%" matches 5.15..5.25). Signs are ignored ("down 5.2%" and "−5.2%"
both look for 5.2), and a source fraction also counts as its percentage (0.052 matches "5.2%").
Before tokenizing, these are blanked out, because they are not data:
  dates (2026-12-07, 2026-12, 12/7, Dec 7, 7 December 2026, '26), clock times (09:15),
  link targets ([[target|alias]] keeps only the alias, [text](url) keeps only the text), bare URLs,
  HTML comments, list numbering at the start of a line ("1." "2)"), queue ids (#3), footnotes ([^1]),
  SEC form names (10-K, 8-K, 20-F, ...), index names (S&P 500, Russell 2000, ...) and any
  `brief.ignore_terms` from longview.yaml.
A remaining number is part of an identifier, not data, when a letter or digit touches it on the left
(Q3, FY26, H1, v2) or a letter or a hyphen-and-letter on the right (3rd, 52-week, 5-day).
Exception: an ordinal followed by "percentile" ("6th percentile") is data.
Then a number is data when it carries a marker: a currency sign, %, a decimal point, a thousands comma,
a magnitude (k, M, B, bn, T, million, billion, ...), a multiple sign (x, ×), or a unit (pts, bps, pp).
A bare whole number with no marker is data only if it is 10 or more, is not a year (1900-2099), and is
not followed by a count or time noun (days, weeks, names, calls, items, ...). So "3 calls", "5 trading
days" and "trip 2/3" are never checked, and "AAA closed at 95" always is.
"""
from __future__ import annotations

import bisect
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, List, Optional, Tuple

from .notes import FrontmatterError, as_date, placeholders, split_frontmatter

RULE_RE = re.compile(r"^ {0,3}([-*_])[ \t]*(?:\1[ \t]*){2,}$")
FENCE_RE = re.compile(r"^ {0,3}(```|~~~)")
WORD_RE = re.compile(r"\S*[^\W_]\S*")
COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
GENERATED_RE = re.compile(r"<!-- longview:generated\b.*?-->.*?<!-- /longview:generated -->", re.S)
CALLS_RE = re.compile(r"^#{2,3}\s+Your calls today\b", re.M | re.I)

BUILTIN_IGNORE_TERMS = (
    "S&P 500", "S&P500", "S&P 400", "S&P 600", "S&P 100", "Nasdaq-100", "Nasdaq 100", "Russell 1000",
    "Russell 2000", "Russell 3000", "Wilshire 5000", "Dow 30", "FTSE 100", "FTSE 250", "Stoxx 600",
    "Euro Stoxx 50", "Nikkei 225", "CAC 40", "DAX 40", "Hang Seng", "Fortune 500", "401(k)", "T+1", "T+2",
)
MONTHS = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
          r"Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?")
BLANK_PATTERNS = [
    re.compile(r"https?://\S+"),
    re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?\b"),
    re.compile(r"\b(?:19|20)\d{2}-(?:0[1-9]|1[0-2])\b"),
    re.compile(r"\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b"),
    re.compile(r"\b" + MONTHS + r"\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+(?:19|20)\d{2})?\b", re.I),
    re.compile(r"\b\d{1,2}(?:st|nd|rd|th)?\s+" + MONTHS + r"(?:,?\s+(?:19|20)\d{2})?\b", re.I),
    re.compile(r"\b" + MONTHS + r"\s+(?:19|20)\d{2}\b", re.I),
    re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b"),
    re.compile(r"['’]\d{2}\b"),
    re.compile(r"(?<![\w$])#\d+\b"),
    re.compile(r"\[\^\d+\]"),
    re.compile(r"\b(?:10-K|10-Q|8-K|6-K|20-F|40-F|S-1|S-3|S-4|F-1|11-K|13F|13D|13G|DEF\s?14A|424B\d|Form\s\d+)\b", re.I),
]
LIST_NUM_RE = re.compile(r"^(\s*(?:>\s*)*(?:#{1,6}\s+)?)(\d+)([.)])(?=\s)")
WIKILINK_RE = re.compile(r"\[\[([^\]|]*)(?:\|([^\]]*))?\]\]")
MDLINK_RE = re.compile(r"\]\(([^)\s]*)(?:\s+\"[^\"]*\")?\)")

SCALE = {"k": 1e3, "K": 1e3, "thousand": 1e3, "M": 1e6, "mm": 1e6, "mn": 1e6, "million": 1e6,
         "B": 1e9, "bn": 1e9, "billion": 1e9, "T": 1e12, "trillion": 1e12}
NUM_RE = re.compile(r"""
    (?:(?P<cur>(?:US|C|A|HK|NZ|S)?[$€£¥₹])\s?)?
    (?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)
    (?P<suf>%|‰|[x×](?![^\W\d_])|(?:k|K|M|B|T|bn|mm|mn)(?![^\W_])
       |\s?(?:thousand|million|billion|trillion)\b
       |\s(?:pts?|bps|bp|pp|percent|basis\ points|percentage\ points)\b)?
    """, re.X)
ORDINAL_PCTL_RE = re.compile(r"(?:st|nd|rd|th)\s+percentile", re.I)
COUNT_NOUNS = re.compile(r"\s*(?:trading\s+|business\s+|calendar\s+|more\s+|straight\s+|consecutive\s+)?"
                         r"(?:days?|weeks?|months?|years?|yrs?|quarters?|sessions?|hours?|hrs?|minutes?|mins?|"
                         r"briefs?|calls?|items?|names?|tiers?|entries|entry|reviews?|notes?|sections?|lines?|"
                         r"words?|sleeves?|positions?|holdings?|filings?|steps?|rules?|checks?|questions?|"
                         r"tranches?|candidates?|times?|runs?)\b", re.I)


@dataclass
class Token:
    line: int
    text: str
    value: float
    tol: float


def _blank(text: str, start: int, end: int) -> str:
    return text[:start] + re.sub(r"[^\n]", " ", text[start:end]) + text[end:]


def blank_non_data(text: str, ignore_terms: Iterable[str] = ()) -> str:
    """Replace every span that is not data with spaces, keeping line breaks and column positions."""
    for m in reversed(list(COMMENT_RE.finditer(text))):
        text = _blank(text, m.start(), m.end())
    for m in reversed(list(WIKILINK_RE.finditer(text))):
        if m.group(2) is not None:   # keep the alias, drop "[[target|" and "]]"
            text = _blank(text, m.end(2), m.end())
            text = _blank(text, m.start(), m.start(2))
        else:
            text = _blank(text, m.start(), m.end())
    for m in reversed(list(MDLINK_RE.finditer(text))):
        text = _blank(text, m.start() + 1, m.end())
    terms = sorted(set(BUILTIN_IGNORE_TERMS) | set(ignore_terms), key=len, reverse=True)
    for t in terms:
        for m in reversed(list(re.finditer(re.escape(t), text, re.I))):
            text = _blank(text, m.start(), m.end())
    for pat in BLANK_PATTERNS:
        for m in reversed(list(pat.finditer(text))):
            text = _blank(text, m.start(), m.end())
    lines = text.split("\n")
    for i, line in enumerate(lines):
        m = LIST_NUM_RE.match(line)
        if m:
            lines[i] = line[:m.start(2)] + " " * (m.end(3) - m.start(2)) + line[m.end(3):]
    return "\n".join(lines)


def _parse(m: re.Match) -> Tuple[float, float]:
    num, suf = m.group("num").replace(",", ""), (m.group("suf") or "").strip()
    scale = SCALE.get(suf, 1.0)
    decimals = len(num.split(".")[1]) if "." in num else 0
    return float(num) * scale, 0.5 * (10 ** -decimals) * scale


def all_numbers(text: str) -> List[float]:
    """Every number in a source text, with no filtering (sources are trusted CLI output)."""
    return [_parse(m)[0] for m in NUM_RE.finditer(text)]


def data_numbers(text: str, first_line: int = 1, ignore_terms: Iterable[str] = ()) -> List[Token]:
    """The data numbers in a piece of the brief (see the module docstring for the rule)."""
    clean = blank_non_data(text, ignore_terms)
    out: List[Token] = []
    for i, line in enumerate(clean.split("\n")):
        for m in NUM_RE.finditer(line):
            start = m.start("cur") if m.group("cur") else m.start("num")
            before = line[start - 1] if start > 0 else ""
            after = line[m.end():m.end() + 2]
            if before.isalnum() or before == "_":
                continue
            percentile = not m.group("suf") and bool(ORDINAL_PCTL_RE.match(line, m.end()))  # "6th percentile"
            if not m.group("suf") and not percentile:
                if after[:1].isalpha() or (after[:1] == "-" and after[1:2].isalpha()) or after[:1] == "_":
                    continue
            value, tol = _parse(m)
            marked = bool(m.group("cur") or m.group("suf") or "." in m.group("num") or "," in m.group("num"))
            if not marked and not percentile:
                n = int(value)
                if n < 10 or 1900 <= n <= 2099 or COUNT_NOUNS.match(line, m.end()):
                    continue
            out.append(Token(first_line + i, m.group(0).strip(), value, tol))
    return out


# ----------------------------------------------------------------------------- sources
def _walk_numbers(x: Any, out: List[float]) -> None:
    if isinstance(x, bool) or x is None:
        return
    if isinstance(x, (int, float)):
        if math.isfinite(x):
            out.append(float(x))
    elif isinstance(x, str):
        out.extend(all_numbers(x))
    elif isinstance(x, dict):
        for v in x.values():
            _walk_numbers(v, out)
    elif isinstance(x, (list, tuple)):
        for v in x:
            _walk_numbers(v, out)


class NumberSource:
    """Sorted absolute values from the evidence log and tracker outputs (each value also as value x 100)."""

    def __init__(self) -> None:
        self.values: List[float] = []
        self.files: List[str] = []

    def add(self, nums: Iterable[float]) -> None:
        for v in nums:
            self.values.extend((abs(v), abs(v * 100)))

    def add_evidence(self, entries: Iterable[dict]) -> None:
        nums: List[float] = []
        for e in entries:
            _walk_numbers(e.get("value"), nums)
        self.add(nums)

    def add_tracker_file(self, path: Path) -> None:
        text = path.read_text()
        nums: List[float] = []
        if path.suffix == ".json":
            _walk_numbers(json.loads(text), nums)
        else:
            nums = all_numbers(text)
        self.add(nums)
        self.files.append(str(path))

    def finish(self) -> None:
        self.values.sort()

    def matches(self, value: float, tol: float) -> bool:
        v = abs(value)
        tol = tol + 1e-9 * max(1.0, v)
        i = bisect.bisect_left(self.values, v - tol)
        return i < len(self.values) and self.values[i] <= v + tol


# ----------------------------------------------------------------------------- the brief
@dataclass
class BriefProblem:
    rule: str
    message: str
    line: Optional[int] = None


@dataclass
class Brief:
    text: str
    fm: dict
    fm_lines: int
    rule_line: Optional[int]          # 1-based file line of the horizontal rule
    read: str                         # text between the frontmatter and the rule
    body: str                         # everything after the frontmatter

    @property
    def date(self):
        return as_date(self.fm.get("date"))

    @property
    def model_free(self) -> bool:
        return self.fm.get("model_free") is True

    @property
    def prose(self) -> str:
        """The read without the blocks `longview daily` generated."""
        return GENERATED_RE.sub(lambda m: "\n" * m.group(0).count("\n"), self.read)


def parse_brief(text: str) -> Brief:
    fm, n = split_frontmatter(text)
    lines = text.split("\n")
    body_lines = lines[n:]
    rule = None
    fenced = False
    for i, line in enumerate(body_lines):
        if FENCE_RE.match(line):
            fenced = not fenced
        elif not fenced and RULE_RE.match(line):
            rule = i
            break
    read = "\n".join(body_lines[:rule] if rule is not None else body_lines)
    return Brief(text, fm or {}, n, (n + rule + 1) if rule is not None else None, read, "\n".join(body_lines))


def count_words(text: str) -> int:
    return len(WORD_RE.findall(COMMENT_RE.sub(" ", text)))


def check_brief(text: str, *, quiet: int, signal: int, total: int, source: Optional[NumberSource],
                ignore_terms: Iterable[str] = ()) -> Tuple[List[BriefProblem], Optional[Brief]]:
    problems: List[BriefProblem] = []
    try:
        b = parse_brief(text)
    except FrontmatterError as e:
        problems.extend(BriefProblem("brief.placeholder", f"unfilled template placeholder {ph}", n)
                        for n, ph in placeholders(text))
        problems.append(BriefProblem("brief.frontmatter", str(e), 1))
        return problems, None
    read_end = b.rule_line or (len(text.split("\n")) + 1)
    for n, ph in placeholders(text):
        if b.model_free and b.fm_lines < n < read_end:
            continue  # a model-free brief has no read to fill
        problems.append(BriefProblem("brief.placeholder", f"unfilled template placeholder {ph}", n))
    failed = b.fm.get("failed_stages") or []
    if failed:
        names = ", ".join(map(str, failed)) if isinstance(failed, list) else str(failed)
        problems.append(BriefProblem("brief.failed-stage", f"`longview daily` failed at: {names}; the brief is "
                                     "incomplete until a re-run of `longview daily` succeeds", 1))
    if not b.model_free and b.fm and not CALLS_RE.search(b.prose):
        problems.append(BriefProblem("brief.read", "the read has no `## Your calls today` section (write the read, "
                                     "or mark a brief nobody will write as `model_free: true`)"))
    if not b.fm:
        problems.append(BriefProblem("brief.frontmatter", "no frontmatter (needs type: brief, date, day)", 1))
    else:
        if b.fm.get("type") != "brief":
            problems.append(BriefProblem("brief.frontmatter", f"type: must be 'brief', got {b.fm.get('type')!r}"))
        if b.date is None:
            problems.append(BriefProblem("brief.frontmatter", f"date: {b.fm.get('date')!r} is not a date (YYYY-MM-DD)"))
        if b.fm.get("day") not in ("quiet", "signal"):
            problems.append(BriefProblem("brief.frontmatter", f"day: must be quiet or signal, got {b.fm.get('day')!r}"))
    if b.rule_line is None:
        problems.append(BriefProblem("brief.rule", "no horizontal rule separating the read from the working record; "
                                     "the whole file is treated as the read"))
    day = b.fm.get("day") if b.fm.get("day") in ("quiet", "signal") else "quiet"
    limit = signal if day == "signal" else quiet
    words = count_words(b.prose)
    if words > limit:
        problems.append(BriefProblem("brief.read-words", f"the read is {words} words; the {day}-day budget is {limit}"))
    whole = count_words(b.body)
    if whole > total:
        problems.append(BriefProblem("brief.total-words", f"the file is {whole} words; the budget is {total}"))
    if source is not None:
        unmatched = [t for t in data_numbers(b.read, b.fm_lines + 1, ignore_terms)
                     if not source.matches(t.value, t.tol)]
        for t in unmatched:
            problems.append(BriefProblem("brief.number", f"{t.text!r} is not in the evidence log or the tracker "
                                         f"output within rounding (±{t.tol:g})", t.line))
        if unmatched and not source.files:
            problems.append(BriefProblem("brief.sources", "no tracker output was found for the brief's date; "
                                         "`longview daily` saves it under state/tracker/ (see AGENTS.md)"))
    return problems, b
