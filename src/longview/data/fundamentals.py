"""`edgar fundamentals`: annual series from SEC XBRL companyfacts.

Revenue, operating income, net income, diluted EPS and shares, CFO, capex, FCF (CFO − capex), D&A,
margins, FCF per share, effective tax rate and a labeled ROIC. For each fiscal year the latest-filed
value wins, so the series reflects restatements; this is a different rule from `valuation`, which
uses what was known on a date.

Tag merging: companies move between us-gaap tags over time (Revenues → RevenueFromContract…,
capex tag changes), so each metric fills each year from the highest-priority tag that has it.
Revenue takes the max across its tag family per year, because the ASC 606 contract tag can cover
only part of revenue (lease income at a REIT, for one).

A filer that reports EPS per share class has no EPS or share count in companyfacts, which omits
dimensioned facts; `class_series` fills those two columns from the 10-Ks' own XBRL (`classfacts`).

A year is the fiscal year containing most of the period: the end date's year, except a 52/53-week
year ending in the first week of January belongs to the year before.
"""
from __future__ import annotations

import datetime as dt
from typing import Dict, List, Optional, Tuple

from .classfacts import ClassFacts, reproduces
from .prices import Split, split_factor

FLOW_TAGS = {
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
    "cfo": ["NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
              "PaymentsToAcquireOtherProductiveAssets",
              "PaymentsToAcquirePropertyPlantAndEquipmentAndIntangibleAssets"],
    "dna": ["DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet",
            "DepreciationAndAmortization"],
    "interest_expense": ["InterestExpense", "InterestAndDebtExpense"],
    "tax_provision": ["IncomeTaxExpenseBenefit"],
    "pretax_income": ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                      "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"],
    "diluted_eps": ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"],
    "diluted_shares": ["WeightedAverageNumberOfDilutedSharesOutstanding"],
}
STOCK_TAGS = {
    "assets": ["Assets"],
    "equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue",
             "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"],
    "lt_debt": ["LongTermDebtNoncurrent", "LongTermDebt"],
    "lt_debt_current": ["LongTermDebtCurrent"],
}
# Max-per-year family. Excludes the IncludingAssessedTax variant to avoid counting sales tax.
REVENUE_FAMILY = ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
                  "SalesRevenueServicesNet", "SalesRevenueGoodsNet"]
PER_SHARE = {"diluted_eps"}
SHARE_COUNT = {"diluted_shares"}
ANNUAL_FORMS = {"10-K", "10-K/A", "10-KT"}


def fiscal_year(end: dt.date) -> int:
    return end.year - 1 if (end.month == 1 and end.day <= 7) else end.year


def _units(cf: dict, tag: str) -> List[dict]:
    try:
        units = cf["facts"]["us-gaap"][tag]["units"]
    except KeyError:
        return []
    for u in ("USD", "USD/shares", "shares"):
        if u in units:
            return units[u]
    return next(iter(units.values()), [])


def _later(a: dict, b: Optional[dict]) -> bool:
    return b is None or (a.get("filed", ""), a.get("accn", "")) > (b.get("filed", ""), b.get("accn", ""))


def annual_flow(items: List[dict]) -> Dict[int, dict]:
    """{fiscal year: latest-filed full-year fact from a 10-K}."""
    out: Dict[int, dict] = {}
    for it in items:
        if it.get("form") not in ANNUAL_FORMS or not it.get("start"):
            continue
        d0, d1 = dt.date.fromisoformat(it["start"]), dt.date.fromisoformat(it["end"])
        if not 340 <= (d1 - d0).days <= 380:
            continue
        y = fiscal_year(d1)
        if _later(it, out.get(y)):
            out[y] = it
    return out


def annual_stock(items: List[dict], fy_ends: Dict[int, str]) -> Dict[int, dict]:
    """{fiscal year: latest-filed instant at that year's fiscal year-end}."""
    out: Dict[int, dict] = {}
    for it in items:
        if it.get("form") not in ANNUAL_FORMS or it.get("start"):
            continue
        y = fiscal_year(dt.date.fromisoformat(it["end"]))
        if fy_ends.get(y) and it["end"] != fy_ends[y]:
            continue
        if _later(it, out.get(y)):
            out[y] = it
    return out


def _merge(cf: dict, tags: List[str], pick) -> Tuple[Dict[int, Tuple[str, dict]], List[str]]:
    merged: Dict[int, Tuple[str, dict]] = {}
    used: List[str] = []
    for tag in tags:
        added = False
        for y, it in pick(_units(cf, tag)).items():
            if y not in merged:
                merged[y] = (tag, it)
                added = True
        if added:
            used.append(tag)
    return merged, used


def _revenue(cf: dict) -> Tuple[Dict[int, Tuple[str, dict]], List[str]]:
    per_year: Dict[int, Tuple[str, dict]] = {}
    used: List[str] = []
    for tag in REVENUE_FAMILY:
        contributed = False
        for y, it in annual_flow(_units(cf, tag)).items():
            if it.get("val") is None:
                continue
            if y not in per_year or it["val"] > per_year[y][1]["val"]:
                per_year[y] = (tag, it)
                contributed = True
        if contributed:
            used.append(tag)
    return per_year, used


