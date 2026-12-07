"""Trailing P/E as it stood on past dates: price on a date ÷ trailing-twelve-month diluted EPS known
by that day's close.

How the EPS is built (SEC XBRL companyconcept + submissions):

- Periods are identified by their `start`/`end` dates and duration, never by `fy`/`fp`, which
  describe the filing a fact appeared in, not the period it measures.
- For each period the earliest-filed value is used. A later restatement (or a comparative re-cast
  in a later filing) is ignored: it was not known on the earlier date.
- Quarters 1–3 are the reported three-month diluted EPS. The fourth quarter is derived as full year
  minus nine-month year-to-date from net income and diluted shares, since EPS does not add up:
  Q4 shares are the day-weighted remainder of the FY and 9M weighted averages. Fallbacks, labeled in
  the output: a reported three-month Q4, then FY EPS − 9M EPS.
- A value is in the share units of the date it was first filed. Splits dated after that filing
  (from the price provider) convert it to today's units, which match the provider's split-adjusted,
  not dividend-adjusted, close.
- A period's value is known from the acceptance time of its first filing, or from an earlier
  earnings 8-K (Item 2.02) for the same period. Something accepted after 16:00 New York time counts
  from the next session's close.
- TTM is the latest four contiguous known quarters. If one is missing the TTM is unavailable for
  that date rather than built from older quarters. Zero or negative TTM EPS prints "n/m".

Coverage: XBRL starts in 2009 (2011 for smaller filers), so a history starts around 2010. Foreign
private issuers (20-F/40-F) file no quarterly us-gaap facts and are unsupported.
"""
from __future__ import annotations

import bisect
import datetime as dt
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from .edgar import (CONCEPT_URL, DOMESTIC_PERIODIC, FOREIGN_MSG, NOT_MAPPED_MSG, EdgarClient,
                    is_foreign_filer)
from .prices import PriceProvider, ProviderError, Split, split_factor

ET = ZoneInfo("America/New_York")
UTC = dt.timezone.utc
EPS_TAGS = ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"]
NI_TAGS = ["NetIncomeLossAvailableToCommonStockholdersDiluted", "NetIncomeLoss"]
SHARES_TAG = "WeightedAverageNumberOfDilutedSharesOutstanding"
Q_DAYS = (80, 100)
NINE_DAYS = (250, 290)
FY_DAYS = (350, 380)
EIGHT_K_WINDOW_DAYS = 100   # a first filing later than this after period end is a comparative, not the release
COVERAGE_NOTE = ("EDGAR XBRL history starts in 2009 (2011 for smaller filers), so no P/E before then; "
                 "foreign filers (20-F/40-F) are unsupported")


class Unsupported(Exception):
    """The symbol cannot be valued from EDGAR (not mapped, foreign filer, no EPS facts)."""


@dataclass(frozen=True)
class Fact:
    tag: str
    start: dt.date
    end: dt.date
    val: float
    filed: dt.date
    accn: str
    form: str

    @property
    def days(self) -> int:
        return (self.end - self.start).days


@dataclass
class Quarter:
    start: dt.date
    end: dt.date
    eps: float                    # today's share units
    known_at: dt.datetime         # UTC
    known_via: str
    method: str
    facts: List[Fact] = field(default_factory=list)
    as_filed: Optional[float] = None
    factor: Optional[float] = None   # split divisor applied to a reported value; None when derived
    evidence: Optional[str] = None


@dataclass
class Timing:
    accepted: Dict[str, dt.datetime]                      # accession -> acceptance time (UTC)
    eight_ks: List[Tuple[dt.datetime, dt.date, str]]      # Item 2.02 8-Ks: (accepted, filed, accession)


@dataclass
class TTM:
    eps: float
    quarters: List[Quarter]
    evidence: Optional[str] = None


# ----------------------------------------------------------------------------- facts
def parse_facts(concept: Optional[dict], tag: str) -> List[Fact]:
    if not concept:
        return []
    units = concept.get("units", {})
    rows = next((units[u] for u in ("USD/shares", "USD", "shares") if u in units), None)
    if rows is None:
        rows = next(iter(units.values()), [])
    out = []
    for x in rows:
        if x.get("form") not in DOMESTIC_PERIODIC or not x.get("start") or x.get("val") is None:
            continue
        out.append(Fact(tag, dt.date.fromisoformat(x["start"]), dt.date.fromisoformat(x["end"]), float(x["val"]),
                        dt.date.fromisoformat(x["filed"]), x.get("accn", ""), x["form"]))
    return out


