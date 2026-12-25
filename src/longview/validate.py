"""`longview validate`: one command agents and hooks call to keep a workspace honest.

Each problem is one line: `file[:line]: rule: message`. Warnings are prefixed `warning:` and do not
fail the run. Exit 0 when there are no problems, 1 when there are, 2 on a config or usage error.

Rules
  holdings.parse       the holdings file reads as {sleeves: {key: [{symbol, shares, ...}]}}
  holdings.sleeve      every sleeve key in the holdings file exists in longview.yaml
  holdings.untracked   a held active position has an entry in the levels file (so it has a bucket)
  levels.parse         the levels file reads as {names: {SYM: {...}}}
  levels.bucket        every name's bucket exists in longview.yaml
  levels.sleeve        every name's sleeves exist in longview.yaml
  levels.field         an active name has a type, and every tier has a name and a numeric level
  levels.prose         the levels file and its prose agree (`longview tracker check`)
  research.frontmatter research-note frontmatter: required fields, allowed values, superseded_by
  journal.frontmatter  journal-entry frontmatter: required fields, allowed values, sleeves
  placeholder          no unfilled {{...}} placeholder in a research note or journal entry
  alerts.append-only   the alerts log only grew since the last validated run
  journal.overdue      (warning) an open review whose date has passed
  brief.*              with --brief: frontmatter, rule, read, read-words, total-words, placeholder, number,
                       sources, failed-stage (see briefcheck.py)
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import List, Optional

import yaml

from . import tracker as T
from .briefcheck import NumberSource, check_brief, parse_brief
from .config import Config, NotesConfig
from .evidence import evidence_path, read_evidence
from .holdings import ROLES
from .notes import (FrontmatterError, check_journal, check_research, journal_entries, note_files,
                    placeholders, split_frontmatter)
from .store import Workspace

VALIDATE_STATE = "validate-state.json"


@dataclass
class Finding:
    file: str
    rule: str
    message: str
    line: Optional[int] = None
    level: str = "error"

    def text(self) -> str:
        loc = f"{self.file}:{self.line}" if self.line else self.file
        return ("warning: " if self.level == "warning" else "") + f"{loc}: {self.rule}: {self.message}"


class Validator:
    def __init__(self, cfg: Config, notes: NotesConfig, today: dt.date):
        self.cfg, self.notes, self.today = cfg, notes, today
        self.findings: List[Finding] = []

    def rel(self, p: Path) -> str:
        try:
            return str(Path(p).resolve().relative_to(self.cfg.root))
        except ValueError:
            return str(p)

    def add(self, path: Path, rule: str, message: str, line: Optional[int] = None, level: str = "error") -> None:
        self.findings.append(Finding(self.rel(path), rule, message, line, level))

    # ------------------------------------------------------------------ levels, prose, holdings
    def levels(self) -> Optional[dict]:
        p = self.cfg.levels_path
        if not p.exists():
            self.add(p, "levels.parse", "levels file not found")
            return None
        try:
            lv = yaml.safe_load(p.read_text()) or {}
        except yaml.YAMLError as e:
            self.add(p, "levels.parse", f"not valid YAML ({str(e).splitlines()[0]})")
            return None
        names = lv.get("names") if isinstance(lv, dict) else None
        if not isinstance(names, dict):
            self.add(p, "levels.parse", "needs a `names:` mapping (use `names: {}` when nothing is tracked yet)")
            return None
        ok = True
        for sym, n in names.items():
            if not isinstance(n, dict):
                self.add(p, "levels.parse", f"{sym}: entry must be a mapping")
                ok = False
                continue
            if n.get("bucket") not in self.cfg.buckets:
                self.add(p, "levels.bucket", f"{sym}: bucket {n.get('bucket')!r} is not defined in longview.yaml "
                         f"(buckets: {', '.join(self.cfg.buckets)})")
                ok = False
            for s in n.get("sleeves") or []:
                if s not in self.cfg.sleeves:
                    self.add(p, "levels.sleeve", f"{sym}: sleeve {s!r} is not defined in longview.yaml")
                    ok = False
            if n.get("status", "active") == "active" and not n.get("type"):
                self.add(p, "levels.field", f"{sym}: an active name needs a type (ADD if held, ENTRY if not)")
                ok = False
            for t in n.get("tiers") or []:
                if not isinstance(t, dict) or not t.get("name") or isinstance(t.get("level"), bool) \
                        or not isinstance(t.get("level"), (int, float)):
                    self.add(p, "levels.field", f"{sym}: every tier needs a name and a numeric level, got {t!r}")
                    ok = False
        return lv if ok else None

    def prose(self, levels: dict) -> None:
        ws = Workspace(self.cfg)
        for msg in T.check_config(ws, levels):
            self.add(self.cfg.prose_path or self.cfg.levels_path, "levels.prose", msg)

    def holdings(self, levels: Optional[dict]) -> None:
        p = self.cfg.holdings_path
        if p is None or not p.exists():
            return
        try:
            data = yaml.safe_load(p.read_text()) or {}
        except yaml.YAMLError as e:
            self.add(p, "holdings.parse", f"not valid YAML ({str(e).splitlines()[0]})")
            return
        sleeves = data.get("sleeves") if isinstance(data, dict) else None
        if sleeves is None:
            sleeves = {}
        if not isinstance(sleeves, dict):
            self.add(p, "holdings.parse", "needs a `sleeves:` mapping of sleeve key to a list of positions")
            return
        tracked = set((levels or {}).get("names", {}) or {})
        for key, entries in sleeves.items():
            sl = self.cfg.sleeves.get(str(key))
            if sl is None:
                self.add(p, "holdings.sleeve", f"sleeve {key!r} is not defined in longview.yaml "
                         f"(sleeves: {', '.join(self.cfg.sleeves)}); its positions are ignored")
                continue
            if entries is None:
                continue
            if not isinstance(entries, list):
                self.add(p, "holdings.parse", f"sleeve {key}: positions must be a list")
                continue
            for e in entries:
                if not isinstance(e, dict) or not e.get("symbol"):
                    self.add(p, "holdings.parse", f"sleeve {key}: every position needs a symbol, got {e!r}")
                    continue
                sym = str(e["symbol"]).upper().replace("/", ".")
                for f in ("shares", "cost_basis"):
                    v = e.get(f)
                    if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))):
                        self.add(p, "holdings.parse", f"sleeve {key}: {sym}: {f} must be a number, got {v!r}")
                if e.get("shares") is None:
                    self.add(p, "holdings.parse", f"sleeve {key}: {sym}: shares is required")
                role = e.get("role")
                if role is not None and role not in ROLES:
                    self.add(p, "holdings.parse", f"sleeve {key}: {sym}: role must be one of {', '.join(ROLES)}")
                    continue
                if sym in sl.cash_equivalents:
                    continue
                core = role == "core" or (role is None and sym in self.cfg.core_symbols)
                if not core and levels is not None and sym not in tracked:
                    self.add(p, "holdings.untracked", f"sleeve {key}: {sym} is held as active but has no entry in "
                             f"{self.rel(self.cfg.levels_path)}, so it has no bucket and no ceiling "
                             f"(add it, or mark it role: core)")

    # ------------------------------------------------------------------ notes
    def research(self) -> None:
        # the alerts log may be configured inside the research folder: it is the CLI's file, not a note
        files = [p for p in note_files(self.notes.research_dir) if p.resolve() != self.cfg.alerts_log.resolve()]
        stems = {p.stem: p for p in files}
        for p in files:
            text = p.read_text()
            self._placeholders(p, text)
            try:
                fm, _ = split_frontmatter(text)
            except FrontmatterError as e:
                self.add(p, "research.frontmatter", str(e), 1)
                continue
            if fm is None:
                self.add(p, "research.frontmatter", "no frontmatter (see conventions.md)", 1)
                continue
            for msg in check_research(fm, stems, p.stem):
                self.add(p, "research.frontmatter", msg)

    def journal(self) -> None:
        entries, errors = journal_entries(self.notes.journal_dir, self.notes.journal_index)
        for p, err in errors:
            self.add(p, "journal.frontmatter", err + " (see conventions.md)", 1)
            self._placeholders(p, p.read_text())
        for e in entries:
            self._placeholders(e.path, e.path.read_text())
            for msg in check_journal(e.fm, self.cfg.sleeves):
                self.add(e.path, "journal.frontmatter", msg)
            if e.open_review and e.review < self.today:
                self.add(e.path, "journal.overdue", f"{e.fm.get('ticker')} {e.fm.get('action')}: review was due "
                         f"{e.review} ({(self.today - e.review).days} days ago)", level="warning")

    def _placeholders(self, p: Path, text: str) -> None:
        for n, ph in placeholders(text):
            self.add(p, "placeholder", f"unfilled template placeholder {ph}", n)

    # ------------------------------------------------------------------ alerts log
    def alerts(self, accept: bool) -> None:
        log = self.cfg.alerts_log
        state_path = (self.cfg.state_dir or self.cfg.root / "state") / VALIDATE_STATE
        state = json.loads(state_path.read_text()) if state_path.exists() else {}
        data = log.read_bytes() if log.exists() else b""
        mark = state.get("alerts_log")
        rel = self.rel(log)
        ok = True
        if mark and mark.get("path") == rel and not accept:
            n = int(mark.get("bytes", 0))
            if len(data) < n:
                self.add(log, "alerts.append-only", f"the log is shorter than at the last validated run "
                         f"({len(data)} bytes, was {n}): lines were removed or rewritten" if data else
                         "the log was deleted since the last validated run")
                ok = False
            elif hashlib.sha256(data[:n]).hexdigest() != mark.get("sha256"):
                self.add(log, "alerts.append-only", "content before the last validated length changed: the log "
                         "may only grow by appended lines (after a confirmed correction, rerun with --accept-alerts-log)")
                ok = False
        if ok:
            state["alerts_log"] = {"path": rel, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")

    # ------------------------------------------------------------------ brief
    def brief(self, path: Path, tracker_paths: List[Path]) -> None:
        text = path.read_text()
        try:
            date = parse_brief(text).date
        except FrontmatterError:
            date = None
        source = NumberSource()
        source.add_evidence(read_evidence(evidence_path(self.cfg.state_dir or self.cfg.root / "state")))
        found = list(tracker_paths)
        if not found and date is not None:
            found = tracker_outputs(self.cfg, date)
        for tp in found:
            source.add_tracker_file(tp)
        source.finish()
        problems, _ = check_brief(text, quiet=self.notes.read_words_quiet, signal=self.notes.read_words_signal,
                                  total=self.notes.total_words, source=source, ignore_terms=self.notes.ignore_terms)
        for pr in problems:
            self.add(path, pr.rule, pr.message, pr.line)


SETUP_HINT = ("setup has not been done: in Claude Code type /longview:setup; in another agent ask it to \"set up longview\"")


def template_state(cfg: Config) -> bool:
    """True while the workspace is still the template's: nothing tracked, and either no positions in the
    holdings file or the one sleeve still the example's `main` / "Main account". Never raises."""
    def load(p):
        try:
            return yaml.safe_load(p.read_text()) if p is not None and p.is_file() else None
        except (OSError, yaml.YAMLError):
            return None
    levels, holdings = load(cfg.levels_path), load(cfg.holdings_path)
    if isinstance(levels, dict) and levels.get("names"):
        return False
    held = holdings.get("sleeves") if isinstance(holdings, dict) else None
    positions = isinstance(held, dict) and any(isinstance(v, list) and v for v in held.values())
    sleeves = list(cfg.sleeves.items())
    placeholder = len(sleeves) == 1 and sleeves[0][0] == "main" and sleeves[0][1].label == "Main account"
    return not positions or placeholder


