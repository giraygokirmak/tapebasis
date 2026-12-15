"""Legacy tool names after TradingView access was disabled by policy.

No function in this module contacts TradingView. Scanner, futures, EGX and
TradingView-derived technical-analysis tools keep their callable names but
return local disabled status with ``errors=[]`` and no upstream request.
Independent Yahoo history, Finviz
and Yahoo prices, direct Marketaux news and CoinGecko market context retain
their own provider identities. The module name is retained for compatibility;
it does not claim that its remaining capabilities are TradingView data.
"""
from __future__ import annotations

import asyncio
from typing import Any

from . import (
    blocking_pool,
    fv_access,
    marketaux_service,
    news as symbol_news,
    sentiment,
    yh_access,
)
from .health import DISABLED_PROVIDERS, FINVIZ, MONITOR, TRADINGVIEW, YAHOO
from .services import bitcoin_market_service
from .providers_state import (
    COINGECKO,
    MARKETAUX,
    DataProvider,
    NotApplicable,
    ProviderError,
    envelope,
    error_code,
)
from .reconcile import ask, compare_values, field_source, finalize, single
from .symbols import strip_exchange, to_finviz

_OFFLOAD = blocking_pool.run


async def _run(fn, /, *args, **kwargs):
    """Run a blocking independent-provider function in the bounded pool."""
    return await _OFFLOAD(fn, *args, **kwargs)


async def _yahoo_resolution(symbol: str):
    """Return Yahoo's resolution for *symbol*, without TradingView lookup."""
    from .symbols import resolve

    return await resolve(symbol, YAHOO)


