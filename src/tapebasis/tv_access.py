"""Thin, typed access to TradingView's own data.

Market data calls go to TradingView. Nothing in this module delegates market
data to Yahoo Finance or Finviz: the point of a separate provider is that each
leg is genuinely independent, and a leg that quietly proxies another one is
worth nothing as a cross-check. The ``news`` compatibility entry point delegates
only to direct Marketaux and preserves its exact provider identity.

Three native TradingView surfaces are used:

* ``scanner.tradingview.com`` for spot quotes, fundamentals and whole-market
  screens (any asset class, one POST).
* ``www.tradingview.com`` for the auxiliary equity analyst forecast page, whose
  target-estimate and rating analyst populations have different definitions.
  This auxiliary page cannot change the scanner's primary quote coverage.
* ``data.tradingview.com`` (chart websocket) for OHLCV history, which the
  scanner does not expose.
"""
from __future__ import annotations

from typing import Any

from . import blocking_pool
from .providers.tradingview import native
from .providers.tradingview.core.services import screener_service, stock_screener_service
from .providers_state import NoDataError, ProviderError
from .ratelimit import RateLimited, RateLimitError

PROVIDER = "TRADINGVIEW"

#: Scanner columns the quote compares on.
_QUOTE_COLUMNS = native.QUOTE_COLUMNS

#: Narrower column set for bulk price lookups.
_PRICE_COLUMNS = (
    "name",
    "description",
    "close",
    "change",
    "volume",
    "currency",
    "update_time",
    "market_cap_basic",
    # The session the row is in, and that session's own print. Without these a
    # bulk lookup served ``close``, which stops moving the moment the regular
    # feed's last trade is behind the market, and called it the price.
    "current_session",
    "premarket_close",
    "premarket_change",
    "postmarket_close",
    "postmarket_change",
)


def _raise_provider_error(exc: BaseException, context: str) -> None:
    """Raise a typed TradingView failure without changing an existing provider error."""
    if isinstance(exc, (ProviderError, NoDataError)):
        raise exc
    if isinstance(exc, native.SymbolNotFound):
        refusal = str(exc).lower()
        if "invalid symbol" in refusal or "resolve error" in refusal:
            raise ProviderError(
                PROVIDER,
                f"{context}: TradingView refused the chart symbol; this response is "
                "ambiguous between an unknown instrument and IP-scoped throttling",
                code="UPSTREAM_RATE_LIMIT",
            ) from exc
        raise NoDataError(PROVIDER, str(exc)) from exc
    if isinstance(exc, (RateLimited, RateLimitError)):
        raise ProviderError(
            PROVIDER,
            f"{context}: TradingView is rate limiting this server; retry later",
            code="UPSTREAM_RATE_LIMIT",
        ) from exc
    raise ProviderError(
        PROVIDER,
        f"{context}: {type(exc).__name__}: {exc}",
        code="PROVIDER_ERROR",
    ) from exc


async def quote(ticker: str) -> dict[str, Any]:
    """Scanner quote for one ``EXCHANGE:SYMBOL`` ticker.

    ``ticker`` must already be a TradingView pair, use
    :func:`tapebasis.symbols.resolve_tradingview` to get one.
    """
    try:
        return await native.quote(ticker)
    except (native.SymbolNotFound, NoDataError):
        raise
    except Exception as exc:  # noqa: BLE001
        _raise_provider_error(exc, "scanner quote")


async def analyst_forecasts(ticker: str) -> dict[str, Any]:
    """Return forecast counts or raise ``NoDataError`` for unavailable coverage."""
    try:
        return await native.analyst_forecasts(ticker)
    except native.SymbolNotFound as exc:
        # A resolved symbol can legitimately have no forecast coverage. It is
        # not the scanner's unknown-symbol error and not an invented zero count.
        raise NoDataError(PROVIDER, str(exc)) from exc
    except NoDataError:
        raise
    except Exception as exc:  # noqa: BLE001
        _raise_provider_error(exc, "analyst forecasts")


async def quotes(tickers: list[str]) -> dict[str, dict[str, Any]]:
    """Return native scanner rows keyed by their normalized qualified identities."""
    try:
        rows = await native.scan(tickers, columns=_PRICE_COLUMNS)
    except Exception as exc:  # noqa: BLE001
        _raise_provider_error(exc, "scanner bulk quote")
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        identity = str(row.get("ticker") or "").strip().upper()
        if identity:
            out[identity] = row
    return out