def tracker_dir(cfg: Config) -> Path:
    """The one home for a day's CLI output (written by `longview daily`, read by `snapshot` and here)."""
    return (cfg.state_dir or cfg.root / "state") / "tracker"


def tracker_files(folder: Path, date) -> List[Path]:
    """tracker-DATE.json (the result, with positions), tracker-DATE.md (the rendered tables) and
    diff-DATE.json (what changed since the previous snapshot), in that order."""
    return [folder / f"tracker-{date}.json", folder / f"tracker-{date}.md", folder / f"diff-{date}.json"]


def tracker_outputs(cfg: Config, date: dt.date) -> List[Path]:
    """That day's saved tracker output that exists."""
    return [p for p in tracker_files(tracker_dir(cfg), date) if p.exists()]


def run_validate(cfg: Config, notes: NotesConfig, *, today: dt.date, brief: Optional[Path] = None,
                 tracker_paths: Optional[List[Path]] = None, accept_alerts: bool = False) -> List[Finding]:
    v = Validator(cfg, notes, today)
    levels = v.levels()
    if levels is not None:
        v.prose(levels)
    v.holdings(levels)
    v.research()
    v.journal()
    v.alerts(accept_alerts)
    if template_state(cfg):
        v.add(cfg.holdings_path or cfg.root, "setup.pending", SETUP_HINT, level="warning")
    if brief is not None:
        v.brief(brief, tracker_paths or [])
    return v.findings


def report(findings: List[Finding], as_json: bool) -> str:
    errors = [f for f in findings if f.level == "error"]
    if as_json:
        return json.dumps({"ok": not errors, "problems": [asdict(f) for f in errors],
                           "warnings": [asdict(f) for f in findings if f.level == "warning"]}, indent=1) + "\n"
    lines = [f.text() for f in sorted(findings, key=lambda f: (f.level != "error", f.file, f.line or 0))]
    lines.append(f"{len(errors)} problem(s), {len(findings) - len(errors)} warning(s)" if findings else "workspace is valid")
    return "\n".join(lines) + "\n"
