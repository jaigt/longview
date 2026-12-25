"""`longview daily`: everything deterministic for one day, in order, with no model involved.

    quotes    fetch the session's closes (or read --offline-quotes FILE)      critical
    market    the backdrop set (data.market_context), recorded as evidence
    tracker   compute, save tracker-DATE.json/.md, commit the date (clocks count sessions)  critical
    snapshot  built from the saved tracker-DATE.json                            critical
    diff      against the previous snapshot; saved as diff-DATE.json
    charts    SVG + HTML from the snapshot
    filings   material SEC filings since the last run (skipped without an SEC contact)
    reviews   journal reviews due
    checks    `longview validate` rules on the files of record (the alerts baseline is left alone)
    brief     briefs/brief-DATE.md: the generated block and the working record rendered, the read
              left as the template's placeholder (or the model-free notice with --model-free)  critical

A failed critical stage stops the run: later stages do not run and no brief is written or changed. A
failed other stage is named in the brief's frontmatter (`failed_stages`) and in a warning at its top,
which `validate --brief` reports until a re-run succeeds. Any failure exits 1. Every run appends one
line to `<state_dir>/runs.jsonl`.

The day's tracker output lives in one place, `<state_dir>/tracker/` (see validate.tracker_files):
`daily` writes it, `snapshot` builds from it and `validate --brief` checks the read's numbers against it.

Re-running a date: the tracker commits a date once (a re-run does not touch the clocks), the other
outputs are rewritten, and an existing brief keeps its read and anything outside the generated blocks.
A new date whose newest session is one already committed (a market holiday, or data not in yet) stops
after the quotes stage, successfully: no brief, nothing committed, a runs line with "status": "no-session".
`--no-commit` writes everything under `<state_dir>/dry-run/DATE/` (its own evidence log and runs log
included) and changes nothing else.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import yaml

from . import charts as C
from . import snapshot as SN
from . import tracker as T
from .briefcheck import RULE_RE, parse_brief
from .config import Config, ConfigError, NotesConfig, find_workspace, load_config, load_notes_config
from .evidence import EvidenceLog, evidence_path
from .notes import FrontmatterError, journal_entries, placeholders, reviews_due
from .store import Workspace
from .validate import Validator, tracker_dir, tracker_files

STAGES = ("quotes", "market", "tracker", "snapshot", "diff", "charts", "filings", "reviews", "checks", "brief")
CRITICAL = ("quotes", "tracker", "snapshot", "brief")
RUNS_LOG = "runs.jsonl"
GEN_OPEN = "<!-- longview:generated · written by `longview daily`; a re-run rewrites this block, so write outside it -->"
GEN_CLOSE = "<!-- /longview:generated -->"
REC_OPEN = "<!-- longview:record · written by `longview daily`; a re-run rewrites this block -->"
REC_CLOSE = "<!-- /longview:record -->"
GEN_RE = re.compile(r"<!-- longview:generated\b.*?-->\n?(.*?)<!-- /longview:generated -->", re.S)
REC_RE = re.compile(r"<!-- longview:record\b.*?-->\n?(.*?)<!-- /longview:record -->", re.S)
MAX_CHANGES = 12      # items in the generated "what changed" list; the rest go to the working record
FILINGS_MIN_DAYS, FILINGS_MAX_DAYS = 3, 30

BUILTIN_READ = """\
## Your calls today

{{READ PENDING: written by an agent following the morning-brief skill. A numbered list, one decision per
item in three lines at most (the decision, the tracker number that drives it, what expires or reopens it,
a link to the case), or the single bold line **No calls today.**}}

## What moved