def first_filed(facts: List[Fact]) -> Dict[Tuple[dt.date, dt.date], Fact]:
    out: Dict[Tuple[dt.date, dt.date], Fact] = {}
    for f in facts:
        k = (f.start, f.end)
        if k not in out or (f.filed, f.accn) < (out[k].filed, out[k].accn):
            out[k] = f
    return out


def timing_from_filings(filings: List[dict]) -> Timing:
    accepted = {f["accession"]: f["accepted"] for f in filings if f.get("accepted")}
    eks = [(f["accepted"] or dt.datetime.combine(dt.date.fromisoformat(f["filed"]), dt.time(17, 30), ET).astimezone(UTC),
            dt.date.fromisoformat(f["filed"]), f["accession"])
           for f in filings if f["form"] == "8-K" and "2.02" in (f.get("items") or "").split(",")]
    return Timing(accepted, sorted(eks))


def close_time(d: dt.date) -> dt.datetime:
    return dt.datetime.combine(d, dt.time(16, 0), ET).astimezone(UTC)


def _fact_known(f: Fact, timing: Timing) -> Tuple[dt.datetime, str]:
    t = timing.accepted.get(f.accn)
    if t is None:  # acceptance time unknown: assume after the close on the filing date (the later choice)
        t = dt.datetime.combine(f.filed, dt.time(17, 30), ET).astimezone(UTC)
    return t, f"{f.form} {f.accn}"


def _known(period_end: dt.date, f: Fact, timing: Timing) -> Tuple[dt.datetime, str]:
    """When the value for a period ending `period_end`, first filed as `f`, became known."""
    t, via = _fact_known(f, timing)
    if (f.filed - period_end).days > EIGHT_K_WINDOW_DAYS:
        return t, via
    for acc_t, filed, accn in timing.eight_ks:
        if filed > period_end and acc_t < t:
            return acc_t, f"8-K Item 2.02 {accn}"
    return t, via


def _in(days: int, rng: Tuple[int, int]) -> bool:
    return rng[0] <= days <= rng[1]


def build_quarters(eps: List[Fact], ni_by_tag: List[List[Fact]], shares: List[Fact],
                   splits: List[Split], timing: Timing) -> List[Quarter]:
    eps_ff = first_filed(eps)
    ni_ffs = [first_filed(x) for x in ni_by_tag]
    sh_ff = first_filed(shares)
    quarters: Dict[Tuple[dt.date, dt.date], Quarter] = {}

    for (s, e), f in eps_ff.items():
        if not _in(f.days, Q_DAYS):
            continue
        fac = split_factor(splits, f.filed)
        t, via = _known(e, f, timing)
        quarters[(s, e)] = Quarter(s, e, f.val / fac, t, via, "reported 3-month diluted EPS", [f], f.val, fac)

    fy_spans = {k for d in [eps_ff, sh_ff, *ni_ffs] for k, f in d.items() if _in(f.days, FY_DAYS)}
    for s, e in sorted(fy_spans):
        nine = None
        for d in [sh_ff, *ni_ffs, eps_ff]:
            for (s9, e9), f in d.items():
                if abs((s9 - s).days) <= 3 and _in(f.days, NINE_DAYS) and _in((e - e9).days, Q_DAYS):
                    nine = (s9, e9)
                    break
            if nine:
                break
        if not nine:
            continue
        q4 = (nine[1] + dt.timedelta(days=1), e)
        d_fy, d_9, d_q = (e - s).days + 1, (nine[1] - nine[0]).days + 1, (e - q4[0]).days + 1
        q: Optional[Quarter] = None
        sh_fy, sh_9 = sh_ff.get((s, e)), sh_ff.get(nine)
        for ni_ff in ni_ffs:
            ni_fy, ni_9 = ni_ff.get((s, e)), ni_ff.get(nine)
            if not (ni_fy and ni_9 and sh_fy and sh_9):
                continue
            f_fy, f_9 = split_factor(splits, sh_fy.filed), split_factor(splits, sh_9.filed)
            fy_sh, n9_sh = sh_fy.val * f_fy, sh_9.val * f_9
            q_sh = (fy_sh * d_fy - n9_sh * d_9) / d_q
            q_ni = ni_fy.val - ni_9.val
            if 0.5 * fy_sh <= q_sh <= 2 * fy_sh:
                val, how = q_ni / q_sh, (f"derived: ({ni_fy.tag} FY − 9M) ÷ implied Q4 diluted shares "
                                         f"{q_sh / 1e6:,.1f}M")
            else:
                val, how = q_ni / fy_sh, f"derived: ({ni_fy.tag} FY − 9M) ÷ FY diluted shares (implied Q4 shares implausible)"
            if f_fy != 1 or f_9 != 1:
                how += f"; shares ×{f_fy:g} (FY) and ×{f_9:g} (9M) for later splits"
            used = [ni_fy, ni_9, sh_fy, sh_9]
            q = Quarter(q4[0], e, val, *_latest_known(used, e, nine[1], timing), how, used)
            break
        if q is None and q4 in quarters:
            continue  # keep the reported three-month Q4
        if q is None:
            e_fy, e_9 = eps_ff.get((s, e)), eps_ff.get(nine)
            if e_fy and e_9:  # each EPS put in today's units before subtracting
                val = e_fy.val / split_factor(splits, e_fy.filed) - e_9.val / split_factor(splits, e_9.filed)
                q = Quarter(q4[0], e, val, *_latest_known([e_fy, e_9], e, nine[1], timing),
                            "FY EPS − 9M EPS (approximate: EPS is not additive)", [e_fy, e_9])
        if q is not None and _in((e - q4[0]).days, Q_DAYS):
            quarters[q4] = q
    return sorted(quarters.values(), key=lambda q: q.end)


