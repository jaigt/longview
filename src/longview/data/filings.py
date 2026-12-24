"""`edgar filings`: recent material SEC filings for the workspace's names (or the symbols given).

Exit code: 1 if anything material was filed in the window, 0 if nothing was (a verified negative),
3 if nothing was found but at least one symbol could not be checked (so it is not a verified negative).

424B2 is excluded from the default set on purpose: a large bank files structured-note pricing
supplements by the hundred, and they bury the filings that matter. Form 4 and 144 (routine insider
filings) are excluded for the same reason. `--forms` or `--all-forms` overrides the set.
"""
from __future__ import annotations

import datetime as dt
from typing import Dict, List, Optional

import yaml

from ..config import Config
from ..holdings import resolve_role
from .edgar import NOT_MAPPED_MSG, EdgarClient, EdgarError, doc_url

MATERIAL = {"8-K", "8-K/A", "10-Q", "10-Q/A", "10-K", "10-K/A", "DEF 14A", "S-1",
            "SC 13D", "SC 13D/A", "SC 13G/A", "SCHEDULE 13D", "SCHEDULE 13D/A", "SCHEDULE 13G/A",
            "20-F", "20-F/A", "40-F", "6-K"}


def workspace_symbols(cfg: Config, levels: dict) -> List[str]:
    """Active names in the levels file, then holdings symbols that are neither cash equivalents nor core.

    Core funds file nothing this check looks for, so they are not looked up or listed as unchecked."""
    syms = [s for s, n in levels["names"].items() if n.get("status", "active") == "active"]
    core = set()
    if cfg.holdings_path and cfg.holdings_path.exists():
        data = yaml.safe_load(cfg.holdings_path.read_text()) or {}
        for key, entries in (data.get("sleeves") or {}).items():
            sl = cfg.sleeves.get(key)
            for e in entries or []:
                s = str(e["symbol"]).upper().replace("/", ".")
                if sl is not None and s in sl.cash_equivalents:
                    continue
                if resolve_role(cfg, s, e.get("role"), e.get("asset_type")) == "core":
                    core.add(s)
                elif s not in syms:
                    syms.append(s)
    return [s for s in syms if s not in core]


def recent_filings(client: EdgarClient, symbols: List[str], days: int, forms: Optional[set],
                   end: dt.date, log) -> dict:
    since = end - dt.timedelta(days=days)
    found: List[dict] = []
    failures: Dict[str, str] = {}
    unmapped: List[str] = []
    for sym in symbols:
        try:
            cik = client.cik(sym)
            if not cik:
                unmapped.append(sym)
                continue
            meta, filings = client.submissions(cik, since=since)
        except EdgarError as e:
            failures[sym] = str(e)
            continue
        n = 0
        for f in filings:
            fd = dt.date.fromisoformat(f["filed"])
            if not since <= fd <= end:
                continue
            if forms is not None and f["form"] not in forms:
                continue
            n += 1
            rec = {"symbol": sym.upper(), "form": f["form"], "filed": f["filed"], "accession": f["accession"],
                   "items": f["items"], "desc": f["desc"],
                   "url": doc_url(cik, f["accession"], f["primary_doc"]) if f["primary_doc"] else None}
            rec["evidence"] = log.add("sec.submissions", sym.upper(), "filing", f["accession"],
                                      key={"form": f["form"], "filed": f["filed"], "items": f["items"]},
                                      request={"url": meta["url"]})
            found.append(rec)
        log.add("sec.submissions", sym.upper(), "filings_in_window", n,
                key={"from": since.isoformat(), "to": end.isoformat(),
                     "forms": sorted(forms) if forms is not None else "all"},
                request={"url": meta["url"]})
    found.sort(key=lambda r: (r["filed"], r["symbol"]), reverse=True)
    return {"from": since.isoformat(), "to": end.isoformat(), "symbols": [s.upper() for s in symbols],
            "filings": found, "failures": failures, "not_in_sec_map": unmapped}


def exit_code(res: dict) -> int:
    if res["filings"]:
        return 1
    return 3 if res["failures"] else 0


def render(res: dict, days: int) -> str:
    out = [f"SEC filings — last {days} day{'s' if days != 1 else ''} ({res['from']} → {res['to']}) — "
           f"{len(res['symbols'])} symbol(s) [source: data.sec.gov submissions, primary]", ""]
    if not res["filings"]:
        if res["failures"]:
            out.append("  Nothing found, but NOT a verified negative: some symbols could not be checked.")
        else:
            out.append("  Nothing filed in the window. (Verified negative, not a timeout.)")
    else:
        out.append(f"  {'symbol':<7} {'form':<12} {'filed':<11} items / description")
        out.append("  " + "-" * 76)
        for f in res["filings"]:
            note = (f["items"] or f["desc"] or "")[:44]
            out.append(f"  {f['symbol']:<7} {f['form']:<12} {f['filed']:<11} {note}")
            if f["url"]:
                out.append(f"  {'':<7} {'':<12} {'':<11} {f['url']}")
    for sym in res["not_in_sec_map"]:
        out.append("  note: " + NOT_MAPPED_MSG.format(sym=sym) + " — not checked")
    for sym, why in sorted(res["failures"].items()):
        out.append(f"  FAILED {sym}: {why}")
    return "\n".join(out) + "\n"
