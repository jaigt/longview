"""SEC EDGAR client (standard library only): ticker map, submissions, companyfacts, companyconcept.

SEC's fair-access policy requires a User-Agent naming the requester. It comes from
LONGVIEW_SEC_CONTACT, else `data.sec_contact` in longview.yaml; EDGAR commands stop with a clear
error when neither is set. Requests are spaced to stay under SEC's 10-per-second limit, and JSON
responses are cached under <state_dir>/cache/edgar (404s too, so a missing concept is asked once).

The companyfacts and companyconcept APIs carry only facts reported without a dimension. What a filer
reports per share class is read from the filing's own XBRL instance (`EdgarClient.instance`).
"""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..config import Config, ConfigError

CONTACT_ENV = "LONGVIEW_SEC_CONTACT"
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
SUBMISSIONS_FILE_URL = "https://data.sec.gov/submissions/{name}"
COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
CONCEPT_URL = "https://data.sec.gov/api/xbrl/companyconcept/CIK{cik}/us-gaap/{tag}.json"
DOC_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{doc}"

DAY = 86400
TTL_TICKERS = 7 * DAY
TTL_FACTS = DAY
TTL_SUBMISSIONS = 15 * 60
TTL_FILING = 365 * DAY   # a filed document never changes
MIN_INTERVAL = 0.12   # seconds between requests: SEC allows 10 per second

FOREIGN_FORMS = {"20-F", "20-F/A", "40-F", "40-F/A", "6-K"}
DOMESTIC_PERIODIC = {"10-K", "10-Q", "10-K/A", "10-Q/A", "10-KT", "10-QT"}
SUCCESSOR_FORMS = {"8-K12B", "8-K12G3"}


class EdgarError(Exception):
    pass


class NotFound(EdgarError):
    pass


def require_contact(cfg: Optional[Config]) -> str:
    c = (os.environ.get(CONTACT_ENV) or (cfg.sec_contact if cfg else None) or "").strip()
    if not c:
        raise ConfigError("SEC EDGAR needs a contact for its User-Agent (SEC fair-access policy): set "
                          f"`data: {{sec_contact: \"Your Name you@example.com\"}}` in longview.yaml or the "
                          f"{CONTACT_ENV} environment variable")
    return c


def http_get(url: str, headers: Dict[str, str], timeout: float = 60) -> bytes:
    """The only function that touches the network. Tests replace it and http_get_json."""
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
            enc = (r.headers.get("Content-Encoding") or "").lower()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise NotFound(url) from e
        raise EdgarError(f"HTTP {e.code} from {urllib.parse.urlparse(url).netloc} for {url}") from e
    except urllib.error.URLError as e:
        raise EdgarError(f"network error for {url}: {e.reason}") from e
    if enc == "gzip":
        body = gzip.decompress(body)
    elif enc == "deflate":
        body = zlib.decompress(body)
    return body


def http_get_json(url: str, headers: Dict[str, str], timeout: float = 30) -> Any:
    return json.loads(http_get(url, headers, timeout))


def _ts(s: str) -> Optional[dt.datetime]:
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


