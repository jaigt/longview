"""`quotes fetch`: last regular-session daily closes for every symbol the tracker needs.

Symbols: active names in the levels file plus holdings symbols that are not cash equivalents. A
name with `spot_from: {home, fx}` is priced from its home listing and an FX rate, so those two are
fetched instead of its own line.

Cash equivalents held in holdings are quoted too, so a T-bill ETF is valued at its price rather than
$1 a share. They are not tracker symbols: a failed fetch is a warning (the holding falls back to $1
a share), never a failure, and a cash symbol with a levels entry is just a tracker symbol.

Session date S: `--date` if given, else the latest completed session among the tracker's own
symbols. Each tracker symbol needs a completed bar dated exactly S; a home listing or FX rate may
come from the latest bar on or before S (within MAX_LAG_DAYS) and its date is recorded and printed.
Anything else is a failure: no value is written for it, and the command exits non-zero.

Each tracker symbol's previous completed close is saved too (`prev_close`), so the tracker can show the
session's day move; it is recorded as evidence like the close.

The file written, state/quotes/quotes-S.json, is read by `tracker render|watch --quotes`:
    {"date", "provider", "fetched_at", "quotes": {SYM: close}, "prev_close": {SYM: close},
     "home": {SYM: close}, "fx": {PAIR: rate},
     "detail": {SYM: {bar_date, close, role, evidence, note}}, "failures": {SYM: reason},
     "warnings": [str]}   # cash-equivalent quotes that could not be fetched
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml

from ..config import Config
from ..evidence import EvidenceLog
from .prices import Bar, PriceProvider, ProviderError

MAX_LAG_DAYS = 4      # a home listing / FX bar older than this before S is a failure
LOOKBACK_DAYS = 10


def needed_symbols(cfg: Config, levels: dict) -> Tuple[List[str], Dict[str, List[str]], Dict[str, List[str]]]:
    """Return (tracker symbols, {home symbol: [levels names]}, {fx pair: [levels names]})."""
    syms: List[str] = []
    home: Dict[str, List[str]] = {}
    fx: Dict[str, List[str]] = {}
    for sym, n in levels["names"].items():
        if n.get("status", "active") != "active":
            continue
        sf = n.get("spot_from")
        if sf:
            home.setdefault(str(sf["home"]).upper(), []).append(sym)
            fx.setdefault(str(sf["fx"]).upper(), []).append(sym)
        elif sym not in syms:
            syms.append(sym)
    if cfg.holdings_path and cfg.holdings_path.exists():
        data = yaml.safe_load(cfg.holdings_path.read_text()) or {}
        spot_from_names = {s for v in home.values() for s in v}
        for key, entries in (data.get("sleeves") or {}).items():
            sl = cfg.sleeves.get(key)
            if sl is None:
                continue
            for e in entries or []:
                s = str(e["symbol"]).upper().replace("/", ".")
                if s in sl.cash_equivalents or s in syms or s in spot_from_names:
                    continue
                syms.append(s)
    return syms, home, fx


def cash_symbols(cfg: Config, tracker_syms: List[str]) -> List[str]:
    """Cash-equivalent symbols in holdings that the tracker does not already follow."""
    out: List[str] = []
    if cfg.holdings_path and cfg.holdings_path.exists():
        data = yaml.safe_load(cfg.holdings_path.read_text()) or {}
        for key, entries in (data.get("sleeves") or {}).items():
            sl = cfg.sleeves.get(key)
            for e in entries or []:
                s = str(e["symbol"]).upper().replace("/", ".")
                if sl is not None and s in sl.cash_equivalents and s not in tracker_syms and s not in out:
                    out.append(s)
    return out


def _today() -> dt.date:
    return dt.date.today()


def _latest(bars: List[Bar], on_or_before: dt.date, complete_only: bool = True) -> Optional[Bar]:
    ok = [b for b in bars if b.date <= on_or_before and (b.complete or not complete_only)]
    return ok[-1] if ok else None


def fetch_quotes(cfg: Config, levels: dict, provider: PriceProvider, log: EvidenceLog,
                 date: Optional[dt.date] = None, today: Optional[dt.date] = None) -> dict:
    today = today or _today()
    syms, home, fx = needed_symbols(cfg, levels)
    end = date or today
    start = end - dt.timedelta(days=LOOKBACK_DAYS)
    bars: Dict[str, List[Bar]] = {}
    failures: Dict[str, str] = {}
    req: Dict[str, dict] = {}

    def get(sym: str, provider_sym: str) -> None:
        try:
            bars[sym] = provider.daily_bars(provider_sym, start, end)
        except ProviderError as e:
            failures[sym] = str(e)
        req[sym] = provider.request(provider_sym, start, end)  # after the fetch: records the spelling that answered

    for s in syms:
        get(s, s)
    for h in home:
        get(h, h)
    for pair in fx:
        get(pair, provider.fx_symbol(pair))
    cash = [c for c in cash_symbols(cfg, syms) if c not in home and c not in fx]
    for c in cash:
        get(c, c)

    # session date
    if date:
        session = date
    else:
        primary = syms or list(home)
        latest = [b.date for s in primary if s in bars for b in bars[s] if b.complete]
        session = max(latest) if latest else today

    out = {"date": session.isoformat(), "provider": provider.name,
           "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "quotes": {}, "prev_close": {}, "home": {}, "fx": {}, "detail": {}, "failures": failures,
           "warnings": []}

    def accept(sym: str, bar: Bar, role: str, section: str, note: Optional[str] = None) -> None:
        field = "fx_rate" if role == "fx" else "close"
        ev = log.add(provider.name, sym, field, bar.close, key={"date": bar.date.isoformat()},
                     request=req[sym], note=note)
        out[section][sym] = bar.close
        d = {"bar_date": bar.date.isoformat(), "close": bar.close, "role": role, "evidence": ev}
        if note:
            d["note"] = note
        out["detail"][sym] = d

    for s in syms:
        if s in failures:
            continue
        b = [x for x in bars[s] if x.date == session]
        if b and b[0].complete:
            accept(s, b[0], "tracker", "quotes")
            prev = _latest(bars[s], session - dt.timedelta(days=1))
            if prev is not None:
                log.add(provider.name, s, "close", prev.close, key={"date": prev.date.isoformat()}, request=req[s])
                out["prev_close"][s] = prev.close
        elif b:
            failures[s] = f"the {session} session has not closed yet (no final regular-session close)"
        else:
            last = _latest(bars[s], session)
            failures[s] = (f"no completed regular-session bar dated {session}"
                           + (f" (latest is {last.date})" if last else " (no bars in the lookback window)"))

    for c in cash:
        b = _latest(bars[c], session) if c in bars else None
        if b is None or (session - b.date).days > MAX_LAG_DAYS:
            why = failures.pop(c, None) or f"no completed bar within {MAX_LAG_DAYS} days before {session}"
            out["warnings"].append(f"{c} (cash equivalent): {why}; valued at $1.00 a share")
            continue
        accept(c, b, "cash", "quotes", f"bar dated {b.date}, no session on {session}" if b.date != session else None)

    for sym, role, section, users in ([(h, "home", "home", home[h]) for h in home]
                                      + [(p, "fx", "fx", fx[p]) for p in fx]):
        for_names = ", ".join(users)
        if sym in failures:
            failures[sym] = f"{failures[sym]} — needed for {for_names}"
            continue
        b = _latest(bars[sym], session, complete_only=(role != "fx"))
        if b is None or (session - b.date).days > MAX_LAG_DAYS:
            failures[sym] = (f"no {'completed ' if role != 'fx' else ''}bar within {MAX_LAG_DAYS} days before {session}"
                             + (f" (latest is {b.date})" if b else "") + f" — needed for {for_names}")
            continue
        notes = []
        if b.date != session:
            notes.append(f"bar dated {b.date}, no session on {session}")
        if not b.complete:
            notes.append("FX day still trading: intraday rate")
        accept(sym, b, role, section, "; ".join(notes) or None)
    return out


def fetch_symbols(symbols: List[str], provider: PriceProvider, log: EvidenceLog,
                  date: Optional[dt.date] = None, today: Optional[dt.date] = None) -> dict:
    """Closes for symbols the tracker need not follow: recorded as evidence, never written to state/quotes.

    Without `date`, each symbol's own latest completed bar (markets close on different days); with
    `date`, a completed bar dated exactly that day. The previous completed close is recorded too, so
    a "fell N% today" claim can be checked."""
    today = today or _today()
    end = date or today
    start = end - dt.timedelta(days=LOOKBACK_DAYS)
    out = {"provider": provider.name, "date": date.isoformat() if date else None,
           "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "rows": {}, "failures": {}}
    for raw in symbols:
        sym = raw.upper().replace("/", ".")
        if sym in out["rows"] or sym in out["failures"]:
            continue
        try:
            bars = provider.daily_bars(sym, start, end)
        except ProviderError as e:
            out["failures"][sym] = str(e)
            continue
        req = provider.request(sym, start, end)
        if date:
            b = next((x for x in bars if x.date == date), None)
            if b is None or not b.complete:
                last = _latest(bars, date)
                out["failures"][sym] = (f"the {date} session has not closed yet" if b else
                                        f"no completed regular-session bar dated {date}"
                                        + (f" (latest is {last.date})" if last else ""))
                continue
        else:
            b = _latest(bars, end)
            if b is None:
                out["failures"][sym] = "no completed regular-session bar in the lookback window"
                continue
        ev = log.add(provider.name, sym, "close", b.close, key={"date": b.date.isoformat()}, request=req)
        row = {"bar_date": b.date.isoformat(), "close": b.close, "evidence": ev,
               "prev_date": None, "prev_close": None, "prev_evidence": None, "change_pct": None}
        prev = _latest(bars, b.date - dt.timedelta(days=1))
        if prev is not None:
            row.update(prev_date=prev.date.isoformat(), prev_close=prev.close,
                       prev_evidence=log.add(provider.name, sym, "close", prev.close,
                                             key={"date": prev.date.isoformat()}, request=req))
            if prev.close:
                row["change_pct"] = round((b.close / prev.close - 1) * 100, 2)
        out["rows"][sym] = row
    return out


def render_symbols(result: dict) -> str:
    when = f"the {result['date']} session" if result["date"] else "each symbol's latest completed session"
    lines = [f"closes for {when} ({result['provider']}, regular session, split-adjusted; "
             "recorded in the evidence log, not saved as tracker quotes)"]
    for sym, r in result["rows"].items():
        prev = (f"  prev {r['prev_close']:,.4f} {r['prev_date']}  {r['change_pct']:+.2f}%"
                if r["prev_close"] is not None and r["change_pct"] is not None else "  prev n/a")
        lines.append(f"  {sym:<10} {r['close']:>12,.4f}  {r['bar_date']}{prev}  [{r['evidence']}]")
    if result["failures"]:
        lines.append(f"FAILED ({len(result['failures'])}) — no value recorded for these:")
        for sym, why in sorted(result["failures"].items()):
            lines.append(f"  {sym}: {why}")
    return "\n".join(lines) + "\n"


def write_quotes_file(state_dir: Path, result: dict) -> Path:
    d = Path(state_dir) / "quotes"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"quotes-{result['date']}.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
    os.replace(tmp, path)
    return path


def render_quotes(result: dict, path: Path, root: Path) -> str:
    try:
        shown = path.relative_to(root)
    except ValueError:
        shown = path
    lines = [f"quotes {result['date']} ({result['provider']}, regular-session daily closes, split-adjusted) → {shown}"]
    for sym, d in sorted(result["detail"].items(), key=lambda kv: (kv[1]["role"] != "tracker", kv[0])):
        tag = "" if d["role"] == "tracker" else f"  ({d['role']})"
        note = f"  — {d['note']}" if d.get("note") else ""
        lines.append(f"  {sym:<10} {d['close']:>12,.4f}  {d['bar_date']}{tag}{note}")
    if result["failures"]:
        lines.append(f"FAILED ({len(result['failures'])}) — no value written for these:")
        for sym, why in sorted(result["failures"].items()):
            lines.append(f"  {sym}: {why}")
    for w in result.get("warnings", []):
        lines.append(f"warning: {w}")
    lines.append(f"next: longview tracker render --quotes {shown}")
    return "\n".join(lines) + "\n"