async def history(
    ticker: str,
    *,
    period: str = "1y",
    interval: str = "1d",
) -> dict[str, Any]:
    """OHLCV history straight from TradingView's chart feed."""
    try:
        return await native.history(ticker, period=period, interval=interval)
    except (native.SymbolNotFound, NoDataError):
        raise
    except Exception as exc:  # noqa: BLE001
        _raise_provider_error(exc, "chart history")


async def history_candles(
    ticker: str,
    *,
    period: str = "1y",
    interval: str = "1d",
) -> dict[str, Any]:
    """TradingView history shaped as the backtest engine's candle list.

    The engine compares strings for trade dates and expects ascending bars, so
    the epoch timestamps are rendered in the same format the engine's own
    fallback uses (``%Y-%m-%d`` daily, ``%Y-%m-%d %H:%M`` intraday).
    """
    from datetime import datetime, timezone

    payload = await history(ticker, period=period, interval=interval)
    date_format = "%Y-%m-%d %H:%M" if interval.endswith("h") or interval.endswith("m") else "%Y-%m-%d"
    candles = [
        {
            "date": datetime.fromtimestamp(bar["timestamp"], tz=timezone.utc).strftime(date_format),
            "open": bar.get("open"),
            "high": bar.get("high"),
            "low": bar.get("low"),
            "close": bar.get("close"),
            "volume": bar.get("volume") or 0,
        }
        for bar in payload.get("bars") or []
        if bar.get("close") is not None
    ]
    if not candles:
        raise NoDataError(PROVIDER, f"TradingView returned no usable bars for {ticker}")
    return {"candles": candles, "symbol": payload.get("symbol"), "source": "tradingview"}


async def stock_screen(
    *,
    country: str = "america",
    stock_type: str = "common",
    limit: int = 50,
    exclude_otc: bool = True,
    sort_by: str = "market_cap",
) -> dict[str, Any]:
    """Whole-market stock screen (TradingView scanner).

    ``screen_stocks`` performs native blocking HTTP requests and returns ordinary
    dictionaries, so it runs in a worker thread. Awaiting it directly fails with
    ``object dict can't be used
    in 'await' expression`` and silently demotes the whole screener to
    Finviz-only, which is exactly what it did before this was fixed.
    """
    try:
        return await blocking_pool.run(
            stock_screener_service.screen_stocks,
            country=country,
            stock_type=stock_type,
            limit=limit,
            exclude_otc=exclude_otc,
            sort_by=sort_by,
        )
    except Exception as exc:  # noqa: BLE001
        _raise_provider_error(exc, "stock screen")


async def technical_analysis(
    symbol: str, exchange: str = "NASDAQ", timeframe: str = "1D"
) -> dict[str, Any]:
    """TradingView's technical-analysis engine for one symbol."""
    try:
        result = await blocking_pool.run(
            screener_service.analyze_coin, symbol, exchange=exchange, timeframe=timeframe
        )
        if not isinstance(result, dict):
            raise ProviderError(
                PROVIDER, "technical analysis returned a non-object payload",
                code="SCHEMA_DRIFT",
            )
        if result.get("error"):
            error = result["error"]
            if isinstance(error, dict):
                details = {
                    key: value for key, value in error.items()
                    if key not in {"code", "message"}
                }
                raise ProviderError(
                    PROVIDER,
                    str(error.get("message") or "TradingView technical analysis failed"),
                    code=str(error.get("code") or "UPSTREAM_ERROR"),
                    **details,
                )
            text = str(error)
            if "no data" in text.lower() or "no indicator" in text.lower():
                raise NoDataError(PROVIDER, text)
            raise ProviderError(
                PROVIDER, f"technical analysis failed: {text}", code="UPSTREAM_ERROR"
            )
        if not result or not (result.get("price_data") or result.get("indicators")):
            raise NoDataError(
                PROVIDER, f"technical analysis returned no indicators for {symbol}"
            )
        return result
    except Exception as exc:  # noqa: BLE001
        _raise_provider_error(exc, "technical analysis")


