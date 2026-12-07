"""Market context for the brief's backdrop: a short fixed set of symbols, fetched through the price
provider and recorded in the evidence log so the read can quote them.

For each symbol: the close on the quotes session (or the latest completed bar up to MAX_LAG_DAYS
before it, noted), the close before that, the day change as a fraction (`day_change`) and as a
difference (`day_diff`, which is the move in points for a yield or a volatility index). All four are
evidence entries; the two derived ones carry the ids of the closes they came from.
"""
from __future__ import annotations

import datetime as dt
from typing import Dict, Optional

from ..evidence import EvidenceLog
from .prices import PriceProvider, ProviderError

# Broad US backdrop. ^TNX is quoted in percent (4.25 means a 4.25% ten-year yield).
DEFAULT: Dict[str, str] = {
    "SPY": "S&P 500 (SPY)",
    "QQQ": "Nasdaq-100 (QQQ)",
    "IWM": "Russell 2000 (IWM)",
    "^VIX": "VIX",
    "^TNX": "10-year Treasury yield",
}
MAX_LAG_DAYS = 4
LOOKBACK_DAYS = 12


def symbols(configured: Optional[Dict[str, str]]) -> Dict[str, str]:
    return dict(DEFAULT) if configured is None else dict(configured)


def fetch_market(provider: PriceProvider, wanted: Dict[str, str], session: dt.date, log: EvidenceLog) -> dict:
    start = session - dt.timedelta(days=LOOKBACK_DAYS)
    rows, failures = [], {}
    for sym, label in wanted.items():
        req = provider.request(sym, start, session)
        try:
            bars = [b for b in provider.daily_bars(sym, start, session) if b.complete]
        except ProviderError as e:
            failures[sym] = str(e)
            continue
        if len(bars) < 2:
            failures[sym] = f"fewer than two completed bars between {start} and {session}"
            continue
        cur, prev = bars[-1], bars[-2]
        if (session - cur.date).days > MAX_LAG_DAYS:
            failures[sym] = f"latest completed bar is {cur.date}, more than {MAX_LAG_DAYS} days before {session}"
            continue
        note = f"bar dated {cur.date}, no session on {session}" if cur.date != session else None
        e_cur = log.add(provider.name, sym, "close", cur.close, key={"date": cur.date.isoformat()}, request=req, note=note)
        e_prev = log.add(provider.name, sym, "close", prev.close, key={"date": prev.date.isoformat()}, request=req)
        change = cur.close / prev.close - 1 if prev.close else None
        diff = round(cur.close - prev.close, 6)
        k = {"date": cur.date.isoformat(), "vs": prev.date.isoformat()}
        if change is not None:
            log.add("longview", sym, "day_change", change, key=k, inputs=[e_cur, e_prev])
        log.add("longview", sym, "day_diff", diff, key=k, inputs=[e_cur, e_prev])
        rows.append({"symbol": sym, "label": label, "date": cur.date.isoformat(), "close": cur.close,
                     "prev_date": prev.date.isoformat(), "prev_close": prev.close, "day_change": change,
                     "day_diff": diff, "note": note, "evidence": e_cur})
    return {"session": session.isoformat(), "provider": provider.name, "rows": rows, "failures": failures}


def fmt_row(r: dict) -> str:
    """`SPY $593.12 (+0.4%)`; a yield or index level without a currency sign, its move in points."""
    if r["symbol"].startswith("^"):
        unit = "%" if r["symbol"] == "^TNX" else ""
        return f"{r['label']} {r['close']:,.2f}{unit} ({r['day_diff']:+.2f} pts)"
    ch = "n/a" if r["day_change"] is None else f"{r['day_change']*100:+.1f}%"
    return f"{r['label']} ${r['close']:,.2f} ({ch})"
