"""`screen divergence`: price change against trailing-EPS change over the same span (Lynch's earnings line).

For each symbol, the close on the window's start and end dates is paired with the trailing-twelve-month
diluted EPS known by that close (`data.valuation.pe_at`, so a past date never sees later EPS). Then

    price change  p = close_end / close_start - 1
    EPS change    e = ttm_end / ttm_start - 1
    gap           g = e - p                  (points; positive = earnings outran price)
    P/E change      = (1 + p) / (1 + e) - 1

Over a span of N years, p and e are annualized ((1 + x) ** (1 / N) - 1) before classifying, so the same
thresholds apply to any span. Classes, checked in this order (all values are fractions):

    inverse           g <= -0.15, or (e <= -0.05 and p >= 0)   price ran ahead of earnings, or rose while they fell
    gap               p <= 0.05 and e >= -0.02 and g >= 0.20   price down or flat while EPS held or rose
    mild-gap          p <= 0.05 and e >= -0.02 and g >= 0.10
    falling-earnings  e <= -0.05                              price fell with (or behind) a falling earnings line
    tracking          anything else                           price and earnings moved together

A class is part 1 of the two-part test only (is there a real gap?). Part 2 (is the earnings power durable?)
is judgment and belongs to the agent. A name is not computable when EDGAR cannot value it (foreign filer,
not in SEC's ticker map, no EPS facts), a close or a TTM EPS is missing at either end, or either TTM EPS
is zero or negative (the ratio means nothing; use an FCF-per-share line instead).
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Dict, List, Optional

import yaml

from .config import Config
from .data import valuation as V
from .data.edgar import EdgarError
from .data.prices import ProviderError

THRESHOLDS = {"inverse_gap": -0.15, "inverse_eps": -0.05, "price_flat": 0.05, "eps_held": -0.02,
              "gap": 0.20, "mild_gap": 0.10, "falling_eps": -0.05}
ORDER = ["gap", "mild-gap", "tracking", "falling-earnings", "inverse"]
LEGEND = ("classes (annualized changes): gap = price ≤ +5% and EPS ≥ −2% and EPS − price ≥ 20 pts · "
          "mild-gap = same with ≥ 10 pts · inverse = EPS − price ≤ −15 pts, or EPS ≤ −5% while price rose · "
          "falling-earnings = EPS ≤ −5% · tracking = the rest. A class is part 1 of the two-part test "
          "(is there a gap?); part 2 (is the earnings power durable?) is judgment.")


def annualize(x: float, years: float) -> float:
    return (1 + x) ** (1 / years) - 1 if years != 1 else x


def classify(p: float, e: float) -> str:
    """Class for annualized price change p and EPS change e (fractions)."""
    t = THRESHOLDS
    g = e - p
    if g <= t["inverse_gap"] or (e <= t["inverse_eps"] and p >= 0):
        return "inverse"
    if p <= t["price_flat"] and e >= t["eps_held"]:
        if g >= t["gap"]:
            return "gap"
        if g >= t["mild_gap"]:
            return "mild-gap"
    if e <= t["falling_eps"]:
        return "falling-earnings"
    return "tracking"


def shift_years(d: dt.date, years: int) -> dt.date:
    try:
        return d.replace(year=d.year - years)
    except ValueError:  # 29 February
        return d.replace(year=d.year - years, day=28)


# ----------------------------------------------------------------------------- default symbols
_HEADING = re.compile(r"^###\s+([A-Z][A-Z0-9.\-]{0,9})\s+[—–-]")
_COMMENT = re.compile(r"<!--.*?-->", re.S)


def _md(path: Path) -> str:
    return _COMMENT.sub("", path.read_text()) if path.exists() else ""


def watchlist_symbols(path: Path) -> List[str]:
    """`### SYM — Name` headings in the watchlist, outside HTML comments."""
    out = []
    for line in _md(path).splitlines():
        m = _HEADING.match(line.strip())
        if m and m.group(1) not in out:
            out.append(m.group(1))
    return out


def bench_symbols(path: Path) -> List[str]:
    """First cell of each row of the table under `## Roster` in the bench file."""
    out, inside = [], False
    for line in _md(path).splitlines():
        s = line.strip()
        if s.startswith("## "):
            inside = s[3:].strip().lower().startswith("roster")
            continue
        if not inside or not s.startswith("|"):
            continue
        cell = s.strip("|").split("|")[0].strip().strip("*").strip()
        cell = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", cell).strip()
        if not cell or set(cell) <= set("-: ") or cell.lower() in ("name", "symbol", "ticker"):
            continue
        sym = cell.split()[0].upper()
        if re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}", sym) and sym not in out:
            out.append(sym)
    return out


def default_symbols(cfg: Config, levels: dict) -> List[str]:
    """Levels-file names (any status), held active positions, watchlist headings, then the bench roster."""
    from .holdings import resolve_role
    syms: List[str] = [str(s).upper() for s in (levels.get("names") or {})]
    if cfg.holdings_path and cfg.holdings_path.exists():
        data = yaml.safe_load(cfg.holdings_path.read_text()) or {}
        for key, entries in (data.get("sleeves") or {}).items():
            sl = cfg.sleeves.get(key)
            for e in entries or []:
                if not isinstance(e, dict) or not e.get("symbol"):
                    continue
                s = str(e["symbol"]).upper().replace("/", ".")
                if sl is not None and s in sl.cash_equivalents:
                    continue
                if e.get("role") not in (None, "core", "active"):
                    continue
                if resolve_role(cfg, s, e.get("role")) == "core":
                    continue
                syms.append(s)
    raw = yaml.safe_load((cfg.root / "longview.yaml").read_text()) or {}
    paths = raw.get("paths") or {}
    syms += watchlist_symbols(cfg.root / str(paths.get("watchlist") or "context/watchlist.md"))
    syms += bench_symbols(cfg.root / str(paths.get("bench") or "context/bench.md"))
    out: List[str] = []
    for s in syms:
        if s not in out:
            out.append(s)
    return out


# ----------------------------------------------------------------------------- the screen
def _row_for(sym: str, inp: V.Inputs, provider, start: dt.date, end: dt.date, years: int, log) -> dict:
    r0, r1 = V.pe_at(inp, provider, [start, end], log)
    row: dict = {"symbol": sym, "name": inp.name}
    for label, r in (("start", r0), ("end", r1)):
        if r.get("error"):
            return {**row, "computable": False, "failure": True, "reason": f"no close for the {label} date: {r['error']}"}
        if r.get("ttm_eps") is None:
            return {**row, "computable": False, "failure": False,
                    "reason": f"no trailing EPS known at the {label} date ({r['bar_date']}): {r.get('reason')}"}
    for label, r in (("start", r0), ("end", r1)):
        row[label] = {"date": r["bar_date"], "close": r["close"], "ttm_eps": r["ttm_eps"],
                      "pe": None if r["pe"] == "n/m" else r["pe"], "close_evidence": r["close_evidence"],
                      "ttm_evidence": r["ttm_evidence"], "pe_evidence": r["pe_evidence"]}
        if r.get("note"):
            row[label]["note"] = r["note"]
    if r0["ttm_eps"] <= 0 or r1["ttm_eps"] <= 0:
        return {**row, "computable": False, "failure": False,
                "reason": f"trailing EPS is zero or negative (start {r0['ttm_eps']:.2f}, end {r1['ttm_eps']:.2f}): "
                          "the earnings line is not meaningful; use free cash flow per share instead"}
    p = r1["close"] / r0["close"] - 1
    e = r1["ttm_eps"] / r0["ttm_eps"] - 1
    pa, ea = annualize(p, years), annualize(e, years)
    cls = classify(pa, ea)
    row.update(computable=True, price_change=p, eps_change=e, pe_change=(1 + p) / (1 + e) - 1,
               price_change_ann=pa, eps_change_ann=ea, gap=ea - pa, cls=cls)
    row["evidence"] = log.add("longview", sym, "divergence",
                              {"price_change": round(p, 6), "eps_change": round(e, 6), "gap_ann": round(ea - pa, 6),
                               "class": cls},
                              key={"from": row["start"]["date"], "to": row["end"]["date"], "years": years},
                              inputs=[row["start"]["close_evidence"], row["start"]["ttm_evidence"],
                                      row["end"]["close_evidence"], row["end"]["ttm_evidence"]])
    return row


def divergence(client, provider, symbols: List[str], years: int, end: dt.date, log) -> dict:
    start = shift_years(end, years)
    rows: List[dict] = []
    for sym in symbols:
        sym = sym.upper()
        try:
            inp = V.load_inputs(client, provider, sym, log)
            rows.append(_row_for(sym, inp, provider, start, end, years, log))
        except V.Unsupported as e:
            rows.append({"symbol": sym, "computable": False, "failure": False, "reason": str(e)})
        except (EdgarError, ProviderError) as e:
            rows.append({"symbol": sym, "computable": False, "failure": True, "reason": f"fetch failed: {e}"})
    ok = sorted((r for r in rows if r["computable"]), key=lambda r: -r["gap"])
    bad = [r for r in rows if not r["computable"]]
    return {"from": start.isoformat(), "to": end.isoformat(), "years": years, "thresholds": THRESHOLDS,
            "rows": ok, "not_computable": bad}


def exit_code(res: dict) -> int:
    """1 when a fetch failed (the screen is incomplete for a reason that may clear); 0 otherwise."""
    return 1 if any(r.get("failure") for r in res["not_computable"]) else 0


def _pct(x: float) -> str:
    return f"{x * 100:+.1f}%"


def _pe(x: Optional[float]) -> str:
    return "n/m" if x is None else f"{x:.1f}x"


def render(res: dict, provider_name: str) -> str:
    n = res["years"]
    span = "1 year" if n == 1 else f"{n} years"
    out = [f"Price vs earnings line over {span} ({res['from']} → {res['to']}): close ÷ trailing diluted EPS known "
           f"at each date", f"EPS: SEC EDGAR XBRL first-filed values · price: {provider_name} split-adjusted, "
           "not dividend-adjusted closes", ""]
    if res["rows"]:
        ann = "" if n == 1 else " /yr"
        out.append(f"| Symbol | Close then | Close now | Price Δ | TTM EPS then | TTM EPS now | EPS Δ | P/E then → now "
                   f"| Gap pts{ann} | Class |")
        out.append("|---|---|---|---|---|---|---|---|---|---|")
        for r in res["rows"]:
            s, e = r["start"], r["end"]
            out.append(f"| {r['symbol']} | ${s['close']:,.2f} ({s['date']}) | ${e['close']:,.2f} ({e['date']}) | "
                       f"{_pct(r['price_change'])} | ${s['ttm_eps']:,.2f} | ${e['ttm_eps']:,.2f} | {_pct(r['eps_change'])} | "
                       f"{_pe(s['pe'])} → {_pe(e['pe'])} | {r['gap'] * 100:+.1f} | {r['cls']} |")
        out.append("")
        out.append("evidence: " + " · ".join(f"{r['symbol']} {r['evidence']}" for r in res["rows"]))
    else:
        out.append("No symbol could be computed.")
    if res["not_computable"]:
        out.append("")
        out.append("Not computable:")
        for r in res["not_computable"]:
            out.append(f"- {r['symbol']}: {r['reason']}" + (" [FAILED: rerun later]" if r.get("failure") else ""))
    out.append("")
    out.append(LEGEND)
    if n != 1:
        out.append(f"Price Δ and EPS Δ are over the whole {span}; the gap and the class use annualized changes.")
    return "\n".join(out) + "\n"