{{READ PENDING: the backdrop in four sentences at most, then only the names the tracker flags tripped,
near or moved: why, and the read. Unchanged names stay silent. Close with the tracker's Quiet line.}}
"""

MODEL_FREE_READ = """\
## Your calls today

*Model-free brief: no agent wrote a read for this date. The charts and the list above and the working
record below are complete; the tracker's call candidates are in the working record.*
"""

AGENT_TAIL = """\
<!-- Agent lines go below, only when they apply, one line each (25 words or fewer):
**Reconciliation:** one line per sleeve when a broker file disagrees with holdings.yaml
**Research queue:** #N — title — age N/3 — kill window
**Housekeeping:** what changed, under which rule
**Sources:** links cited and files read beyond the commands in the Run line -->
"""


class StageFailed(Exception):
    pass


class Skip(Exception):
    pass


class NoNewSession(Exception):
    pass


@dataclass
class Outcome:
    status: str          # ok | skipped | failed | not run
    detail: str = ""

    def log_text(self) -> str:
        return self.status if not self.detail or self.status == "ok" else f"{self.status}: {self.detail[:300]}"


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class DailyRun:
    def __init__(self, cfg: Config, notes: NotesConfig, date: dt.date, *, commit: bool = True,
                 offline: Optional[Path] = None, model_free: bool = False, now=_now):
        assert cfg.state_dir is not None
        self.cfg, self.notes, self.date, self.D = cfg, notes, date, date.isoformat()
        self.commit, self.offline, self.model_free, self.now = commit, offline, model_free, now
        self.ws = Workspace(cfg)
        sd = cfg.state_dir
        if commit:
            self.base = sd
            self.tdir = tracker_dir(cfg)
            self.charts_dir = sd / "charts" / self.D
            self.snapshot_path = SN.snapshot_path(cfg, self.D)
            self.brief_path = notes.briefs_dir / f"brief-{self.D}.md"
            self.runs_log = sd / RUNS_LOG
            self.edgar_cache = sd / "cache" / "edgar"
        else:
            self.base = sd / "dry-run" / self.D
            self.tdir = self.base / "tracker"
            self.charts_dir = self.base / "charts"
            self.snapshot_path = self.base / "snapshots" / f"{self.D}.json"
            self.brief_path = self.base / f"brief-{self.D}.md"
            self.runs_log = sd / "dry-run" / RUNS_LOG
            self.edgar_cache = self.base / "cache" / "edgar"
        self.log = EvidenceLog(evidence_path(self.base))
        self.outcomes: Dict[str, Outcome] = {}
        self.provider = None
        self.session: Optional[str] = None        # the marks' date, shown in the brief
        self.clock_session: Optional[str] = None  # the same when the quotes carry it; None when they do not
        self.idle: Optional[str] = None
        self.market: Optional[dict] = None
        self.diff: Optional[dict] = None
        self.prev_snapshot: Optional[str] = None
        self.charts: Dict[str, tuple] = {}
        self.filings: Optional[dict] = None
        self.filings_days: Optional[int] = None
        self.reviews: List[str] = []
        self.checks: List[str] = []
        self.brief_written: Optional[Path] = None

    # ------------------------------------------------------------------ helpers
    def rel(self, p: Path) -> str:
        try:
            return str(Path(p).resolve().relative_to(self.cfg.root))
        except ValueError:
            return str(p)

    def _write(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text)
        os.replace(tmp, path)

    # ------------------------------------------------------------------ run
    def run(self) -> int:
        start = self.now()
        if not self.commit and self.base.exists():
            shutil.rmtree(self.base)  # a dry run never mixes with an earlier one's outputs
        halt = None
        for name in STAGES:
            if halt:
                self.outcomes[name] = Outcome("not run", halt)
                continue
            try:
                self.outcomes[name] = Outcome("ok", getattr(self, "stage_" + name)() or "")
            except Skip as e:
                self.outcomes[name] = Outcome("skipped", str(e))
            except NoNewSession as e:
                self.idle = str(e)
                self.outcomes[name] = Outcome("ok", self.idle)
                halt = self.idle
            except Exception as e:  # any error is that stage's failure, reported by name
                msg = str(e) or type(e).__name__
                self.outcomes[name] = Outcome("failed", msg)
                if name in CRITICAL:
                    halt = f"stopped after {name} failed"
            finally:
                self.log.flush()
        code = 1 if any(o.status == "failed" for o in self.outcomes.values()) else 0
        line = {"job": "daily", "date": self.D, "mode": "commit" if self.commit else "dry-run",
                "start": start.isoformat(timespec="seconds"), "end": self.now().isoformat(timespec="seconds"),
                "session": self.session, "stages": {n: self.outcomes[n].log_text() for n in STAGES},
                "output": self.rel(self.brief_written) if self.brief_written else None, "exit": code}
        if self.idle:
            line.update(status="no-session", note=self.idle)
        self.runs_log.parent.mkdir(parents=True, exist_ok=True)
        with open(self.runs_log, "a") as f:
            f.write(json.dumps(line, sort_keys=False) + "\n")
        return code

    # ------------------------------------------------------------------ stages
    def stage_quotes(self) -> str:
        from .cli import _quote_extras
        from .data import quotes as Q
        self.levels = self.ws.load_levels()
        if self.offline:
            p = self.offline
            if not p.is_file():
                raise StageFailed(f"--offline-quotes: {p} not found")
            data = json.loads(p.read_text())
            quotes = T.load_quotes([str(p)], [])
            home, fx = _quote_extras([str(p)])
            session = data.get("date") if isinstance(data, dict) else None
            try:
                self.clock_session = dt.date.fromisoformat(str(session)).isoformat() if session else None
            except ValueError:
                raise StageFailed(f"{p.name}: date {session!r} is not YYYY-MM-DD")
            self.session = self.clock_session or self.D
            self.check_new_session()
            syms, hneed, fxneed = Q.needed_symbols(self.cfg, self.levels)
            missing = [s for s in syms if not ((quotes.get(s) or {}).get("last") or (quotes.get(s) or {}).get("prev_close"))]
            missing += [h for h in hneed if h not in home] + [x for x in fxneed if x not in fx]
            req = {"file": p.name}
            for sym, q in sorted(quotes.items()):
                for field in ("last", "prev_close"):
                    if q.get(field) is not None:
                        self.log.add("file", sym, field, q[field], key={"date": self.session}, request=req)
            for sym, v in sorted(home.items()):
                self.log.add("file", sym, "close", v, key={"date": self.session}, request=req)
            for pair, v in sorted(fx.items()):
                self.log.add("file", pair, "fx_rate", v, key={"date": self.session}, request=req)
            if missing:
                raise StageFailed(f"{p.name} has no price for {', '.join(missing)}")
            self.quotes, self.home, self.fx = quotes, home, fx
            self.quotes_file, self.provider_name = p, f"file {p.name}"
            return f"{len(quotes)} prices from {p.name} (session {self.session})"
        from .data.prices import get_provider
        self.provider = get_provider(self.cfg.price_provider)
        res = Q.fetch_quotes(self.cfg, self.levels, self.provider, self.log, date=None, today=self.date)
        self.session = self.clock_session = res["date"]
        self.check_new_session()
        path = Q.write_quotes_file(self.base, res)
        self.quotes_file, self.provider_name = path, self.provider.name
        if res["failures"]:
            raise StageFailed("no close for " + "; ".join(f"{s}: {why}" for s, why in sorted(res["failures"].items())))
        self.quotes = T.load_quotes([str(path)], [])
        self.home, self.fx = _quote_extras([str(path)])
        warn = "".join(f"; warning: {w}" for w in res.get("warnings", []))
        return f"{len(res['detail'])} closes for the {self.session} session ({self.provider.name}) → {self.rel(path)}{warn}"

    def check_new_session(self) -> None:
        """Stop, successfully, when this would be a new latest commit but its session is not newer than
        one already committed. A first run, a re-run of a committed date (it refreshes the brief) and an
        earlier date (the tracker refuses the rewind) go on; so does a session the quotes do not carry."""
        if not self.clock_session:
            return
        state = self.ws.load_state()
        runs = sorted(state.get("runs", {}))
        if not runs or self.D <= runs[-1]:
            return
        seen = max(state.get("sessions", {}).values(), default=None)
        if seen and self.clock_session <= seen:
            raise NoNewSession(f"no new session since {seen} (market closed or data not in yet): nothing to do")

    def stage_market(self) -> str:
        from .data import market as M
        if self.offline:
            raise Skip("offline quotes file supplied: no market fetch")
        wanted = M.symbols(self.cfg.market_context)
        if not wanted:
            raise Skip("data.market_context is empty")
        assert self.session is not None
        self.market = M.fetch_market(self.provider, wanted, dt.date.fromisoformat(self.session), self.log)
        if self.market["failures"]:
            raise StageFailed("; ".join(f"{s}: {why}" for s, why in sorted(self.market["failures"].items())))
        return f"{len(self.market['rows'])} backdrop symbols recorded"

    def stage_tracker(self) -> str:
        from .cli import _positions
        state = self.ws.load_state()
        runs = sorted(state.get("runs", {}))
        if self.commit and runs and runs[-1] > self.D:
            raise StageFailed(f"{runs[-1]} is already committed; committing the earlier {self.D} would rewind the "
                              "baseline (use --no-commit to preview it)")
        self.already = self.D in state.get("runs", {})
        positions, pos_warnings = _positions(None, self.cfg, T.position_quotes(self.levels, self.quotes, self.home, self.fx, state))
        prior = [d for d in runs if d < self.D]
        self.last_commit = max(prior) if prior else None
        alerts = self.ws.alerts_since(self.last_commit, self.date)
        # A re-run of a committed date after a newer close shows the new marks, but its clocks stay on the
        # session that commit counted: the newer session belongs to the next run, which commits it.
        counted = state.get("sessions", {}).get(self.D) if self.already else None
        later = bool(counted and self.clock_session and self.clock_session > counted)
        res = T.compute(self.cfg, self.levels, self.quotes, self.home, self.fx, state, self.date, positions, alerts,
                        session=counted if later else self.clock_session)
        res["warnings"] = T.check_config(self.ws, self.levels) + pos_warnings + res["warnings"]
        self.res, self.md = res, T.render_markdown(res, self.cfg)
        jpath, mpath, _ = tracker_files(self.tdir, self.D)
        self._write(jpath, json.dumps(res, indent=1, default=str) + "\n")
        self._write(mpath, self.md)
        if not self.commit:
            return f"dry run, nothing committed → {self.rel(jpath)}"
        if self.already:
            nxt = f" (the {self.clock_session} close counts in the next run)" if later else ""
            return f"{self.D} was already committed: clocks not advanced again{nxt} → {self.rel(jpath)}"
        T.commit_state(self.ws, state, res)
        return f"committed {self.D}: clocks and baseline saved → {self.rel(jpath)}"

    def stage_snapshot(self) -> str:
        res = json.loads(tracker_files(self.tdir, self.D)[0].read_text())  # the saved output is the source
        self.snap = SN.build(self.cfg, self.levels, res, res["positions"])
        self._write(self.snapshot_path, json.dumps(self.snap, indent=1, sort_keys=True, default=str) + "\n")
        return f"→ {self.rel(self.snapshot_path)}"

    def stage_diff(self) -> str:
        self.prev_snapshot = SN.previous_date(self.cfg, self.D)
        dpath = tracker_files(self.tdir, self.D)[2]
        if not self.prev_snapshot:
            if dpath.exists():
                dpath.unlink()
            return "first snapshot: nothing earlier to compare with"
        self.diff = SN.diff(SN.load(self.cfg, self.prev_snapshot), self.snap)
        self._write(dpath, json.dumps(self.diff, indent=1) + "\n")
        n = sum(len(v) for v in self.diff["categories"].values())
        return f"{n} change(s) since {self.prev_snapshot} → {self.rel(dpath)}"

    def stage_charts(self) -> str:
        history = [SN.load(self.cfg, d) for d in SN.list_dates(self.cfg) if d < self.D] + [self.snap]
        assert self.cfg.state_dir is not None
        vals = C.load_valuation(sorted((self.cfg.state_dir / "valuation").glob("*.json")), set(self.snap["names"]))
        self.charts = C.build_all(self.snap, history, vals, "auto")
        C.write(self.charts_dir, self.snap, self.charts)
        return f"{', '.join(self.charts)} → {self.rel(self.charts_dir)}"

    def stage_filings(self) -> str:
        from .data import filings as F
        from .data.edgar import CONTACT_ENV, EdgarClient
        contact = (os.environ.get(CONTACT_ENV) or self.cfg.sec_contact or "").strip()
        if not contact:
            raise Skip(f"no SEC contact configured (data.sec_contact in longview.yaml or {CONTACT_ENV})")
        syms = F.workspace_symbols(self.cfg, self.levels)
        if not syms:
            raise Skip("no symbols to check")
        gap = (self.date - dt.date.fromisoformat(self.last_commit)).days if self.last_commit else 0
        self.filings_days = min(max(gap, FILINGS_MIN_DAYS), FILINGS_MAX_DAYS)
        client = EdgarClient(contact, self.edgar_cache)
        self.filings = F.recent_filings(client, syms, self.filings_days, F.MATERIAL, self.date, self.log)
        if self.filings["failures"]:
            raise StageFailed("could not check " + "; ".join(f"{s}: {w}" for s, w in sorted(self.filings["failures"].items())))
        return f"{len(self.filings['filings'])} material filing(s) in {self.filings['from']} → {self.filings['to']}"

    def stage_reviews(self) -> str:
        entries, _ = journal_entries(self.notes.journal_dir, self.notes.journal_index)  # unreadable entries are reported by `checks`
        for e in reviews_due(entries, self.date):
            late = (self.date - e.review).days
            when = "due today" if late == 0 else f"{late} days overdue"
            link = e.path.stem
            self.reviews.append(f"{e.fm.get('ticker')} {e.fm.get('action')} ({e.fm.get('status')}) · review "
                                f"{e.review} · {when} · [[{link}]]")
        return f"{len(self.reviews)} due"

    def stage_checks(self) -> str:
        v = Validator(self.cfg, self.notes, self.date)
        lv = v.levels()
        if lv is not None:
            v.prose(lv)
        v.holdings(lv)
        v.research()
        v.journal()
        found = [f for f in v.findings if f.rule != "journal.overdue"]  # overdue reviews are listed under reviews
        self.checks = [f.text() for f in found]
        errors = sum(1 for f in found if f.level == "error")
        return f"{errors} problem(s), {len(found) - errors} warning(s)"

    def stage_brief(self) -> str:
        path = self.brief_path
        read, tail, fm, keep_day = None, AGENT_TAIL, {}, False
        if path.exists():
            old = path.read_text()
            if not (GEN_RE.search(old) and REC_RE.search(old)):
                raise StageFailed(f"{self.rel(path)} exists without longview's generated markers; not overwriting it "
                                  "(move it aside to regenerate)")
            try:
                b = parse_brief(old)
            except FrontmatterError as e:
                raise StageFailed(f"{self.rel(path)}: {e}")
            fm = dict(b.fm)
            old_read = b.read.split(GEN_CLOSE, 1)[1].strip("\n") if GEN_CLOSE in b.read else ""
            if old_read.strip() and not placeholders(old_read) and fm.get("model_free") is not True:
                read, keep_day = old_read + "\n", True     # an agent wrote it: keep it
            tail = old[REC_RE.search(old).end():].lstrip("\n") or AGENT_TAIL
        if read is None:
            read = MODEL_FREE_READ if self.model_free else self.read_placeholder()
            fm["model_free"] = self.model_free
        signal = any("TRIPPED" in r["flags"] for r in self.res["rows"].values())
        fm.update({"type": "brief", "date": self.date})
        if not keep_day:
            fm["day"] = "signal" if signal else "quiet"
        fm.setdefault("model_free", False)
        failed = [n for n in STAGES if self.outcomes.get(n) and self.outcomes[n].status == "failed"]
        fm["failed_stages"] = failed
        fm["generated"] = self.now().isoformat(timespec="seconds")
        order = ["type", "date", "day", "model_free", "failed_stages", "generated"]
        fm = {**{k: fm[k] for k in order if k in fm}, **{k: v for k, v in fm.items() if k not in order}}
        text = ("---\n" + yaml.safe_dump(fm, sort_keys=False, allow_unicode=True) + "---\n\n"
                f"# Brief — {self.D}\n\n{GEN_OPEN}\n{self.generated_block(failed)}{GEN_CLOSE}\n\n{read.rstrip()}\n\n"
                f"---\n\n## Working record\n\n{REC_OPEN}\n{self.record_block()}{REC_CLOSE}\n\n{tail}")
        self._write(path, text)
        self.brief_written = path
        state = "model-free" if fm.get("model_free") else ("read kept" if keep_day else "read pending")
        return f"→ {self.rel(path)} ({state})"

    # ------------------------------------------------------------------ brief parts
    def read_placeholder(self) -> str:
        t = self.notes.briefs_dir / "_template.md"
        if t.is_file():
            text = t.read_text()
            if GEN_CLOSE in text:
                lines = []
                for line in text.split(GEN_CLOSE, 1)[1].split("\n"):
                    if RULE_RE.match(line):
                        break
                    lines.append(line)
                read = "\n".join(lines).strip("\n").replace("{{YYYY-MM-DD}}", self.D)
                if placeholders(read) and re.search(r"^#{2,3}\s+Your calls today", read, re.M | re.I):
                    return read + "\n"
        return BUILTIN_READ

    def chart_link(self, fn: str) -> Optional[str]:
        if fn not in self.charts:
            return None
        alt = self.charts[fn][1].replace("[", "(").replace("]", ")").replace("\n", " ")
        target = os.path.relpath(self.charts_dir / fn, self.brief_path.parent).replace(os.sep, "/")
        return f"![{alt}]({target})"

    def change_lines(self) -> List[str]:
        d = self.diff
        if d is None:
            return []
        c, against = d["categories"], d["against"]
        out = []
        for e in c["trips"]:
            out.append(f"**{e['symbol']}** {e['tier']} (≤ {T.fmt_level(e['level'])}) {e['change']} at {T.fmt_money(e['spot'])}")
        for e in c["band"]:
            out.append(f"**{e['symbol']}** {e['change']} the proximity band ({SN._pct(e['dist'])} from its nearest tier)")
        for e in c["moves"]:
            parts = [f"{SN._pct(e['since_snapshot_pct'])} since {against}"] if e["since_snapshot_pct"] is not None else []
            if e["day_pct"] is not None and SN._pct(e["day_pct"]) != SN._pct(e["since_snapshot_pct"]):
                parts.append(f"day {SN._pct(e['day_pct'])}")
            out.append(f"**{e['symbol']}** {T.fmt_money(e['spot'])}, " + ", ".join(parts))
        for e in c["holdings"]:
            if e["change"] == "new":
                out.append(f"**{e['symbol']}** new position, {SN._num(e['shares'])} sh")
            elif e["change"] == "closed":
                out.append(f"**{e['symbol']}** closed (was {SN._num(e['shares_before'])} sh)")
            else:
                out.append(f"**{e['symbol']}** {SN._num(e['shares_before'])} → {SN._num(e['shares'])} sh")
        for e in c["flags"]:
            who = f" **{e['symbol']}**" if e["symbol"] else ""
            out.append(f"{e['portfolio']}{who}: {e['flag'].replace('_', ' ')} turned {e['change']}")
        for e in c["mix"]:
            out.append(f"{e['portfolio']} {e['kind']} share {SN._pct(e['before'], False)} → {SN._pct(e['after'], False)}")
        for e in c["tracking"]:
            out.append(f"**{e['symbol']}** {e['change']}")
        return out

    def generated_block(self, failed: List[str]) -> str:
        at = self.now().strftime("%H:%M UTC")
        base = self.last_commit or "none (first run)"
        mode = "" if self.commit else " · **dry run: nothing committed**"
        out = [f"*Generated {at} by `longview daily` · marks: {self.session} closes ({self.provider_name}) · "
               f"baseline: {base}{mode}*", ""]
        if failed:
            out += ["> [!warning] Incomplete run",
                    *[f"> - `{n}` failed: {self.outcomes[n].detail}" for n in failed],
                    "> Re-run `longview daily` once the cause is fixed; `validate --brief` fails until then.", ""]
        for fn in ("trip-ladder.svg", "allocation.svg"):
            link = self.chart_link(fn)
            if link:
                out += [link, ""]
        changes = self.change_lines()
        if self.diff is None:
            out += ["**What changed:** first snapshot, nothing earlier to compare with.", ""]
        elif not changes:
            out += [f"**What changed since {self.diff['against']}:** nothing beyond the table rows.", ""]
        else:
            out.append(f"**What changed since {self.diff['against']}:**")
            out += [f"- {ln}" for ln in changes[:MAX_CHANGES]]
            if len(changes) > MAX_CHANGES:
                out.append(f"- and {len(changes) - MAX_CHANGES} more in the working record")
            out.append("")
        if self.market and self.market["rows"]:
            from .data.market import fmt_row
            out += ["**Market:** " + " · ".join(fmt_row(r) for r in self.market["rows"]), ""]
        return "\n".join(out)

    def _status_line(self, name: str) -> Optional[str]:
        o = self.outcomes.get(name)
        if o and o.status in ("skipped", "failed"):
            return f"{o.status.upper() if o.status == 'failed' else o.status}: {o.detail}"
        return None

    def record_block(self) -> str:
        out = ["### Tracker output", "", self.md.rstrip(), ""]
        out += ["### Market context", ""]
        if self.market and self.market["rows"]:
            out += ["| Symbol | Close | Day | Points | Bar | Previous |", "|---|---|---|---|---|---|"]
            for r in self.market["rows"]:
                ch = "n/a" if r["day_change"] is None else f"{r['day_change']*100:+.2f}%"
                out.append(f"| {r['label']} | {r['close']:,.2f} | {ch} | {r['day_diff']:+.2f} | {r['date']} | "
                           f"{r['prev_close']:,.2f} ({r['prev_date']}) |")
            out.append("")
        status = self._status_line("market")
        if status:
            out += [status, ""]
        changes = self.change_lines()
        if len(changes) > MAX_CHANGES:
            out += [f"### What changed since {self.diff['against']} (full)", "", *[f"- {ln}" for ln in changes], ""]
        out += ["### Filings", ""]
        f = self.filings
        if f is not None:
            if not f["filings"] and not f["failures"]:
                out.append(f"**Filings:** no new material filings {f['from']} → {f['to']} (verified negative).")
            else:
                out.append(f"**Filings** {f['from']} → {f['to']}:")
                out += [f"- {x['symbol']} {x['form']} filed {x['filed']}"
                        + (f" · {x['items'] or x['desc']}" if (x['items'] or x['desc']) else "")
                        + (f" · [document]({x['url']})" if x["url"] else "") for x in f["filings"]]
            if f["not_in_sec_map"]:
                out.append(f"Not in the SEC ticker map, not checked: {', '.join(f['not_in_sec_map'])}.")
        status = self._status_line("filings")
        if status:
            out.append(f"**Filings:** {status}")
        out += ["", "### Open reviews", ""]
        out += [f"- {r}" for r in self.reviews] or [f"No reviews due on or before {self.D}."]
        out += ["", "### Workspace checks", ""]
        out += [f"- {c}" for c in self.checks] or ["`longview validate`: no problems in the files of record."]
        stages = " · ".join(f"{n} {self.outcomes[n].status}" for n in STAGES if n in self.outcomes)
        files = [self.rel(p) for p in (self.quotes_file, *tracker_files(self.tdir, self.D)[:2], self.snapshot_path,
                                       self.charts_dir / "charts.html") if Path(p).exists()]
        out += ["", "### Run", "", f"Stages: {stages} · brief ok", "", "Files: " + " · ".join(f"`{x}`" for x in files), ""]
        return "\n".join(out)


def last_run_idle(state_dir: Path) -> Optional[str]:
    """What the newest committed daily run said if it found no new session, else None."""
    p = state_dir / RUNS_LOG
    last = None
    if p.is_file():
        for raw in p.read_text().splitlines():
            try:
                line = json.loads(raw)
            except ValueError:
                continue
            if isinstance(line, dict) and line.get("job", "daily") == "daily" and line.get("mode", "commit") == "commit":
                last = line
    return last.get("note") if last and last.get("status") == "no-session" else None


# ----------------------------------------------------------------------------- CLI
def add_commands(top, ws_help: str) -> None:
    dp = top.add_parser("daily", help="the day's deterministic run: quotes, tracker, snapshot, diff, charts, "
                        "filings, reviews, and the brief's working record")
    dp.add_argument("--workspace", help=ws_help)
    dp.add_argument("--date", help="run date YYYY-MM-DD (default today); marks are the latest session on or before it")
    dp.add_argument("--no-commit", action="store_true",
                    help="dry run: write everything under <state_dir>/dry-run/DATE/ and change no state")
    dp.add_argument("--offline-quotes", metavar="FILE", help="use this quotes JSON instead of fetching")
    dp.add_argument("--model-free", action="store_true",
                    help="no agent will write the read: mark the brief model_free so it validates without one")
    dp.set_defaults(run=run_daily)


def run_daily(args) -> int:
    root = Path(args.workspace).expanduser() if args.workspace else find_workspace(Path.cwd())
    cfg = load_config(root)
    notes = load_notes_config(cfg)
    try:
        date = dt.date.fromisoformat(args.date) if args.date else dt.date.today()
    except ValueError:
        raise ConfigError(f"--date must be YYYY-MM-DD, got {args.date!r}")
    run = DailyRun(cfg, notes, date, commit=not args.no_commit,
                   offline=Path(args.offline_quotes).expanduser() if args.offline_quotes else None,
                   model_free=args.model_free)
    code = run.run()
    if run.idle:
        print(f"longview daily {run.D}{'' if run.commit else ' (dry run)'}: {run.idle}")
        return code
    print(f"longview daily {run.D} ({'commit' if run.commit else 'dry run'})")
    for n in STAGES:
        o = run.outcomes[n]
        print(f"  {n:<9} {o.status:<8} {o.detail}")
    failed = [n for n in STAGES if run.outcomes[n].status == "failed"]
    if failed:
        print(f"longview daily: FAILED at {', '.join(failed)} (see above; logged in {run.rel(run.runs_log)})",
              file=sys.stderr)
    if run.brief_written and run.commit:
        detail = run.outcomes["brief"].detail
        nxt = ("write the read (morning-brief skill), then" if detail.endswith("(read pending)")
               else "the read is in place;" if detail.endswith("(read kept)") else "check it with")
        print(f"next: {nxt} `longview validate --brief {run.rel(run.brief_written)}`")
    return code
