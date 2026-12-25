"""Price provider interface and the yfinance implementation.

Callers use `get_provider(name)` and the `PriceProvider` methods only, so another source (for
example Tiingo with a user key) is one more class in `PROVIDERS`. Closes are regular-session daily
closes, adjusted for splits but not for dividends. yfinance is imported only when a provider method
runs, so the tracker and the EDGAR commands work without it installed.
"""
from __future__ import annotations

import datetime as dt
import logging
import math
import re
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from ..config import ConfigError


class ProviderError(Exception):
    """A symbol could not be fetched."""


class ProviderUnavailable(ConfigError):
    """The provider cannot run at all (missing package, missing key)."""


@dataclass(frozen=True)
class Bar:
    date: dt.date
    close: float        # regular-session close; split-adjusted, not dividend-adjusted
    complete: bool      # False while that day's session is still open (the close is not final)


@dataclass(frozen=True)
class Split:
    date: dt.date       # first day the shares trade split-adjusted
    ratio: float        # new shares per old share: 4.0 for a 4-for-1, 0.1 for a 1-for-10 reverse split


class PriceProvider:
    name = "base"

    def daily_bars(self, symbol: str, start: dt.date, end: dt.date) -> List[Bar]:
        """Daily bars with start <= date <= end, oldest first. Raises ProviderError."""
        raise NotImplementedError

    def splits(self, symbol: str) -> List[Split]:
        raise NotImplementedError

    def fx_symbol(self, pair: str) -> str:
        """Provider symbol for a pair like USDCAD (quote currency per one base unit)."""
        raise NotImplementedError

    def request(self, symbol: str, start: Optional[dt.date] = None, end: Optional[dt.date] = None) -> dict:
        """Request parameters recorded with each evidence entry."""
        return {"provider": self.name, "symbol": symbol, "start": str(start) if start else None,
                "end": str(end) if end else None}