async def news(symbol: str | None = None, *, limit: int = 20) -> dict[str, Any]:
    """Access direct Marketaux headlines under their own provider label.

    Returns ``{"items": [...], "symbol": ...}``. Without
    ``MARKETAUX_API_TOKEN`` the feed reports ``NOT_CONFIGURED`` under MARKETAUX
    rather than presenting an empty successful feed.
    """
    from .marketaux_service import fetch_news_summary
    from .providers_state import MARKETAUX, NoDataError

    data = await blocking_pool.run(fetch_news_summary, symbol, limit=limit)
    if not isinstance(data, dict):
        raise ProviderError(MARKETAUX, "news feed returned a non-dict payload")
    if data.get("error"):
        code = (
            "NOT_CONFIGURED"
            if "not configured" in str(data["error"]).lower()
            else "UPSTREAM_ERROR"
        )
        raise ProviderError(MARKETAUX, str(data["error"]), code=code)
    if not data.get("items"):
        raise NoDataError(MARKETAUX, f"news feed has no headlines for {symbol}")
    return data


async def index_snapshot() -> dict[str, Any]:
    """Level and day change for the major US indices, from the scanner."""
    try:
        return await native.index_snapshot()
    except (native.SymbolNotFound, NoDataError):
        raise
    except Exception as exc:  # noqa: BLE001
        _raise_provider_error(exc, "index snapshot")


async def market_snapshot() -> dict[str, Any]:
    """Broad snapshot (indices, crypto, FX, ETFs) from TradingView's scanner.

    Exposed as its own access function because the composite tool calls it by
    name: the missing wrapper used to surface as an ``AttributeError`` swallowed
    by the reconciler, so ``market_snapshot`` reported Yahoo-only coverage with
    TradingView silently absent.
    """
    try:
        return await native.market_snapshot()
    except (native.SymbolNotFound, NoDataError):
        raise
    except Exception as exc:  # noqa: BLE001
        _raise_provider_error(exc, "market snapshot")


async def earnings(symbol: str) -> dict[str, Any]:
    """Return scanner earnings timestamps and provider-labelled rating observations.

    A rating-bearing row remains a successful answer without earnings dates.
    ``symbol`` may be a bare ticker or an ``EXCHANGE:SYMBOL`` pair; a bare
    ticker is resolved through TradingView's own symbol search first so a
    non-US listing is not silently looked for on NASDAQ.
    """
    from .symbols import resolve_tradingview

    resolution = await resolve_tradingview(symbol, asset_class="stock")
    # A declared provider boundary stays NOT_ATTEMPTED, while a timed-out or
    # refused search remains its original provider error, not scanner NO_DATA.
    if resolution.error:
        resolution.require()
    if not resolution.found:
        raise NoDataError(PROVIDER, resolution.note or f"no TradingView symbol for {symbol}")
    try:
        row = await native.quote(resolution.symbol)
    except (native.SymbolNotFound, NoDataError):
        raise
    except Exception as exc:  # noqa: BLE001
        _raise_provider_error(exc, "earnings calendar")
    if all(row.get(key) is None for key in (
        "earnings_release_next_date",
        "earnings_release_date",
        "recommendation_total",
    )):
        raise NoDataError(
            PROVIDER,
            f"scanner has no earnings dates or rating observations for {resolution.symbol}",
        )
    return row


def limiter_state() -> dict[str, Any]:
    """Return native scanner and chart limiter diagnostics for health reporting."""
    return native.limiter_state()


async def live_session_quotes(
    tickers: list[str], *, timeout: float = 20.0
) -> dict[str, dict[str, Any]]:
    """Live prints from TradingView's quote socket, by symbol.

    This is the feed the public web chart streams from. Unlike the scanner it
    resolves the overnight venues (``BOATS:AAPL`` and peers), and it states the
    session each print belongs to, which the scanner only does per row and only
    for the session it happens to be in.

    Args:
        tickers: TradingView symbols. The scanner's spelling and the overnight
            venue's both resolve here.
        timeout: Overall socket timeout in seconds.

    Returns:
        Each resolved ticker mapped to its value dict. Symbols the upstream
        refused are absent rather than fabricated.

    Raises:
        NoDataError: When the socket resolved none of the tickers.
        ProviderError: On a transport failure or an IP-scoped throttle.
    """
    from .providers.tradingview import quote_socket

    try:
        rows = await quote_socket.quotes(tickers, timeout=timeout)
    except (RateLimited, RateLimitError) as exc:
        raise ProviderError(
            PROVIDER,
            "TradingView is rate limiting the quote socket; retry later",
            code="UPSTREAM_RATE_LIMIT",
        ) from exc
    except quote_socket.QuoteSocketError as exc:
        raise ProviderError(
            PROVIDER, f"quote socket: {exc}", code="PROVIDER_ERROR"
        ) from exc
    if not rows:
        raise NoDataError(PROVIDER, f"quote socket resolved none of {tickers}")
    return rows
