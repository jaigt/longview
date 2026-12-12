"""Per-share-class EPS, read from the XBRL instance filed with each 10-K/10-Q.

A filer with several share classes (Visa, Berkshire Hathaway) reports EPS and weighted share counts
once per class, on us-gaap:StatementClassOfStockAxis. EDGAR's companyfacts and companyconcept APIs
drop every dimensioned fact, so such a filer has no EPS there at all. The instance has them, and
its cover page ties each ticker to a class member (dei:TradingSymbol), which is how the class for a
symbol is chosen. Only inline-XBRL filings are read (2019 on): earlier instances have no tagged
cover page and no predictable file name.

Rows come back in the companyconcept shape, under a tag named `Tag[member]`, plus the instance URL.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from .edgar import DOMESTIC_PERIODIC, EdgarClient, EdgarError, doc_url

AXIS = "us-gaap:StatementClassOfStockAxis"
INLINE_SINCE = "2019-06-15"   # first inline-XBRL filings (large accelerated filers)
# (EPS tag, matching weighted share count). Basic comes last: Berkshire, with no dilutive securities,
# reports nothing else.
EPS_TAGS = [("EarningsPerShareDiluted", "WeightedAverageNumberOfDilutedSharesOutstanding"),
            ("EarningsPerShareBasicAndDiluted", "WeightedAverageNumberOfDilutedSharesOutstanding"),
            ("EarningsPerShareBasic", "WeightedAverageNumberOfSharesOutstandingBasic")]
NI_TAGS = ["NetIncomeLossAvailableToCommonStockholdersDiluted", "NetIncomeLoss"]
WANTED = {t for pair in EPS_TAGS for t in pair} | set(NI_TAGS)
XBRLI = "{http://www.xbrl.org/2003/instance}"
XBRLDI = "{http://xbrl.org/2006/xbrldi}"
MAX_MISSES = 3


def extract(body: bytes) -> dict:
    """{"symbols": {class member: ticker}, "facts": [[tag, class member, start, end, value]]} for the
    duration facts in WANTED that carry the class axis and nothing else."""
    if b"<!DOCTYPE" in body[:4096]:   # an instance has none; without one there are no entities to expand
        raise EdgarError("XBRL instance with a DOCTYPE: not parsed")
    root = ET.fromstring(body)
    ctx: Dict[str, Tuple[str, str, str]] = {}
    for c in root.iter(XBRLI + "context"):
        members = list(c.iter(XBRLDI + "explicitMember"))
        start, end = c.findtext(f"{XBRLI}period/{XBRLI}startDate"), c.findtext(f"{XBRLI}period/{XBRLI}endDate")
        if (len(members) == 1 and members[0].get("dimension") == AXIS and start and end
                and c.find(f".//{XBRLDI}typedMember") is None):
            ctx[c.get("id")] = ((members[0].text or "").strip(), start.strip(), end.strip())
    symbols: Dict[str, str] = {}
    facts: List[list] = []
    for el in root:
        name = el.tag.rsplit("}", 1)[-1]
        hit = ctx.get(el.get("contextRef") or "")
        text = (el.text or "").strip()
        if not hit or not text:
            continue
        if name == "TradingSymbol":
            symbols[hit[0]] = text
        elif name in WANTED:
            try:
                facts.append([name, hit[0], hit[1], hit[2], float(text)])
            except ValueError:
                pass
    return {"symbols": symbols, "facts": facts}


def _norm(ticker: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", ticker.upper())


def choose(inst: dict, symbol: str) -> Optional[Tuple[str, str, str]]:
    """(EPS tag, class member, share-count tag) for `symbol`, or None. The member is the one the cover
    page gives the ticker; failing that, the only EPS member naming the same class letter, since
    Berkshire lists BRK.B under us-gaap:CommonClassBMember but reports its EPS per
    brka:EquivalentClassBMember."""
    cover = next((m for m, t in inst["symbols"].items() if _norm(t) == _norm(symbol)), None)
    if not cover:
        return None
    letter = re.search(r"Class[A-Z0-9]+Member$", cover)
    for tag, sh_tag in EPS_TAGS:
        members = {f[1] for f in inst["facts"] if f[0] == tag}
        if cover in members:
            return tag, cover, sh_tag
        alike = [m for m in members if letter and m.endswith(letter.group())]
        if len(alike) == 1:
            return tag, alike[0], sh_tag
    return None


@dataclass
class ClassFacts:
    member: str
    eps_tag: str
    shares_tag: str
    rows: Dict[str, List[dict]]    # `Tag[member]` -> companyconcept-shaped rows
    since: str                     # filing date of the oldest instance read

    def name(self, tag: str) -> str:
        return f"{tag}[{self.member}]"

    @property
    def eps(self) -> List[dict]:
        return self.rows.get(self.name(self.eps_tag), [])

    @property
    def shares(self) -> List[dict]:
        return self.rows.get(self.name(self.shares_tag), [])

    @property
    def basic(self) -> bool:
        return self.eps_tag == "EarningsPerShareBasic"


def load(client: EdgarClient, cik: str, symbol: str, filings: List[dict],
         forms: Iterable[str] = DOMESTIC_PERIODIC) -> Optional[ClassFacts]:
    """The class facts for `symbol` from every inline-XBRL filing of `forms` (filings newest first).
    None when the newest instance does not tie the ticker to a class that has EPS."""
    out: Optional[ClassFacts] = None
    misses = 0
    for f in filings:
        if f["form"] not in forms or f["filed"] < INLINE_SINCE:
            continue
        inst = client.instance(cik, f, extract)
        if out is None:
            if inst is None:
                misses += 1
                if misses == MAX_MISSES:
                    return None
                continue
            pick = choose(inst, symbol)
            if not pick:
                return None
            out = ClassFacts(pick[1], pick[0], pick[2], {}, f["filed"])
        if inst is None:
            continue
        url = doc_url(cik, f["accession"], f["primary_doc"][:-4] + "_htm.xml")
        for tag, member, start, end, val in inst["facts"]:
            if member == out.member and tag in (out.eps_tag, out.shares_tag, *NI_TAGS):
                out.rows.setdefault(out.name(tag), []).append(
                    {"start": start, "end": end, "val": val, "accn": f["accession"], "form": f["form"],
                     "filed": f["filed"], "url": url})
                out.since = f["filed"]
    return out


def reproduces(eps: List[dict], shares: List[dict], ni: List[dict]) -> bool:
    """Whether `ni` ÷ `shares` gives the reported EPS for every period one filing reports all three
    for. Net income may only be divided by a class's share count when that count covers the whole
    company in the class's units (Visa's as-converted class A, Berkshire's class B equivalent)."""
    def by_key(rows):
        return {(r["start"], r["end"], r["accn"]): r["val"] for r in rows}
    e, s, n = by_key(eps), by_key(shares), by_key(ni)
    keys = [k for k in e if s.get(k) and k in n]
    return bool(keys) and all(abs(n[k] / s[k] - e[k]) <= max(0.02 * abs(e[k]), 0.011) for k in keys)