def _latest_known(facts: List[Fact], fy_end: dt.date, nine_end: dt.date, timing: Timing) -> Tuple[dt.datetime, str]:
    best: Optional[Tuple[dt.datetime, str]] = None
    for f in facts:
        k = _known(fy_end if _in(f.days, FY_DAYS) else nine_end, f, timing)
        if best is None or k[0] > best[0]:
            best = k
    assert best is not None
    return best


# ----------------------------------------------------------------------------- TTM
def ttm_at(quarters: List[Quarter], t: dt.datetime) -> Tuple[Optional[TTM], str]:
    known = [q for q in quarters if q.known_at < t]
    if not known:
        return None, "no quarter known yet"
    chain = [max(known, key=lambda q: q.end)]
    for _ in range(3):
        cur = chain[-1]
        want = cur.start - dt.timedelta(days=1)
        prev = [q for q in known if abs((q.end - want).days) <= 7]
        if not prev:
            return None, f"the quarter ending about {want} was not known yet (or is missing in EDGAR)"
        chain.append(min(prev, key=lambda q: abs((q.end - want).days)))
    if not _in((chain[0].end - chain[-1].start).days, FY_DAYS):
        return None, "the latest four quarters do not span a year"
    return TTM(sum(q.eps for q in chain), list(reversed(chain))), ""


class TTMSeries:
    """TTM as a step function of time: it changes only when a quarter becomes known."""

    def __init__(self, quarters: List[Quarter]):
        self.events = sorted({q.known_at for q in quarters})
        self.values = [ttm_at(quarters, ev + dt.timedelta(microseconds=1)) for ev in self.events]

    def at(self, t: dt.datetime) -> Tuple[Optional[TTM], str]:
        i = bisect.bisect_left(self.events, t) - 1
        if i < 0:
            return None, "no quarter known yet"
        return self.values[i]

    def first_available(self) -> Optional[dt.datetime]:
        for ev, (ttm, _) in zip(self.events, self.values):
            if ttm is not None:
                return ev
        return None


# ----------------------------------------------------------------------------- loading
@dataclass
class Inputs:
    symbol: str
    cik: str
    name: str
    quarters: List[Quarter]
    splits: List[Split]
    series: TTMSeries
    urls: Dict[str, str]
    split_evidence: Dict[dt.date, str]