class EdgarClient:
    def __init__(self, contact: str, cache_dir: Optional[Path] = None, refresh: bool = False,
                 min_interval: Optional[float] = None, fetch: Optional[Callable[..., Any]] = None,
                 predecessors: Optional[Dict[str, str]] = None):
        self.headers = {"User-Agent": contact, "Accept-Encoding": "gzip, deflate"}
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.refresh = refresh
        self.min_interval = MIN_INTERVAL if min_interval is None else min_interval
        self._fetch = fetch
        self._last = 0.0
        self._tickers: Optional[Dict[str, Tuple[str, str]]] = None
        self.predecessors = predecessors or {}

    @classmethod
    def from_config(cls, cfg: Config, refresh: bool = False) -> "EdgarClient":
        cache = (cfg.state_dir / "cache" / "edgar") if cfg.state_dir else None
        return cls(require_contact(cfg), cache, refresh=refresh, predecessors=cfg.predecessor_cik)

    # ------------------------------------------------------------------ transport + cache
    def get(self, url: str, ttl: int, fetch: Optional[Callable[..., Any]] = None) -> Any:
        path = None
        if self.cache_dir is not None:
            path = self.cache_dir / (hashlib.sha1(url.encode()).hexdigest() + ".json")
            if not self.refresh and path.exists() and time.time() - path.stat().st_mtime < ttl:
                cached = json.loads(path.read_text())
                if cached.get("not_found"):
                    raise NotFound(url)
                return cached["data"]
        wait = self.min_interval - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()
        fetch = fetch or self._fetch or http_get_json
        try:
            data = fetch(url, self.headers)
        except NotFound:
            if path is not None:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"url": url, "not_found": True}))
            raise
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"url": url, "data": data}))
            os.replace(tmp, path)
        return data

    # ------------------------------------------------------------------ lookups
    def tickers(self) -> Dict[str, Tuple[str, str]]:
        if self._tickers is None:
            data = self.get(TICKERS_URL, TTL_TICKERS)
            self._tickers = {str(v["ticker"]).upper(): (str(v["cik_str"]).zfill(10), v.get("title", ""))
                             for v in data.values() if isinstance(v, dict) and "ticker" in v}
        return self._tickers

    def cik(self, symbol: str) -> Optional[str]:
        t = self.tickers()
        s = symbol.upper()
        hit = t.get(s.replace(".", "-")) or t.get(s) or t.get(s.replace("-", "."))
        return hit[0] if hit else None

    def submissions(self, cik: str, since: Optional[dt.date] = None) -> Tuple[dict, List[dict]]:
        """(company meta, filings newest first). With `since`, older submission files are read only
        if the recent block does not reach back that far; with since=None, all of them are read."""
        url = SUBMISSIONS_URL.format(cik=cik)
        data = self.get(url, TTL_SUBMISSIONS)
        blocks = [data.get("filings", {}).get("recent", {})]
        recent_dates = blocks[0].get("filingDate") or []
        oldest = min(recent_dates) if recent_dates else None
        need_older = since is None or oldest is None or oldest > since.isoformat()
        for f in data.get("filings", {}).get("files", []) if need_older else []:
            if since is not None and f.get("filingTo", "9999") < since.isoformat():
                continue
            blocks.append(self.get(SUBMISSIONS_FILE_URL.format(name=f["name"]), TTL_FACTS))
        filings = []
        for b in blocks:
            n = len(b.get("form", []))
            for i in range(n):
                def g(k, default=""):
                    v = b.get(k)
                    return v[i] if v and i < len(v) else default
                filings.append({"form": g("form"), "filed": g("filingDate"), "accession": g("accessionNumber"),
                                "items": g("items"), "report_date": g("reportDate"),
                                "accepted": _ts(g("acceptanceDateTime")), "primary_doc": g("primaryDocument"),
                                "desc": g("primaryDocDescription")})
        filings.sort(key=lambda f: (f["filed"], f["accession"]), reverse=True)
        meta = {k: v for k, v in data.items() if k != "filings"}
        meta["url"] = url
        return meta, filings

    def companyfacts(self, cik: str) -> dict:
        return self.get(COMPANYFACTS_URL.format(cik=cik), TTL_FACTS)

    def concept(self, cik: str, tag: str) -> Optional[dict]:
        try:
            return self.get(CONCEPT_URL.format(cik=cik, tag=tag), TTL_FACTS)
        except NotFound:
            return None

    def predecessor(self, symbol: str) -> Optional[str]:
        """The CIK configured as holding `symbol`'s history from before a successor registrant took over."""
        return self.predecessors.get(symbol.upper())

    def instance(self, cik: str, filing: dict, extract: Callable[[bytes], Any]) -> Any:
        """What `extract` returns for a filing's XBRL instance, or None when the filing has none under
        the inline-XBRL name (filings before 2019–2021, depending on filer size, and most amendments)."""
        doc = filing.get("primary_doc") or ""
        if not doc.endswith(".htm"):
            return None
        url = doc_url(cik, filing["accession"], doc[:-4] + "_htm.xml")
        try:
            return self.get(url, TTL_FILING, fetch=lambda u, h: extract(http_get(u, h)))
        except NotFound:
            return None


def is_foreign_filer(filings: List[dict]) -> bool:
    forms = {f["form"] for f in filings}
    return bool(forms & FOREIGN_FORMS) and not (forms & DOMESTIC_PERIODIC)


def successor_filing(filings: List[dict]) -> Optional[dict]:
    """The 8-K12B/8-K12G3 with which this registrant took over a predecessor's registration (a holding-
    company reorganization, say), if it filed no periodic report of its own before it. EDGAR gives such
    a registrant a new CIK and leaves the earlier filings under the old one, with no link between them."""
    first = min((f["filed"] for f in filings if f["form"] in DOMESTIC_PERIODIC), default="9999")
    return next((f for f in reversed(filings) if f["form"] in SUCCESSOR_FORMS and f["filed"] <= first), None)


def doc_url(cik: str, accession: str, doc: str) -> str:
    return DOC_URL.format(cik=int(cik), acc=accession.replace("-", ""), doc=doc)


FOREIGN_MSG = ("{sym} files with the SEC as a foreign private issuer (20-F/40-F/6-K): foreign filers are "
               "unsupported, since their reports carry no quarterly us-gaap facts in EDGAR's XBRL API.")
PREDECESSOR_NOTE = "filings from before the successor registrant are read from predecessor CIK {pred} (data.predecessor_cik)"
SUCCESSOR_MSG = ("SEC's ticker map points to {name} (CIK {cik}), a successor registrant since {date} "
                 "(Form {form}). Its earlier history is filed under the predecessor's CIK, which SEC's data does "
                 "not link to. Look the predecessor up in EDGAR's company search and add "
                 "`predecessor_cik: {{{sym}: <its CIK, no leading zeros>}}` under `data:` in longview.yaml; both are "
                 "then read together.")
NOT_MAPPED_MSG = "{sym} is not in SEC's ticker map (foreign and OTC listings often are not)"