def merge_facts(cf: dict, older: dict, older_url: str) -> dict:
    """`cf` with a predecessor registrant's facts added, each of those carrying its own source URL."""
    facts: Dict[str, dict] = {}
    for src, url in ((cf, None), (older, older_url)):
        for ns, tags in src.get("facts", {}).items():
            for tag, body in tags.items():
                for unit, rows in body.get("units", {}).items():
                    dst = facts.setdefault(ns, {}).setdefault(tag, {"units": {}})["units"].setdefault(unit, [])
                    dst += rows if url is None else [{**r, "url": url} for r in rows]
    return {**cf, "facts": facts}


CLASS_NOTE = ("{cols} {sym}'s share class ({member}), from the 10-Ks' own XBRL because EDGAR's API omits "
              "per-class facts; inline-XBRL filings only, so years before the first of those stay '—'")


OMITTED_NOTE = ("dEPS and Shrs(M) are '—' where EDGAR's API has neither for {sym}. It carries only facts reported "
                "without a dimension, so figures reported per share class or tracking stock (the usual cause) "
                "are absent, and the latest 10-K's own XBRL ties no per-class EPS to the ticker {sym} either: "
                "read them from the 10-K itself")


def class_series(cf: dict, sym: str, cls: ClassFacts) -> Tuple[Dict[str, List[str]], str]:
    """Add a share class's EPS to `cf` under its `Tag[member]` name, and its share count when net
    income ÷ that count reproduces the EPS. Returns build_series' `extra` and the note to print."""
    tags = cf["facts"]["us-gaap"]
    tags[cls.name(cls.eps_tag)] = {"units": {"USD/shares": cls.eps}}
    extra = {"diluted_eps": [cls.name(cls.eps_tag)]}
    if reproduces(cls.eps, cls.shares, _units(cf, "NetIncomeLoss")):
        tags[cls.name(cls.shares_tag)] = {"units": {"shares": cls.shares}}
        extra["diluted_shares"] = [cls.name(cls.shares_tag)]
    note = CLASS_NOTE.format(cols="dEPS and Shrs(M) are" if len(extra) == 2 else "dEPS is", sym=sym, member=cls.member)
    return extra, note + ("; it is basic EPS, the only one this filer reports" if cls.basic else "")


def build_series(cf: dict, max_years: int = 15, splits: Optional[List[Split]] = None,
                 extra: Optional[Dict[str, List[str]]] = None):
    """Return (rows, tags_used, facts) where facts[(metric, year)] = (tag, fact, adjusted value).
    `extra` names further tags per metric, tried after the standard ones."""
    series: Dict[str, Dict[int, Tuple[str, dict]]] = {}
    used: Dict[str, str] = {}
    series["revenue"], u = _revenue(cf)
    used["revenue"] = "+".join(u)
    for name, tags in FLOW_TAGS.items():
        series[name], u = _merge(cf, tags + (extra or {}).get(name, []), annual_flow)
        used[name] = "+".join(u)
    fy_ends: Dict[int, str] = {}
    for vals in series.values():
        for y, (_, it) in vals.items():
            fy_ends.setdefault(y, it["end"])
    for name, tags in STOCK_TAGS.items():
        series[name], u = _merge(cf, tags, lambda items: annual_stock(items, fy_ends))
        used[name] = "+".join(u)

    facts: Dict[Tuple[str, int], Tuple[str, dict, float]] = {}
    for name, vals in series.items():
        for y, (tag, it) in vals.items():
            v = float(it["val"])
            if splits and (name in PER_SHARE or name in SHARE_COUNT):
                f = split_factor(splits, dt.date.fromisoformat(it["filed"]))
                v = v / f if name in PER_SHARE else v * f
            facts[(name, y)] = (tag, it, v)

    years = sorted({y for v in series.values() for y in v})[-max_years:]
    rows = []
    for y in years:
        def g(k: str) -> Optional[float]:
            f = facts.get((k, y))
            return f[2] if f else None
        rev, ni, oi = g("revenue"), g("net_income"), g("operating_income")
        cfo, capex = g("cfo"), g("capex")
        fcf = (cfo - capex) if (cfo is not None and capex is not None) else None
        equity, cash, shares = g("equity"), g("cash"), g("diluted_shares")
        debt = (g("lt_debt") or 0.0) + (g("lt_debt_current") or 0.0) if g("lt_debt") is not None else None
        tax, pretax = g("tax_provision"), g("pretax_income")
        tax_rate = (tax / pretax) if (tax is not None and pretax) else None
        nopat = oi * (1 - tax_rate) if (oi is not None and tax_rate is not None) else None
        invested = (equity + debt - (cash or 0.0)) if (equity is not None and debt is not None) else None
        roic = (nopat / invested) if (nopat is not None and invested and invested > 0) else None
        roic_nm = (roic is not None and abs(roic) > 1.0) or (invested is not None and invested <= 0)
        rows.append({
            "year": y, "fy_end": fy_ends.get(y), "revenue": rev, "operating_income": oi, "net_income": ni,
            "diluted_eps": g("diluted_eps"), "diluted_shares": shares, "cfo": cfo, "capex": capex, "fcf": fcf,
            "dna": g("dna"), "assets": g("assets"), "equity": equity, "cash": cash, "debt": debt,
            "net_margin": (ni / rev) if (ni is not None and rev) else None,
            "operating_margin": (oi / rev) if (oi is not None and rev) else None,
            "fcf_margin": (fcf / rev) if (fcf is not None and rev) else None,
            "fcf_per_share": (fcf / shares) if (fcf is not None and shares) else None,
            "tax_rate": tax_rate, "roic": None if roic_nm else roic, "roic_nm": bool(roic_nm),
        })
    return rows, used, facts