def load_inputs(client: EdgarClient, provider: PriceProvider, symbol: str, log) -> Inputs:
    sym = symbol.upper()
    cik = client.cik(sym)
    if not cik:
        raise Unsupported(NOT_MAPPED_MSG.format(sym=sym))
    meta, filings = client.submissions(cik)
    if is_foreign_filer(filings):
        raise Unsupported(FOREIGN_MSG.format(sym=sym))
    urls: Dict[str, str] = {}

    def concept(tag: str) -> List[Fact]:
        urls[tag] = CONCEPT_URL.format(cik=cik, tag=tag)
        return parse_facts(client.concept(cik, tag), tag)

    eps: List[Fact] = []
    for tag in EPS_TAGS:
        eps = concept(tag)
        if eps:
            break
    if not eps:
        raise Unsupported(f"{sym}: no diluted EPS facts from 10-K/10-Q filings in EDGAR")
    ni_by_tag = [concept(t) for t in NI_TAGS]
    shares = concept(SHARES_TAG)
    splits = provider.splits(sym)
    split_ev = {s.date: log.add(provider.name, sym, "split", s.ratio, key={"date": s.date.isoformat()},
                                request=provider.request(sym)) for s in splits}
    quarters = build_quarters(eps, ni_by_tag, shares, splits, timing_from_filings(filings))
    for q in quarters:
        ids = [log.add("sec.xbrl", sym, f.tag, f.val, request={"url": urls[f.tag]},
                       key={"start": f.start.isoformat(), "end": f.end.isoformat(), "accn": f.accn,
                            "filed": f.filed.isoformat(), "form": f.form})
               for f in q.facts]
        ids += [split_ev[s.date] for s in splits if any(s.date > f.filed for f in q.facts)]
        q.evidence = log.add("longview", sym, "eps_quarter", round(q.eps, 6),
                             key={"start": q.start.isoformat(), "end": q.end.isoformat()}, inputs=ids,
                             note=f"{q.method}; known {q.known_at.astimezone(ET):%Y-%m-%d %H:%M} ET via {q.known_via}")
    return Inputs(sym, cik, meta.get("name", sym), quarters, splits, TTMSeries(quarters), urls, split_ev)


def _ttm_evidence(log, inp: Inputs, ttm: TTM, d: dt.date) -> str:
    if ttm.evidence is None:
        ttm.evidence = log.add("longview", inp.symbol, "ttm_eps", round(ttm.eps, 6),
                               key={"as_of_close": d.isoformat()}, inputs=[q.evidence for q in ttm.quarters])
    return ttm.evidence


def pe_value(close: float, ttm: Optional[TTM]):
    if ttm is None:
        return None
    if ttm.eps <= 0:
        return "n/m"
    return close / ttm.eps


def fmt_pe(pe) -> str:
    if pe is None:
        return "n/a"
    if pe == "n/m":
        return "n/m"
    return f"{pe:.1f}x"


# ----------------------------------------------------------------------------- pe-at
def pe_at(inp: Inputs, provider: PriceProvider, dates: List[dt.date], log) -> List[dict]:
    out = []
    for d in dates:
        r: dict = {"date": d.isoformat()}
        try:
            bars = provider.daily_bars(inp.symbol, d - dt.timedelta(days=10), d)
        except ProviderError as e:
            r.update(error=str(e))
            out.append(r)
            continue
        bar = next((b for b in reversed(bars) if b.complete and b.date <= d), None)
        if bar is None:
            r.update(error=f"no completed daily bar on or before {d}")
            out.append(r)
            continue
        close_ev = log.add(provider.name, inp.symbol, "close", bar.close, key={"date": bar.date.isoformat()},
                           request=provider.request(inp.symbol, d - dt.timedelta(days=10), d))
        r.update(bar_date=bar.date.isoformat(), close=bar.close, close_evidence=close_ev)
        if bar.date != d:
            r["note"] = f"no session on {d}: close of {bar.date} used"
        ttm, why = inp.series.at(close_time(bar.date))
        if ttm is None:
            first = inp.series.first_available()
            r.update(ttm_eps=None, pe=None, reason=why,
                     coverage=COVERAGE_NOTE + (f"; for {inp.symbol} the first TTM is known from "
                                               f"{first.astimezone(ET):%Y-%m-%d %H:%M} ET" if first else ""))
            out.append(r)
            continue
        pe = pe_value(bar.close, ttm)
        tev = _ttm_evidence(log, inp, ttm, bar.date)
        pev = log.add("longview", inp.symbol, "pe_ttm", pe if pe == "n/m" else round(pe, 4),
                      key={"date": bar.date.isoformat()}, inputs=[close_ev, tev])
        r.update(ttm_eps=ttm.eps, ttm_evidence=tev, pe=pe, pe_evidence=pev,
                 quarters=[_qdict(q) for q in ttm.quarters])
        out.append(r)
    return out