class YFinanceProvider(PriceProvider):
    """Yahoo Finance daily bars via yfinance.

    `Close` with auto_adjust=False is split-adjusted and not dividend-adjusted (`Adj Close` is the
    dividend-adjusted one and is never used). prepost=False keeps extended-hours prints out of the
    bars. A bar for a session that has not finished, plus a 20-minute settling buffer after the
    regular close, is marked incomplete so a live price is never mistaken for a close."""

    name = "yfinance"
    SETTLE = dt.timedelta(minutes=20)

    # Brokers write share classes as BRK.B; Yahoo wants BRK-B. A dot is also how Yahoo spells
    # foreign listings (CSU.TO, RR.L), so the hyphen form is only a fallback after "no data".
    _SHARE_CLASS = re.compile(r"^([A-Z]{1,5})\.([A-Z])$")

    def __init__(self, now: Optional[Callable[[], dt.datetime]] = None):
        self._now = now or (lambda: dt.datetime.now(dt.timezone.utc))
        self._resolved: Dict[str, str] = {}

    @staticmethod
    def _yf():
        try:
            import yfinance  # noqa: WPS433 (lazy on purpose)
        except ImportError as e:
            raise ProviderUnavailable("the yfinance price provider needs the yfinance package: "
                                      "reinstall with the extra, e.g. uv tool install --force "
                                      "\"longview[yfinance] @ git+https://github.com/jaigt/longview\" "
                                      "(in a clone: uv sync --extra yfinance)") from e
        # yfinance logs "possibly delisted" for the dotted form of a share class before we retry the
        # hyphenated one; failures that remain are reported by the provider itself.
        logging.getLogger("yfinance").setLevel(logging.CRITICAL)
        return yfinance

    def request(self, symbol, start=None, end=None):
        r = super().request(symbol, start, end)
        r.update({"interval": "1d", "auto_adjust": False, "prepost": False, "field": "Close"})
        if self._resolved.get(symbol, symbol) != symbol:
            r["requested_symbol"] = self._resolved[symbol]
        return r

    def _session_end(self, meta: dict) -> Optional[dt.datetime]:
        try:
            end = meta["currentTradingPeriod"]["regular"]["end"]
        except (KeyError, TypeError):
            return None
        if isinstance(end, (int, float)):
            return dt.datetime.fromtimestamp(end, dt.timezone.utc)
        return end.to_pydatetime() if hasattr(end, "to_pydatetime") else end

    @staticmethod
    def _regular_price(meta: dict, tz) -> Optional[Tuple[dt.date, float]]:
        """The last regular-session price and its exchange date, or None."""
        price, at = meta.get("regularMarketPrice"), meta.get("regularMarketTime")
        if isinstance(at, (int, float)):
            at = dt.datetime.fromtimestamp(at, dt.timezone.utc)
        if not isinstance(price, (int, float)) or math.isnan(price) or not hasattr(at, "astimezone") or tz is None:
            return None
        return at.astimezone(tz).date(), float(price)

    def daily_bars(self, symbol, start, end):
        try:
            return self._bars(symbol, symbol, start, end)
        except ProviderError as first:
            m = self._SHARE_CLASS.match(symbol)
            if not m:
                raise
            alt = f"{m.group(1)}-{m.group(2)}"
            try:
                bars = self._bars(symbol, alt, start, end)
            except ProviderError:
                raise first from None
            self._resolved[symbol] = alt
            return bars

    def _bars(self, symbol, ask, start, end):
        yf = self._yf()
        try:
            t = yf.Ticker(ask)
            h = t.history(start=start.isoformat(), end=(end + dt.timedelta(days=1)).isoformat(),
                          interval="1d", auto_adjust=False, actions=False, prepost=False)
            meta = getattr(t, "history_metadata", None) or {}
        except Exception as e:  # yfinance raises many types; all mean "no data for this symbol"
            raise ProviderError(f"{symbol}: yfinance error: {e}") from e
        if h is None or len(h.index) == 0:
            raise ProviderError(f"{symbol}: yfinance returned no daily bars for {start}..{end}")
        now = self._now()
        sess_end = self._session_end(meta)
        regular = self._regular_price(meta, h.index[-1].tzinfo)
        bars: List[Bar] = []
        for ts, close in zip(h.index, h["Close"]):
            d = ts.date()
            if close is None or math.isnan(close):
                # Yahoo blanks the newest row for hours after some closes; the same response still
                # carries that session's price, dated.
                if regular is None or regular[0] != d:
                    continue
                close = regular[1]
            if sess_end is not None:
                complete = not (d >= sess_end.date() and now < sess_end + self.SETTLE)
            else:  # no session info: treat a bar dated today (exchange time) as unfinished until 16:20
                local_now = now.astimezone(ts.tzinfo) if ts.tzinfo else now
                complete = d < local_now.date() or local_now.time() >= dt.time(16, 20)
            bars.append(Bar(d, round(float(close), 4), complete))
        return [b for b in bars if start <= b.date <= end]

    def splits(self, symbol):
        yf = self._yf()
        if symbol not in self._resolved and self._SHARE_CLASS.match(symbol):
            # Yahoo answers an unknown symbol with an empty split list, not an error, so the spelling
            # has to be settled by a price request first.
            today = self._now().date()
            try:
                self.daily_bars(symbol, today - dt.timedelta(days=10), today)
            except ProviderError:
                pass
        try:
            s = yf.Ticker(self._resolved.get(symbol, symbol)).splits
        except Exception as e:
            raise ProviderError(f"{symbol}: yfinance split history error: {e}") from e
        out = []
        for ts, r in (s.items() if s is not None else []):
            r = float(r)
            if r and r != 1.0:
                out.append(Split(ts.date(), r))
        return sorted(out, key=lambda x: x.date)

    def fx_symbol(self, pair):
        return f"{pair.upper()}=X"


PROVIDERS: Dict[str, Callable[[], PriceProvider]] = {"yfinance": YFinanceProvider}


def get_provider(name: str) -> PriceProvider:
    try:
        return PROVIDERS[name]()
    except KeyError:
        raise ConfigError(f"unknown price provider '{name}' (available: {', '.join(PROVIDERS)})") from None


def split_factor(splits: List[Split], after: dt.date) -> float:
    """Product of the ratios of splits dated after `after`: divide a per-share value filed on
    `after` by this (multiply a share count by it) to put it in today's share units."""
    f = 1.0
    for s in splits:
        if s.date > after:
            f *= s.ratio
    return f