DERIVED = {"fcf": ("cfo", "capex"), "net_margin": ("net_income", "revenue"),
           "operating_margin": ("operating_income", "revenue"), "fcf_margin": ("cfo", "capex", "revenue"),
           "fcf_per_share": ("cfo", "capex", "diluted_shares"), "tax_rate": ("tax_provision", "pretax_income"),
           "roic": ("operating_income", "tax_provision", "pretax_income", "equity", "lt_debt", "lt_debt_current", "cash")}


def record_evidence(log, symbol: str, url: str, rows: List[dict], facts: dict) -> Dict[Tuple[str, int], str]:
    ids: Dict[Tuple[str, int], str] = {}
    years = {r["year"] for r in rows}
    for (name, y), (tag, it, v) in sorted(facts.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        if y not in years:
            continue
        key = {"tag": tag, "start": it.get("start"), "end": it["end"], "accn": it.get("accn"), "filed": it.get("filed")}
        note = None if v == float(it["val"]) else f"as filed {it['val']}; split-adjusted to today's share units"
        ids[(name, y)] = log.add("sec.xbrl", symbol, name, v, key=key, request={"url": it.get("url", url)}, note=note)
    for r in rows:
        for name, deps in DERIVED.items():
            if r.get(name) is None:
                continue
            inputs = [ids[(d, r["year"])] for d in deps if (d, r["year"]) in ids]
            ids[(name, r["year"])] = log.add("longview", symbol, name, r[name], key={"fiscal_year": r["year"]},
                                             inputs=inputs)
    return ids


def _fmt(v: Optional[float], kind: str) -> str:
    if v is None:
        return "—"
    if kind == "b":
        return f"{v / 1e9:,.2f}"
    if kind == "pct":
        return f"{v * 100:,.1f}%"
    if kind == "sh":
        return f"{v / 1e6:,.0f}"
    return f"{v:,.2f}"


def render(symbol: str, name: str, cik: str, rows: List[dict], used: Dict[str, str],
           split_note: Optional[str], eps_note: Optional[str] = None) -> str:
    out = [f"{name} ({symbol}, CIK {cik}) — SEC EDGAR XBRL companyfacts, annual (10-K), latest-filed value per year",
           f"fiscal years {rows[0]['year']}–{rows[-1]['year']} · $B unless noted · XBRL history starts ~2009, "
           "so earlier years are not available", ""]
    cols = [("year", "FY", None), ("revenue", "Rev", "b"), ("operating_income", "OpInc", "b"),
            ("net_income", "NI", "b"), ("diluted_eps", "dEPS", "eps"), ("diluted_shares", "Shrs(M)", "sh"),
            ("cfo", "CFO", "b"), ("capex", "Capex", "b"), ("fcf", "FCF", "b"), ("fcf_margin", "FCF%", "pct"),
            ("net_margin", "NI%", "pct"), ("roic", "ROIC", "pct")]
    out.append(" ".join(f"{h:>9}" for _, h, _ in cols))
    for r in rows:
        cells = []
        for key, _, kind in cols:
            if key == "year":
                cells.append(str(r["year"]))
            elif key == "roic" and r["roic_nm"]:
                cells.append("n/m")
            else:
                cells.append(_fmt(r[key], kind or ""))
        out.append(" ".join(f"{c:>9}" for c in cells))
    out.append("")
    out.append("tags used: " + ", ".join(f"{k}={v}" for k, v in used.items() if v))
    out.append("FCF = CFO − capex (owner-earnings proxy). ROIC = NOPAT ÷ (equity + LT debt − cash), "
               "NOPAT = OpInc × (1 − effective tax); 'n/m' when book equity makes it meaningless "
               "(buybacks, goodwill) or it cannot be derived ('—').")
    if eps_note:
        out.append(eps_note)
    if split_note:
        out.append(split_note)
    return "\n".join(out) + "\n"