def _qdict(q: Quarter) -> dict:
    return {"start": q.start.isoformat(), "end": q.end.isoformat(), "eps": q.eps, "as_filed": q.as_filed,
            "split_divisor": q.factor, "known_at": q.known_at.astimezone(ET).isoformat(timespec="minutes"),
            "known_via": q.known_via, "method": q.method, "evidence": q.evidence,
            "facts": [{"tag": f.tag, "start": f.start.isoformat(), "end": f.end.isoformat(), "val": f.val,
                       "filed": f.filed.isoformat(), "accn": f.accn, "form": f.form} for f in q.facts]}


def render_pe_at(inp: Inputs, provider: PriceProvider, results: List[dict]) -> str:
    out = [f"{inp.name} ({inp.symbol}, CIK {inp.cik}) — trailing P/E: close ÷ TTM diluted EPS known by that close",
           f"EPS: SEC EDGAR XBRL, first-filed values in today's share units · price: {provider.name} "
           "regular-session close, split-adjusted, not dividend-adjusted"]
    for r in results:
        out.append("")
        if r.get("error"):
            out.append(f"{r['date']}: FAILED — {r['error']}")
            continue
        head = f"{r['date']}: close ${r['close']:,.2f}"
        if r.get("note"):
            head += f" ({r['note']})"
        if r.get("pe") is None:
            out.append(head + f" · TTM EPS n/a — {r['reason']}")
            out.append(f"  coverage: {r['coverage']}")
            continue
        out.append(head + f" · TTM EPS ${r['ttm_eps']:,.4f} · P/E {fmt_pe(r['pe'])}")
        if r["pe"] == "n/m":
            out.append("  n/m: trailing EPS is zero or negative")
        out.append(f"  evidence: close {r['close_evidence']} · TTM {r['ttm_evidence']} · P/E {r['pe_evidence']}")
        out.append(f"  {'quarter':<25} {'EPS now':>9} {'as filed':>9} {'÷split':>6}  {'known (ET)':<17} via / method")
        for q in r["quarters"]:
            af = f"{q['as_filed']:.2f}" if q["as_filed"] is not None else "—"
            dv = f"{q['split_divisor']:g}" if q["split_divisor"] is not None else "—"
            out.append(f"  {q['start']} → {q['end']} {q['eps']:>9.4f} {af:>9} {dv:>6}  "
                       f"{q['known_at'][:16].replace('T', ' '):<17} {q['known_via']} · {q['method']}")
    return "\n".join(out) + "\n"


# ----------------------------------------------------------------------------- history
WINDOWS = [("1y", 1), ("3y", 3), ("5y", 5), ("10y", 10), ("all", None)]