def _single_response(
    data: Any,
    *,
    source: str,
    provider: str,
    warnings: list[str] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Label every top-level field with its direct, independent provider."""
    if provider == DataProvider.NONE.value:
        fields = (
            {key: field_source(provider, (), None) for key in data}
            if isinstance(data, dict) else None
        )
        return envelope(
            data,
            provider=DataProvider.NONE,
            warnings=warnings or [],
            extra={"fields": fields, **(extra or {})},
        )
    MONITOR.ensure_started()
    pair = single(provider, data)
    fields = None
    if isinstance(data, dict):
        fields = {key: field_source(provider, [provider], None) for key in data}
    return finalize(
        pair,
        sources={provider: source},
        warnings=warnings or [],
        data=data,
        provider=DataProvider(provider),
        answered=[provider] if data is not None else [],
        fields=fields,
        health_warn=MONITOR.warnings_for((provider,)),
        degraded=any(issue["provider"] == provider for issue in MONITOR.issues()),
        extra=extra,
    )


def _failed(
    exc: BaseException, *, provider: str | None = None, **extra: Any
) -> dict[str, Any]:
    """Return a failure attributed to its actual independent provider."""
    message = getattr(exc, "message", None) or f"{type(exc).__name__}: {exc}"
    provider = getattr(exc, "provider", None) or provider or "TAPEBASIS"
    return envelope(
        None,
        provider=DataProvider.NONE,
        errors=[{"provider": provider, "code": error_code(exc), "message": message}],
        warnings=[f"The requested independent provider could not answer: {message}"],
        providers_answered=[],
        extra={
            **extra,
            "provider_calls": {
                "asked": [provider],
                "answered": [],
                "did_not_answer": [provider],
                "coverage": DataProvider.NONE.value,
            },
        },
    )


def _tradingview_unsupported(capability: str, **arguments: Any) -> dict[str, Any]:
    """Return the stable disabled capability response, without any network I/O."""
    message = DISABLED_PROVIDERS[TRADINGVIEW]
    response = envelope(
        None,
        provider=DataProvider.NONE,
        errors=[{
            "provider": TRADINGVIEW,
            "code": "NOT_ATTEMPTED",
            "message": message,
            "detail": {"capability": capability},
        }],
        warnings=[message],
        extra={
            "capability": capability,
            "availability": "DISABLED",
            "arguments": arguments,
            "tradingview": {
                "status": "DISABLED",
                "provider": TRADINGVIEW,
                "attempted": False,
                "code": "NOT_ATTEMPTED",
                "reason": message,
            },
        },
    )
    response["provider_calls"] = {
        "asked": [],
        "answered": [],
        "did_not_answer": [],
        "not_attempted": [TRADINGVIEW],
        "coverage": DataProvider.NONE.value,
    }
    # This local status is auditable without becoming an upstream failure.
    response["errors"] = []
    return response


async def _sentiment_payload(ticker: str, *, limit: int = 20) -> dict[str, Any]:
    """Score direct Marketaux or Finviz headlines, with an explicit empty state."""
    licensed = await _run(marketaux_service.analyze_sentiment, ticker, limit=limit)
    if (
        isinstance(licensed, dict)
        and not licensed.get("error")
        and licensed.get("sentiment_score") is not None
    ):
        return licensed

    try:
        records = await fv_access.news(to_finviz(ticker), limit=limit, include_reactions=False)
    except Exception as exc:  # noqa: BLE001 - preserve the reason for no score
        reason = getattr(exc, "message", None) or f"{type(exc).__name__}: {exc}"
        upstream = (licensed or {}).get("error")
        return {
            "symbol": ticker.upper(),
            "sentiment_score": None,
            "sentiment_label": "Unavailable",
            "posts_analyzed": 0,
            "bullish_count": 0,
            "bearish_count": 0,
            "neutral_count": 0,
            "top_posts": [],
            "sources": [],
            "provider": "unavailable",
            "note": (
                "No sentiment could be computed. Marketaux: "
                f"{upstream or 'not configured'}; Finviz headlines: {reason}."
            ),
        }

    scored = sentiment.score_headlines(
        (records or {}).get("news") or [],
        symbol=ticker,
        source_label=f"Finviz headlines (local scoring): {records.get('source') or 'finviz.com'}",
        limit=limit,
    )
    scored["as_of"] = (records or {}).get("as_of")
    upstream_note = (licensed or {}).get("error")
    if upstream_note:
        scored["licensed_path_unavailable"] = upstream_note
    return scored


# ── Disabled TradingView-only capabilities ───────────────────────────────────


async def crypto_top_movers(
    movement: str = "gainers", exchange: str = "KUCOIN", timeframe: str = "15m", limit: int = 25
) -> dict[str, Any]:
    """Return a disabled response; never execute a crypto scanner request."""
    return _tradingview_unsupported(
        "crypto_top_movers", movement=movement, exchange=exchange,
        timeframe=timeframe, limit=limit,
    )


async def crypto_bollinger_scan(
    exchange: str = "KUCOIN", timeframe: str = "4h", bbw_threshold: float = 0.04, limit: int = 50
) -> dict[str, Any]:
    """Return a disabled response; never execute a Bollinger scanner request."""
    return _tradingview_unsupported(
        "crypto_bollinger_scan", exchange=exchange, timeframe=timeframe,
        bbw_threshold=bbw_threshold, limit=limit,
    )


async def crypto_volume_breakout(
    exchange: str = "KUCOIN", timeframe: str = "15m",
    volume_multiplier: float = 2.0, price_change_min: float = 3.0, limit: int = 25
) -> dict[str, Any]:
    """Return a disabled response; never execute a volume-breakout request."""
    return _tradingview_unsupported(
        "crypto_volume_breakout", exchange=exchange, timeframe=timeframe,
        volume_multiplier=volume_multiplier, price_change_min=price_change_min,
        limit=limit,
    )


async def crypto_multi_timeframe(symbol: str, exchange: str = "KUCOIN") -> dict[str, Any]:
    """Return a disabled response for TradingView multi-timeframe analysis."""
    return _tradingview_unsupported(
        "crypto_multi_timeframe", symbol=symbol, exchange=exchange,
    )


async def crypto_multi_agent(
    symbol: str, exchange: str = "KUCOIN", timeframe: str = "15m"
) -> dict[str, Any]:
    """Return a disabled response; never generate a purported market debate."""
    return _tradingview_unsupported(
        "crypto_multi_agent", symbol=symbol, exchange=exchange, timeframe=timeframe,
    )


async def futures_market_overview(
    category: str = "all", exchanges: str = "us", limit: int = 30
) -> dict[str, Any]:
    """Return a disabled response; never request a futures scanner overview."""
    return _tradingview_unsupported(
        "futures_market_overview", category=category, exchanges=exchanges, limit=limit,
    )


async def futures_top_movers(
    movement: str = "gainers", exchanges: str = "us", limit: int = 20
) -> dict[str, Any]:
    """Return a disabled response; never request futures scanner movers."""
    return _tradingview_unsupported(
        "futures_top_movers", movement=movement, exchanges=exchanges, limit=limit,
    )


async def futures_watchlist() -> dict[str, Any]:
    """Return a disabled response; never request a futures scanner watchlist."""
    return _tradingview_unsupported("futures_watchlist")


async def egx_market_overview(timeframe: str = "1D", limit: int = 10) -> dict[str, Any]:
    """Return a disabled response; never request an EGX scanner overview."""
    return _tradingview_unsupported(
        "egx_market_overview", timeframe=timeframe, limit=limit,
    )


# ── Independent Yahoo backtests ──────────────────────────────────────────────


async def stock_backtest(
    symbol: str,
    strategy: str,
    period: str = "1y",
    initial_capital: float = 10000.0,
    interval: str = "1d",
    include_trade_log: bool = False,
    include_equity_curve: bool = False,
) -> dict[str, Any]:
    """Run one strategy on Yahoo OHLCV, explicitly single-source.

    TradingView is not requested and its former metric comparison is not replaced
    with another provider. Yahoo bars and the local strategy engine supply every
    returned metric.
    """
    from .services import backtest_service

    try:
        period = yh_access.history_period(period)
        resolution = await _yahoo_resolution(symbol)
        resolution.require()
        payload = await yh_access.history_candles(
            resolution.symbol, period=period, interval=interval,
        )
    except Exception as exc:  # noqa: BLE001
        return _failed(exc, provider=YAHOO, symbol=symbol)
    data = await _OFFLOAD(
        backtest_service.run_backtest,
        strip_exchange(symbol).upper(), strategy, period=period,
        initial_capital=initial_capital, interval=interval,
        include_trade_log=include_trade_log, include_equity_curve=include_equity_curve,
        candles=payload["candles"], data_source="Yahoo Finance",
    )
    if data.get("error"):
        return _failed(
            ProviderError(YAHOO, str(data["error"])), provider=YAHOO, symbol=symbol
        )
    data["providers_answered"] = [YAHOO]
    return _single_response(
        data,
        source="query1.finance.yahoo.com/v8/finance/chart OHLCV",
        provider=YAHOO,
        extra={"backtest": data, "metric_comparison": [], "chosen_backtest": YAHOO},
    )


async def stock_backtest_compare(
    symbol: str, period: str = "1y", initial_capital: float = 10000.0
) -> dict[str, Any]:
    """Compare local strategies using Yahoo bars only, labelled ``YAHOO``."""
    from .services import backtest_service

    try:
        period = yh_access.history_period(period)
        resolution = await _yahoo_resolution(symbol)
        resolution.require()
        payload = await yh_access.history_candles(resolution.symbol, period=period)
    except Exception as exc:  # noqa: BLE001
        return _failed(exc, provider=YAHOO, symbol=symbol)
    data = await _OFFLOAD(
        backtest_service.compare_strategies,
        strip_exchange(symbol).upper(), period=period,
        initial_capital=initial_capital, candles=payload["candles"],
        data_source="Yahoo Finance",
    )
    if data.get("error"):
        return _failed(
            ProviderError(YAHOO, str(data["error"])), provider=YAHOO, symbol=symbol
        )
    data["yahoo"] = dict(data)
    data["winner_comparison"] = {"tradingview": None, "yahoo": data.get("winner"), "agree": None}
    return _single_response(
        data,
        source="query1.finance.yahoo.com/v8/finance/chart OHLCV",
        provider=YAHOO,
        extra={"backtest_compare": data},
    )


# ── Independent market and news capabilities ─────────────────────────────────


async def market_snapshot() -> dict[str, Any]:
    """Return the Yahoo global snapshot, explicitly labelled single-source."""
    try:
        groups = await yh_access.market_snapshot()
    except Exception as exc:  # noqa: BLE001
        return _failed(exc, provider=YAHOO)
    data = {"groups": {}, "all_groups_agree": None}
    for group in ("indices", "crypto", "fx", "etfs"):
        data["groups"][group] = [{
            **row,
            "data_provider": YAHOO,
            "yahoo_price": row.get("price"),
            "agree": None,
        } for row in groups.get(group) or []]
    pair = await ask(None, None, lambda: _snapshot_yahoo(groups))
    return finalize(
        pair,
        specs=(),
        sources={YAHOO: "query1.finance.yahoo.com/v8/finance/chart"},
        extra={"snapshot": data},
        data=data,
        warnings=["The former TradingView comparison is disabled; Yahoo was the only provider asked."],
        health_warn=MONITOR.warnings_for(pair.asked),
        degraded=any(issue["provider"] in pair.asked for issue in MONITOR.issues()),
    )


async def _snapshot_yahoo(groups: dict[str, Any]) -> dict[str, Any]:
    """Shape already fetched Yahoo groups without a second upstream request."""
    return {"groups": groups}


async def bitcoin_market_pulse() -> dict[str, Any]:
    """Return direct CoinGecko market context, labelled ``COINGECKO``."""
    try:
        data = await _run(bitcoin_market_service.get_bitcoin_market_pulse)
    except Exception as exc:  # noqa: BLE001
        return _failed(exc, provider=COINGECKO)
    if data.get("error"):
        return _failed(ProviderError(COINGECKO, str(data["error"])), provider=COINGECKO)
    return _single_response(data, source="api.coingecko.com/api/v3", provider=COINGECKO)


async def market_sentiment(
    symbol: str, category: str = "all", limit: int = 20
) -> dict[str, Any]:
    """Return direct Marketaux or local Finviz sentiment and independent news."""
    ticker = strip_exchange(symbol).upper()
    try:
        data, news = await asyncio.gather(
            _sentiment_payload(ticker, limit=limit),
            symbol_news.fetch_news(ticker),
        )
    except Exception as exc:  # noqa: BLE001
        return _failed(exc)
    if data.get("sentiment_score") is None:
        response = _single_response(
            data, source="No sentiment backend available", provider="NONE",
            warnings=[data.get("note", "Sentiment unavailable.")],
        )
        response["notice"] = "No sentiment score was available; no neutral score was fabricated."
        symbol_news.attach_news(response, news)
        return response
    if data.get("provider") == "marketaux":
        response = _single_response(
            data, source="Marketaux entity sentiment, direct API", provider=MARKETAUX,
        )
        symbol_news.attach_news(response, news, provider=MARKETAUX)
        return response
    response = _single_response(
        data, source="Finviz headlines scored locally (VADER)", provider=FINVIZ,
    )
    symbol_news.attach_news(response, news, provider=FINVIZ)
    return response


async def combined_analysis(
    symbol: str, exchange: str = "NASDAQ", timeframe: str = "1D"
) -> dict[str, Any]:
    """Combine independent prices, news and sentiment without TradingView TA.

    ``exchange`` and ``timeframe`` are retained for schema compatibility. They
    no longer trigger a TradingView request. ``data.analysis`` is null and the
    envelope states that the former TradingView-derived technical read is absent.
    """
    ticker = strip_exchange(symbol).upper()
    yh_res = await _yahoo_resolution(symbol)

    async def fv_call() -> dict[str, Any]:
        """Fetch Finviz's independent snapshot for price comparison."""
        return await fv_access.snapshot(to_finviz(ticker))

    async def yh_call() -> dict[str, Any]:
        """Fetch Yahoo's independent quote for price comparison."""
        if not yh_res.found:
            raise NotApplicable(YAHOO, yh_res.note or f"no Yahoo symbol for {symbol}")
        return await yh_access.quote(yh_res.symbol)

    pair, news, sentiment_data = await asyncio.gather(
        ask(None, fv_call, yh_call),
        symbol_news.fetch_news(ticker),
        _sentiment_payload(ticker, limit=20),
    )
    fv_payload = pair.fv.payload or {}
    yh_payload = pair.yh.payload or {}
    fv_price = (fv_payload.get("numeric") or {}).get("Price")
    yh_price = yh_payload.get("price")
    sentiment_source = (
        "Marketaux entity sentiment, direct API"
        if sentiment_data.get("provider") == "marketaux"
        else "Finviz headlines scored locally (VADER)"
    )
    data = {
        "symbol": ticker,
        "analysis": None,
        "sentiment": sentiment_data,
        "news": news["block"],
        "price_cross_check": compare_values({FINVIZ: fv_price, YAHOO: yh_price}, tolerance_pct=0.5),
    }
    response = finalize(
        pair,
        sources={
            FINVIZ: f"https://finviz.com/stock?t={to_finviz(ticker)}",
            YAHOO: f"https://query1.finance.yahoo.com/v8/finance/chart/{yh_res.symbol}",
        },
        extra={
            "sentiment_source": sentiment_source,
            "analyst_targets": {},
            "unavailable_features": {
                "tradingview_technical_analysis": DISABLED_PROVIDERS[TRADINGVIEW],
                "tradingview_analyst_targets": DISABLED_PROVIDERS[TRADINGVIEW],
            },
        },
        data=data,
        warnings=["TradingView technical analysis and analyst targets are disabled and were not requested."],
        health_warn=MONITOR.warnings_for(pair.asked),
        degraded=any(issue["provider"] in pair.asked for issue in MONITOR.issues()),
    )
    symbol_news.attach_news(response, news)
    return response


_TOOLS = (
    (crypto_top_movers, "Disabled: former TradingView crypto scanner"),
    (crypto_bollinger_scan, "Disabled: former TradingView Bollinger scanner"),
    (crypto_volume_breakout, "Disabled: former TradingView volume scanner"),
    (crypto_multi_timeframe, "Disabled: former TradingView crypto analysis"),
    (crypto_multi_agent, "Disabled: former TradingView crypto debate"),
    (futures_market_overview, "Disabled: former TradingView futures overview"),
    (futures_top_movers, "Disabled: former TradingView futures movers"),
    (futures_watchlist, "Disabled: former TradingView futures watchlist"),
    (stock_backtest, "Yahoo-only: strategy backtest"),
    (stock_backtest_compare, "Yahoo-only: strategy comparison"),
    (market_snapshot, "Yahoo-only: global market snapshot"),
    (bitcoin_market_pulse, "CoinGecko-only: bitcoin market pulse"),
    (market_sentiment, "Marketaux or Finviz: news sentiment"),
    (egx_market_overview, "Disabled: former TradingView EGX overview"),
    (combined_analysis, "Finviz/Yahoo prices plus independent sentiment"),
)


def register(mcp) -> int:
    """Register every compatibility tool and return the number registered."""
    for fn, title in _TOOLS:
        mcp.add_tool(fn, name=fn.__name__, title=title, description=fn.__doc__)
    return len(_TOOLS)
