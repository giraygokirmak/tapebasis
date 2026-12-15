"""TradingView access policy.

TradingView scanner, symbol-search, page and data-feed access is disabled.
This compatibility module imports no TradingView implementation and performs no
network I/O. It converts legacy internal addresses into a typed, unrequested
provider state; callers with an alternate provider must not use those addresses.
"""
from __future__ import annotations

from typing import Any

from .health import DISABLED_PROVIDERS
from .providers_state import NoDataError, NotApplicable, ProviderError

PROVIDER = "TRADINGVIEW"
_QUOTE_COLUMNS: tuple[str, ...] = ()
_PRICE_COLUMNS: tuple[str, ...] = ()


def _disabled(context: str) -> NotApplicable:
    """Return the stable, unasked TradingView state for *context*."""
    return NotApplicable(PROVIDER, f"{DISABLED_PROVIDERS[PROVIDER]} ({context})")


def _raise_provider_error(exc: BaseException, context: str) -> None:
    """Raise the disabled state instead of an upstream transport error."""
    if isinstance(exc, (ProviderError, NoDataError, NotApplicable)):
        raise exc
    raise _disabled(context) from exc


async def quote(ticker: str) -> dict[str, Any]:
    """Never request a scanner quote; raise ``NotApplicable`` for *ticker*."""
    raise _disabled(f"quote requested for {ticker}")


async def analyst_forecasts(ticker: str) -> dict[str, Any]:
    """Never request forecast-page data; raise ``NotApplicable``."""
    raise _disabled(f"analyst forecasts requested for {ticker}")


async def quotes(tickers: list[str]) -> dict[str, dict[str, Any]]:
    """Never request scanner rows for *tickers*; raise ``NotApplicable``."""
    raise _disabled(f"bulk quotes requested for {tickers}")


async def history(
    ticker: str, *, period: str = "1y", interval: str = "1d"
) -> dict[str, Any]:
    """Never open the chart feed; raise ``NotApplicable`` for the request."""
    raise _disabled(f"history requested for {ticker}, {period}, {interval}")


async def history_candles(
    ticker: str, *, period: str = "1y", interval: str = "1d"
) -> dict[str, Any]:
    """Never synthesize candles from a disabled TradingView feed."""
    raise _disabled(f"candles requested for {ticker}, {period}, {interval}")


async def stock_screen(**kwargs: Any) -> dict[str, Any]:
    """Never execute a scanner screen; report its arguments as unsupported."""
    raise _disabled(f"stock screen requested with {kwargs}")


async def technical_analysis(
    symbol: str, exchange: str = "NASDAQ", timeframe: str = "1D"
) -> dict[str, Any]:
    """Never request TradingView-derived technical indicators."""
    raise _disabled(f"technical analysis requested for {exchange}:{symbol}, {timeframe}")


async def news(symbol: str | None = None, *, limit: int = 20) -> dict[str, Any]:
    """Reject the retired TradingView-labelled news path without network I/O.

    Call :mod:`tapebasis.marketaux_service` for direct Marketaux coverage.
    """
    raise _disabled(f"legacy news path requested for {symbol}, limit {limit}")


async def index_snapshot() -> dict[str, Any]:
    """Never request TradingView index data; raise ``NotApplicable``."""
    raise _disabled("index snapshot requested")


async def market_snapshot() -> dict[str, Any]:
    """Never request TradingView market groups; raise ``NotApplicable``."""
    raise _disabled("market snapshot requested")


async def earnings(symbol: str) -> dict[str, Any]:
    """Never request TradingView earnings fields; raise ``NotApplicable``."""
    raise _disabled(f"earnings requested for {symbol}")


def limiter_state() -> dict[str, Any]:
    """Describe the retired limiter without creating or waking one."""
    return {
        "enabled": False,
        "cooling_down_s": 0,
        "block_streak": 0,
        "reason": DISABLED_PROVIDERS[PROVIDER],
    }


async def live_session_quotes(tickers: list[str], *, timeout: float = 20.0) -> dict[str, dict[str, Any]]:
    """Never open a quote socket for *tickers*; ignore the legacy timeout."""
    raise _disabled(f"live session quotes requested for {tickers}, timeout {timeout}")