def _quantile(sorted_vals: List[float], p: float) -> float:
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = p * (len(sorted_vals) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def percentile_of(vals: List[float], x: float) -> float:
    """Share of values at or below x, in percent."""
    return 100.0 * sum(1 for v in vals if v <= x) / len(vals)


def history(inp: Inputs, provider: PriceProvider, log, start: Optional[dt.date] = None,
            today: Optional[dt.date] = None) -> dict:
    today = today or dt.date.today()
    first = inp.series.first_available()
    if first is None:
        return {"symbol": inp.symbol, "error": "no four contiguous quarters of EPS in EDGAR",
                "coverage": COVERAGE_NOTE}
    begin = max(first.astimezone(ET).date(), start or dt.date.min)
    req = provider.request(inp.symbol, begin, today)
    bars = [b for b in provider.daily_bars(inp.symbol, begin, today) if b.complete]
    series: List[Tuple[dt.date, float, object]] = []
    gaps = 0
    for b in bars:
        ttm, _ = inp.series.at(close_time(b.date))
        if ttm is None:
            gaps += 1 if series else 0  # before the first TTM is not a gap
            continue
        log.add(provider.name, inp.symbol, "close", b.close, key={"date": b.date.isoformat()}, request=req)
        series.append((b.date, b.close, pe_value(b.close, ttm)))
    if not series:
        return {"symbol": inp.symbol, "error": "no session with both a close and a TTM EPS", "coverage": COVERAGE_NOTE}
    last_d, last_close, last_pe = series[-1]
    ttm, _ = inp.series.at(close_time(last_d))
    assert ttm is not None
    close_ev = log.add(provider.name, inp.symbol, "close", last_close, key={"date": last_d.isoformat()}, request=req)
    tev = _ttm_evidence(log, inp, ttm, last_d)
    pev = log.add("longview", inp.symbol, "pe_ttm", last_pe if last_pe == "n/m" else round(last_pe, 4),
                  key={"date": last_d.isoformat()}, inputs=[close_ev, tev])
    windows = []
    for label, yrs in WINDOWS:
        lo = dt.date(last_d.year - yrs, last_d.month, min(last_d.day, 28)) if yrs else dt.date.min
        w = [pe for d, _, pe in series if d > lo]
        vals = sorted(v for v in w if v != "n/m")
        if yrs and series[0][0] > lo:
            continue  # history shorter than this window
        row = {"window": label, "sessions": len(w), "nm_sessions": len(w) - len(vals)}
        if vals:
            row.update(min=vals[0], p25=_quantile(vals, .25), median=_quantile(vals, .5), p75=_quantile(vals, .75),
                       max=vals[-1], current_percentile=None if last_pe == "n/m" else percentile_of(vals, last_pe))
            row["evidence"] = log.add("longview", inp.symbol, "pe_ttm_window_stats",
                                      {k: (round(v, 4) if isinstance(v, float) else v) for k, v in row.items()},
                                      key={"window": label, "through": last_d.isoformat(),
                                           "from": series[0][0].isoformat()}, inputs=[pev])
        windows.append(row)
    return {"symbol": inp.symbol, "name": inp.name, "cik": inp.cik, "from": series[0][0].isoformat(),
            "to": last_d.isoformat(), "sessions": len(series), "gap_sessions": gaps,
            "current": {"date": last_d.isoformat(), "close": last_close, "ttm_eps": ttm.eps, "pe": last_pe,
                        "close_evidence": close_ev, "ttm_evidence": tev, "pe_evidence": pev},
            "windows": windows, "coverage": COVERAGE_NOTE + f"; this series starts {series[0][0]}"}


def render_history(h: dict, provider: PriceProvider) -> str:
    if h.get("error"):
        return f"{h['symbol']}: {h['error']}\ncoverage: {h['coverage']}\n"
    c = h["current"]
    out = [f"{h['name']} ({h['symbol']}, CIK {h['cik']}) — trailing P/E history: each close ÷ TTM diluted EPS known by it",
           f"EPS: SEC EDGAR XBRL first-filed values · price: {provider.name} split-adjusted, not dividend-adjusted closes",
           f"coverage: {h['coverage']} · {h['sessions']:,} sessions {h['from']} → {h['to']}"
           + (f" · {h['gap_sessions']} session(s) skipped: a quarter missing in EDGAR" if h["gap_sessions"] else ""),
           "",
           f"current ({c['date']}): close ${c['close']:,.2f} · TTM EPS ${c['ttm_eps']:,.4f} · P/E {fmt_pe(c['pe'])}"
           f"   [P/E {c['pe_evidence']}]"]
    if c["pe"] == "n/m":
        out.append("n/m: trailing EPS is zero or negative, so the current multiple has no percentile")
    out.append("")
    out.append(f"  {'window':<6} {'sessions':>8} {'n/m':>5} {'min':>7} {'p25':>7} {'median':>7} {'p75':>7} {'max':>7} {'current pct':>11}")
    for w in h["windows"]:
        if "min" not in w:
            out.append(f"  {w['window']:<6} {w['sessions']:>8} {w['nm_sessions']:>5}   (every session n/m)")
            continue
        pct = "n/m" if w["current_percentile"] is None else f"{w['current_percentile']:.0f}"
        out.append(f"  {w['window']:<6} {w['sessions']:>8,} {w['nm_sessions']:>5} {w['min']:>6.1f}x {w['p25']:>6.1f}x "
                   f"{w['median']:>6.1f}x {w['p75']:>6.1f}x {w['max']:>6.1f}x {pct:>11}")
    out.append("")
    out.append("percentile = share of sessions in the window whose P/E was at or below today's; n/m sessions excluded. "
               "GAAP EPS includes one-offs (equity-stake marks, impairments) that can distort a multiple.")
    return "\n".join(out) + "\n"
