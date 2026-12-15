"""Regression coverage for provider identities, units and bounded payloads."""
from __future__ import annotations

import asyncio
import inspect
import time
from types import SimpleNamespace
import pytest
from jsonschema import Draft202012Validator

from tapebasis import (
    bb_access,
    blocking_pool,
    marketaux_service,
    news,
    server,
    tools_bloomberg,
    tools_equibles_families as families,
    tools_market,
    tools_tradingview,
    tv_access,
    yh_access,
)
from tapebasis.merge_helpers import fv_quote_fields
from tapebasis.providers_state import NoDataError, NotApplicable, ProviderError
from tapebasis.ratelimit import ProviderLimiter, RateLimitError
from tapebasis.symbols import Resolution


@pytest.mark.asyncio
async def test_bloomberg_board_deadline_and_expiring_circuit(monkeypatch):
    """Bound the direct board call and allow recovery after its cooldown."""
    async def stalled():
        await asyncio.sleep(60)

    monkeypatch.setattr(bb_access, "board", stalled)
    monkeypatch.setattr(tools_bloomberg, "_DEADLINE_SECONDS", 0.001)
    response = await asyncio.wait_for(tools_bloomberg.bloomberg_markets(), timeout=0.1)
    assert response["errors"][0]["code"] == "TIMEOUT"
    bb_access.note_success()
    bb_access.note_failure("UPSTREAM_BLOCKED")
    bb_access.note_failure("UPSTREAM_TIMEOUT")
    assert bb_access.breaker_state()["circuit"] == "open"
    with pytest.raises(ProviderError) as blocked:
        bb_access.ensure_available()
    assert blocked.value.code == "UPSTREAM_BLOCKED"
    monkeypatch.setattr(bb_access, "_COOLDOWN", 0.0)
    bb_access.ensure_available()
    bb_access.note_success()
    assert bb_access.breaker_state()["circuit"] == "closed"


@pytest.mark.asyncio
async def test_bloomberg_http_refusals_open_circuit_without_transport_wait(
    monkeypatch, _no_bloomberg_network
):
    """Count real HTTP failures outside the narrow transport exception block."""
    import time

    monkeypatch.setattr(bb_access, "_fetch_html", _no_bloomberg_network)

    class Session:
        async def get(self, _url):
            return type("Response", (), {"status_code": 403, "text": "blocked"})()

    paced = type("Paced", (), {
        "cache_get": lambda _self, _key, _ttl: None,
        "require_open": lambda _self: None,
        "note_rate_limited": lambda _self: None,
    })()
    monkeypatch.setattr(bb_access, "_FAILURE_THRESHOLD", 2)
    bb_access.note_success()
    monkeypatch.setattr(bb_access, "limiter", lambda _provider: paced)
    monkeypatch.setattr(bb_access, "_session", lambda: Session())
    monkeypatch.setattr(bb_access, "call", lambda _p, fn, **kwargs: fn())
    for _ in range(2):
        with pytest.raises(ProviderError, match="refused"):
            await bb_access._fetch_html("/quote/AAPL:US", "quote:AAPL:US")
    assert bb_access.breaker_state()["consecutive_failures"] == 2
    start = time.monotonic()
    with pytest.raises(ProviderError):
        bb_access.ensure_available()
    assert time.monotonic() - start < 0.01


@pytest.mark.asyncio
async def test_bloomberg_limited_queue_fails_fast_other_providers_wait():
    """Recheck a new block after pacing without disabling another provider's queue."""
    import time

    bloomberg = ProviderLimiter("BLOOMBERG", min_interval=0, max_inflight=1)
    bloomberg._last_call = time.monotonic() - 0.01
    bloomberg._cooldown_until = time.monotonic() + 0.02
    with pytest.raises(RateLimitError):
        await bloomberg.wait_turn()

    other = ProviderLimiter("YAHOO", min_interval=0.02, max_inflight=1)
    other._last_call = time.monotonic()
    other._cooldown_until = time.monotonic() + 0.015
    await asyncio.wait_for(other.wait_turn(), timeout=0.1)


@pytest.mark.asyncio
@pytest.mark.parametrize("capability", [
    tools_tradingview.crypto_top_movers,
    tools_tradingview.crypto_bollinger_scan,
    tools_tradingview.crypto_volume_breakout,
    tools_tradingview.crypto_multi_timeframe,
    tools_tradingview.crypto_multi_agent,
    tools_tradingview.futures_market_overview,
    tools_tradingview.futures_top_movers,
    tools_tradingview.futures_watchlist,
    tools_tradingview.egx_market_overview,
])
async def test_retired_scanner_handlers_are_disabled_without_network(monkeypatch, capability):
    """Retired scanner handlers return NOT_ATTEMPTED and never open a socket."""
    import socket

    def refuse_socket(*_args, **_kwargs):
        raise AssertionError("disabled TradingView handler attempted network I/O")

    monkeypatch.setattr(socket, "create_connection", refuse_socket)
    monkeypatch.setattr(socket.socket, "connect", refuse_socket)
    result = await capability("BTCUSD") if capability in {
        tools_tradingview.crypto_multi_timeframe,
        tools_tradingview.crypto_multi_agent,
    } else await capability()

    assert result["data"] is None
    assert result["data_provider"] == "NONE"
    assert result["providers_answered"] == []
    assert result["availability"] == "DISABLED"
    assert result["tradingview"] == {
        "status": "DISABLED",
        "provider": "TRADINGVIEW",
        "attempted": False,
        "code": "NOT_ATTEMPTED",
        "reason": tv_access.DISABLED_PROVIDERS["TRADINGVIEW"],
    }
    assert result["capability"] == capability.__name__
    # Disabled local status is not a provider failure or active call scope.
    assert result["errors"] == []
    assert result["provider_calls"] == {
        "asked": [],
        "answered": [],
        "did_not_answer": [],
        "not_attempted": ["TRADINGVIEW"],
        "coverage": "NONE",
    }
    assert "TRADINGVIEW" not in result["sources"]


@pytest.mark.asyncio
async def test_marketaux_has_direct_identity_and_legacy_news_is_not_attempted(monkeypatch):
    """Keep Marketaux direct while excluding the retired news compatibility path."""
    from tapebasis.reconcile import ask

    async def retired(*_args, **_kwargs):
        return {"items": []}

    monkeypatch.setattr(tv_access, "news", retired)
    pair = await ask(tv_access.news)
    assert pair.asked == []
    assert pair.answered == []
    assert pair.errors == []
    assert pair.tv.error["code"] == "NOT_ATTEMPTED"

    monkeypatch.delenv("MARKETAUX_API_TOKEN", raising=False)
    with pytest.raises(ProviderError) as missing:
        await blocking_pool.run(news._direct_marketaux_news, marketaux_service, "NVDA", 10)
    assert missing.value.to_dict() == {
        "provider": "MARKETAUX",
        "code": "NOT_CONFIGURED",
        "message": "MARKETAUX_API_TOKEN not configured",
    }


@pytest.mark.asyncio
async def test_unknown_news_symbol_is_not_silent_empty_success(monkeypatch):
    """Distinguish an unidentified instrument from an identified quiet news day."""
    async def unresolved(symbol, provider):
        return Resolution(query=symbol, provider=provider, method="search", note="none")

    monkeypatch.setattr(news.symbols, "resolve", unresolved)
    result = await news.fetch_news("ZZZZNOTATICKER")
    assert result["block"]["count"] == 0
    assert result["block"]["errors"][-1]["code"] == "INVALID_TICKER"
    transcript = await tools_market.stock_news("ZZZZNOTATICKER")
    assert transcript["data_provider"] == "NONE"
    assert transcript["news"]["count"] == 0
    invalid = next(
        error for error in transcript["errors"] if error["code"] == "INVALID_TICKER"
    )
    assert invalid["provider"] == "TAPEBASIS"
    assert transcript["news"]["providers_answered"] == []
    assert set(transcript["news"]["provider_calls"]) == {
        "asked", "answered", "did_not_answer", "coverage",
    }


@pytest.mark.asyncio
async def test_batch_search_failure_is_scoped_to_its_symbol(monkeypatch):
    """Keep another valid quote while a failed resolver becomes that row's error."""
    async def resolve(symbol, provider):
        resolution = Resolution(query=symbol, provider=provider, symbol=symbol)
        if symbol == "MSFT" or provider not in {"TRADINGVIEW", "FINVIZ", "YAHOO"}:
            resolution.symbol = None
        if symbol == "MSFT" and provider == "YAHOO":
            resolution.error = {
                "provider": "YAHOO", "message": "native search refused",
                "code": "UPSTREAM_RATE_LIMIT",
            }
        return resolution

    async def forbidden_quote(symbol):
        assert symbol == "AAPL"
        return {"price": 190.0, "change_pct": 1.0}

    async def no_finviz_rows(_tickers):
        return [{"ticker": "AAPL", "price": 190.0, "change": 1.0}]

    monkeypatch.setattr(tools_market, "resolve", resolve)
    monkeypatch.setattr(tools_market,"resolve_sa", lambda symbol: Resolution(symbol, "SA"))
    monkeypatch.setattr(tools_market, "_bloomberg_resolution", lambda symbol: Resolution(symbol, "BLOOMBERG"))
    from tapebasis import fv_access, tv_access, yh_access

    async def retired(_tickers):
        raise AssertionError("batch quotes must not request disabled TradingView rows")

    monkeypatch.setattr(tv_access, "quotes", retired)
    monkeypatch.setattr(yh_access, "quote", forbidden_quote)
    monkeypatch.setattr(fv_access, "screener_rows", no_finviz_rows)
    result = await tools_market.stock_prices("AAPL,MSFT")
    apple, microsoft = result["data"]
    assert apple["price"] == 190.0
    assert apple["data_provider"] == "ALL"
    assert microsoft["data_provider"] == "NONE"
    assert microsoft["asked"] == ["YAHOO"]
    assert microsoft["errors"][0]["code"] == "UPSTREAM_RATE_LIMIT"
    assert result["data_provider"] == "PARTIAL"
    assert result["errors"] == microsoft["errors"]


@pytest.mark.asyncio
async def test_stock_news_forwards_marketaux_error_to_envelope(monkeypatch):
    """Return partial headlines and a correctly attributed missing-feed error."""
    async def resolved(symbol, provider):
        return Resolution(query=symbol, provider=provider, symbol="AAPL", method="test")

    monkeypatch.setattr(news.symbols, "resolve", resolved)
    monkeypatch.delenv("MARKETAUX_API_TOKEN", raising=False)

    async def quiet(_symbol, **_kwargs):
        return {"items": [], "news": []}

    def unconfigured(_symbol, *, limit):
        assert limit == 10
        return {"error": "MARKETAUX_API_TOKEN not configured"}

    async def retired(*_args, **_kwargs):
        raise AssertionError("direct news must not call the retired TradingView wrapper")

    monkeypatch.setattr(news.fv_access, "news", quiet)
    monkeypatch.setattr(news.yh_access, "news", quiet)
    monkeypatch.setattr(marketaux_service, "fetch_news_summary", unconfigured)
    monkeypatch.setattr(tv_access, "news", retired)
    result = await tools_market.stock_news("AAPL")
    assert result["errors"] == [{
        "provider": "MARKETAUX", "code": "NOT_CONFIGURED",
        "message": "MARKETAUX_API_TOKEN not configured",
    }]
    assert result["news"]["endpoints"]["MARKETAUX"] == "api.marketaux.com/v1/news/all"
    assert "TRADINGVIEW" not in result["news"]["provider_calls"]["asked"]
    assert "TRADINGVIEW" not in result["sources"]


def test_finviz_distances_and_dividend_units_are_numeric():
    """Keep percentage distances separate from the cash dividend and SMA aliases."""
    values = fv_quote_fields({"snapshot_numeric": {
        "Dividend TTM": "0.76 (0.60%)", "SMA20": "-12.65%",
        "SMA50": "1.43 (2.30%)", "SMA200": "0%",
    }})
    assert values["dividend_ttm"] == pytest.approx(0.76)
    assert values["dividend_yield"] == pytest.approx(0.60)
    assert values["sma20_pct_from"] == pytest.approx(-12.65)
    assert values["sma50_pct_from"] == pytest.approx(2.30)
    assert values["sma200_pct_from"] == pytest.approx(0.0)


def test_paged_earnings_keeps_default_and_reaches_source_history():
    """Page full source tables without changing legacy default caps."""
    payload = {
        "quarterly": [{"date": number} for number in range(30)],
        "revisions": list(range(250)),
        "counts": {"quarterly": 30, "revisions": 250},
    }
    ordinary = tools_market._paged_earnings(payload, sections=None, page=1, page_size=50)
    assert ordinary["quarterly"] == [{"date": number} for number in range(18, 30)]
    assert ordinary["revisions"] == list(range(50, 250))
    assert ordinary["table_pages"]["quarterly"] == {
        "page": 1, "page_size": 12, "source_total": 12, "returned": 12,
        "has_more": False, "default_cap_applied": True, "upstream_full_count": 30,
    }
    assert ordinary["annual"] == ordinary["price_reactions"] == []
    assert "fundamental_series" not in ordinary
    assert ordinary["sections"] == [
        "quarterly", "annual", "revisions", "price_reactions",
    ]
    old = tools_market._paged_earnings(
        payload, sections="quarterly", page=1, page_size=10,
    )
    assert old["quarterly"] == [{"date": number} for number in range(10)]
    assert old["table_pages"]["quarterly"]["has_more"] is True
    assert old["sections"] == ["quarterly"]
    with pytest.raises(ProviderError) as rejected:
        tools_market._paged_earnings(
            payload, sections=["quarterly"], page=1, page_size=50,
        )
    assert rejected.value.code == "INVALID_ARGUMENT"
    with pytest.raises(ProviderError) as rejected:
        tools_market._paged_earnings(payload, sections="bogus", page=1, page_size=50)
    assert rejected.value.code == "INVALID_ARGUMENT"


@pytest.mark.asyncio
async def test_stock_earnings_public_defaults_and_explicit_source_pages(monkeypatch):
    """Preserve legacy defaults while paging full source tables through the tool."""
    from tapebasis import fv_access, tv_access

    source = {
        "quarterly": [{"date": number, "epsActual": number / 10} for number in range(30)],
        "annual": [{"year": 2000 + number} for number in range(6)],
        "revisions": [{"revision": number} for number in range(250)],
        "price_reactions": [{"session": number} for number in range(7)],
        "fundamental_series": {"quarters": [{"date": number} for number in range(30)]},
        "counts": {"quarterly": 30, "revisions": 250, "annual": 6, "price_reactions": 7},
    }

    async def resolved(query, provider):
        return Resolution(query=query, provider=provider, symbol="AAPL", method="test")

    async def finviz(_symbol):
        return {
            **source,
            "quarterly": [dict(row) for row in source["quarterly"]],
            "annual": [dict(row) for row in source["annual"]],
            "revisions": [dict(row) for row in source["revisions"]],
            "price_reactions": [dict(row) for row in source["price_reactions"]],
            "fundamental_series": dict(source["fundamental_series"]),
        }

    async def retired(_symbol):
        raise AssertionError("earnings must not request the retired scanner calendar")

    monkeypatch.setattr(tools_market, "resolve", resolved)
    monkeypatch.setattr(fv_access, "earnings", finviz)
    monkeypatch.setattr(tv_access, "earnings", retired)
    monkeypatch.setattr(yh_access, "quote", lambda _symbol: {})
    result = await tools_market.stock_earnings("AAPL")
    assert "TRADINGVIEW" not in result["providers_answered"]
    assert "TRADINGVIEW" not in result["sources"]
    assert all(error["provider"] != "TRADINGVIEW" for error in result["errors"])
    assert result["data"]["tradingview_last_earnings"] is None
    assert result["data"]["tradingview_next_earnings"] is None
    assert result["data"]["quarterly"] == source["quarterly"][-12:]
    assert result["data"]["revisions"] == source["revisions"][-200:]
    assert result["data"]["annual"] == source["annual"]
    assert result["data"]["price_reactions"] == source["price_reactions"]
    assert "fundamental_series" not in result["data"]
    assert result["data"]["table_pages"]["revisions"]["source_total"] == 200
    assert result["data"]["table_pages"]["revisions"]["upstream_full_count"] == 250

    result = await tools_market.stock_earnings(
        "AAPL", sections="quarterly,revisions,fundamental_series", page=2, page_size=10,
    )
    assert result["data"]["quarterly"] == source["quarterly"][10:20]
    assert result["data"]["revisions"] == source["revisions"][10:20]
    assert result["data"]["fundamental_series"] == source["fundamental_series"]
    assert "annual" not in result["data"]


@pytest.mark.asyncio
async def test_period_spellings_are_yahoo_only_and_never_open_a_feed(monkeypatch):
    """Normalize Yahoo month aliases without any retired chart-feed fallback."""
    import socket

    def refuse_socket(*_args, **_kwargs):
        raise AssertionError("local period validation attempted a provider connection")

    monkeypatch.setattr(socket, "create_connection", refuse_socket)
    monkeypatch.setattr(socket.socket, "connect", refuse_socket)
    assert yh_access.history_period("6m") == "6mo"
    assert yh_access.history_period("1mo") == "1mo"
    assert yh_access.history_period("1m") == "1mo"
    with pytest.raises(ValueError, match="Invalid period"):
        yh_access.history_period("5y")
    with pytest.raises(NotApplicable) as disabled:
        # The legacy one-month chart resolution is retired, not redirected.
        await tv_access.history("NASDAQ:NVDA", period="1mo", interval="1M")
    assert disabled.value.provider == "TRADINGVIEW"


def test_independent_ema9_calculation_requires_no_scanner(monkeypatch):
    """Calculate EMA9 locally from Yahoo-style closes, not a scanner indicator."""
    from tapebasis.services.indicators_calc import calc_ema

    async def forbidden(*_args, **_kwargs):
        raise AssertionError("local EMA9 calculation attempted provider access")

    monkeypatch.setattr(yh_access, "history_candles", forbidden)
    assert calc_ema([1.0] * 9 + [2.0], 9)[-1] == pytest.approx(1.2)
    assert calc_ema([1.0] * 9, 9) == [None] * 8 + [pytest.approx(1.0)]
    assert calc_ema([1.0] * 9 + [2.0], 9)[:-1] == [None] * 8 + [1.0]
    assert calc_ema([1.0] * 8, 9) == [None] * 8


@pytest.mark.asyncio
async def test_equibles_publication_schema_is_valid_and_runtime_precise():
    """Publish every catalogue filter and retain runtime validation authority."""
    from jsonschema import validate
    from tapebasis.eq_catalog import CATALOG

    tools = {tool.name: tool for tool in await server._list_tools()}
    for function, _title in families._TOOLS:
        family = function.__name__.removeprefix("equibles_")
        schema = tools[function.__name__].inputSchema
        assert len(schema["oneOf"]) == len(CATALOG[family])
        for branch in schema["oneOf"]:
            dataset = branch["properties"]["dataset"]["const"]
            entry = CATALOG[family][dataset]
            filters = branch["properties"]["filters"]
            assert set(filters["properties"]) == set(entry["parameters"])
            assert filters.get("required", []) == [
                key for key, value in entry["parameters"].items() if value["required"]
            ]
            Draft202012Validator.check_schema(branch)
    validate(
        {"dataset": "profile", "filters": {"ticker": "NVDA"}},
        tools["equibles_company"].inputSchema,
    )
    with pytest.raises(Exception):
        validate(
            {"dataset": "profile", "filters": {"symbol": "NVDA"}},
            tools["equibles_company"].inputSchema,
        )


@pytest.mark.asyncio
async def test_health_scope_includes_failed_attempts_only():
    """Keep health scope explicit and include attempted failures, not unasked legs."""
    from tapebasis.health import HealthMonitor, ProbeResult, STATUS_DRIFT
    from tapebasis.reconcile import ask

    monitor = HealthMonitor()
    monitor.results["sa.quote_api"] = ProbeResult(
        "sa.quote_api", "SA", "quote", "https://example.test",
        status=STATUS_DRIFT, message="fields",
    )
    assert monitor.warnings_for(()) == []
    assert monitor.warnings_for(("SA",))

    async def tv():
        raise ProviderError("TRADINGVIEW", "blocked", code="UPSTREAM_BLOCKED")

    async def fv():
        raise NoDataError("FINVIZ", "no page")

    async def yh():
        raise NotApplicable("YAHOO", "not carried")

    pair = await ask(tv, fv, yh)
    assert pair.asked == ["FINVIZ"]
    assert pair.tv.error["code"] == "NOT_ATTEMPTED"
    assert pair.errors == [{
        "provider": "FINVIZ", "code": "NO_DATA", "message": "no page",
    }]


def test_batch_timeout_error_keeps_timeout_code():
    """Never collapse a server deadline into the upstream's NO_DATA category."""
    error = tools_market._batch_error(
        "BLOOMBERG", "NVDA", ProviderError("BLOOMBERG", "slow", code="TIMEOUT"),
    )
    assert error["code"] == "TIMEOUT"


@pytest.mark.asyncio
async def test_malformed_http_200_is_failure_not_recovery(
    monkeypatch, _no_bloomberg_network
):
    """Validate HTML before recording a real successful provider answer."""
    real_fetch = _no_bloomberg_network
    monkeypatch.setattr(bb_access, "_fetch_html", real_fetch)
    bb_access.note_success()
    bb_access.note_failure("UPSTREAM_ERROR")
    class Session:
        async def get(self, _url):
            return SimpleNamespace(status_code=200, text="<html>blocked</html>")
    paced = SimpleNamespace(
        cache_get=lambda *_args: None,
        require_open=lambda: None,
        cache_set=lambda *_args: None,
    )
    cached = []
    paced.cache_set = lambda *args: cached.append(args)
    monkeypatch.setattr(bb_access, "limiter", lambda _provider: paced)
    monkeypatch.setattr(bb_access, "call", lambda _provider, function, **_kwargs: function())
    monkeypatch.setattr(bb_access, "_session", lambda: Session())
    with pytest.raises(ProviderError) as failed:
        await bb_access._fetch_html("/quote/AAPL:US", "bad-html")
    assert failed.value.code == "SCHEMA_DRIFT"
    assert bb_access.breaker_state()["consecutive_failures"] == 2
    assert bb_access.breaker_state()["circuit"] == "open"
    assert cached == []


async def _no_wait():
    """Return immediately while testing transport behavior without production pacing."""
    return None


@pytest.mark.asyncio
async def test_half_open_concurrency_allows_only_one_transport_probe(
    monkeypatch, _no_bloomberg_network
):
    """Serialize a cooldown expiry probe and reject simultaneous transport attempts."""
    monkeypatch.setattr(bb_access, "_fetch_html", _no_bloomberg_network)
    bb_access.note_success()
    bb_access._BREAKER.update(failures=2, opened_at=time.monotonic() - 1.0)
    monkeypatch.setattr(bb_access, "_COOLDOWN", 0.5)
    entered = 0
    started = asyncio.Event()
    release = asyncio.Event()

    class Session:
        async def get(self, _url):
            nonlocal entered
            entered += 1
            started.set()
            await release.wait()
            return SimpleNamespace(status_code=200, text="<html>still blocked</html>")

    paced = SimpleNamespace(
        cache_get=lambda *_args: None,
        require_open=lambda: None,
        cache_set=lambda *_args: None,
        wait_turn=_no_wait,
        _semaphore=asyncio.Semaphore(4),
    )
    monkeypatch.setattr(bb_access, "limiter", lambda _provider: paced)
    monkeypatch.setattr(bb_access, "_session", lambda: Session())
    monkeypatch.setattr(bb_access, "call", lambda _provider, function, **_kwargs: function())
    probe = asyncio.create_task(bb_access._fetch_html("/quote/AAPL:US", "probe"))
    await asyncio.wait_for(started.wait(), timeout=0.1)
    rejected = await asyncio.gather(*(
        bb_access._fetch_html("/quote/AAPL:US", f"peer-{index}")
        for index in range(3)
    ), return_exceptions=True)
    assert entered == 1
    assert all(
        isinstance(result, ProviderError) and result.code == "UPSTREAM_BLOCKED"
        for result in rejected
    )
    release.set()
    with pytest.raises(ProviderError) as failed:
        await probe
    assert failed.value.code == "SCHEMA_DRIFT"
    assert bb_access.breaker_state()["consecutive_failures"] == 3
    assert bb_access.breaker_state()["circuit"] == "open"


@pytest.mark.asyncio
@pytest.mark.parametrize("direct", [tools_bloomberg.bloomberg_quote, tools_bloomberg.bloomberg_markets])
async def test_direct_cooldown_has_upstream_rate_limit_code(monkeypatch, direct):
    """Translate pre-call limiter refusal in both direct Bloomberg tools."""
    async def limited(*_args):
        raise RateLimitError("BLOOMBERG", 60.0)
    if direct is tools_bloomberg.bloomberg_quote:
        monkeypatch.setattr(bb_access, "quote", limited)
        response = await direct("AAPL")
    else:
        monkeypatch.setattr(bb_access, "board", limited)
        response = await direct()
    assert response["errors"][0]["code"] == "UPSTREAM_RATE_LIMIT"
    assert "bloomberg_circuit" in response


@pytest.mark.asyncio
async def test_database_pages_validate_before_any_provider_lookup(monkeypatch):
    """Reject one-based invalid pagination as typed errors before resolution."""
    async def forbidden(_symbol):
        raise AssertionError("invalid arguments must not trigger provider lookup")
    monkeypatch.setattr(tools_market, "_symbols_for", forbidden)
    for page, size in [(0, 50), (1, 0), (1, 201), (1, True)]:
        with pytest.raises(ProviderError) as rejected:
            await tools_market.stock_earnings("AAPL", page=page, page_size=size)
        assert rejected.value.code == "INVALID_ARGUMENT"
    latest = list(range(250))
    page = tools_market._paged_earnings(
        {"revisions": latest}, sections="revisions,fundamental_series", page=2, page_size=200,
    )
    assert page["revisions"] == list(range(200, 250))
    assert page["table_pages"]["revisions"]["has_more"] is False


@pytest.mark.asyncio
async def test_equibles_protocol_validation_and_original_callable(monkeypatch):
    """Publish oneOf copies while valid call args reach the original typed handler."""
    from mcp.types import CallToolRequest, CallToolRequestParams, ListToolsRequest
    from tapebasis import eq_access

    assert inspect.signature(families.equibles_company).parameters.keys() == {
        "dataset", "filters",
    }
    tool = server.mcp._tool_manager.get_tool("equibles_company")
    assert "oneOf" not in tool.parameters
    assert tool.fn is families.equibles_company
    low_level = await server.mcp._mcp_server.request_handlers[ListToolsRequest](
        ListToolsRequest(method="tools/list")
    )
    published = {item.name: item for item in low_level.root.tools}
    schema = published["equibles_company"].inputSchema
    assert "oneOf" in schema
    Draft202012Validator.check_schema(schema)
    calls = []
    async def fake_get(_path, *, params=None, cache=True):
        calls.append({"path": _path, "params": params})
        return {"profile": "valid", "params": params}
    monkeypatch.setattr(eq_access, "get", fake_get)
    server.mcp._mcp_server.call_tool(validate_input=True)(server.mcp.call_tool)
    try:
        handler = server.mcp._mcp_server.request_handlers[CallToolRequest]

        async def protocol_call(arguments):
            result = await handler(CallToolRequest(params=CallToolRequestParams(
                name="equibles_company", arguments=arguments,
            )))
            assert result.root.content[0].type == "text"
            return result.root

        accepted = await protocol_call(
            {"dataset": "profile", "filters": {"ticker": "NVDA"}}
        )
        assert accepted.isError is False
        assert accepted.structuredContent["data"]["profile"]["profile"] == "valid"
        assert calls == [{"path": "/stocks/NVDA", "params": {}}]
        for args in (
            {"dataset": "unknown", "filters": {}},
            {"dataset": "profile", "filters": {"symbol": "NVDA"}},
            {"dataset": "profile", "filters": {}},
        ):
            with pytest.raises(Exception):
                Draft202012Validator(schema).validate(args)
            rejected = await protocol_call(args)
            assert rejected.isError is True
            assert rejected.content[0].text.startswith("Input validation error:")
        assert len(calls) == 1
    finally:
        server.mcp._mcp_server.call_tool(validate_input=False)(server.mcp.call_tool)


@pytest.mark.asyncio
async def test_normalized_slug_is_not_proven_identity(monkeypatch):
    """Unknown normalization-only symbols never trigger a guessed Bloomberg request."""
    from tapebasis import bb_access as access
    async def resolve(query, provider):
        if provider == "FINVIZ":
            return Resolution(
                query=query, provider=provider, symbol=query, method="normalise",
            )
        if provider == "SA":
            return Resolution(
                query=query, provider=provider, symbol=query.lower(), method="mechanical",
            )
        return Resolution(query=query, provider=provider, method="search")
    async def forbidden(*_args, **_kwargs):
        raise AssertionError("invalid symbol reached a provider quote transport")
    monkeypatch.setattr(tools_market, "resolve", resolve)
    monkeypatch.setattr(access, "quote", forbidden)
    result = await tools_market.stock_quote("ZZZZZ")
    assert [error["code"] for error in result["errors"]] == ["INVALID_TICKER"]
    assert result["data_provider"] == "NONE"
    assert result["provider_calls"] == {
        "asked": [], "answered": [], "did_not_answer": [],
        "not_attempted": ["TRADINGVIEW"], "coverage": "NONE",
    }


@pytest.mark.asyncio
async def test_explicit_bloomberg_id_is_not_a_mechanical_guess(monkeypatch):
    """An explicit Bloomberg id reaches its provider after native searches miss."""
    from tapebasis import bb_access as access

    async def resolve(query, provider):
        return Resolution(query=query, provider=provider, method="search")

    asked = []

    async def bloomberg_failure(_symbol):
        asked.append(_symbol)
        raise ProviderError("BLOOMBERG", "page refused", code="UPSTREAM_BLOCKED")

    monkeypatch.setattr(tools_market, "resolve", resolve)
    monkeypatch.setattr(
        tools_market, "resolve_sa",
        lambda query: Resolution(query=query, provider="SA", method="normalise"),
    )
    monkeypatch.setattr(access, "quote", bloomberg_failure)
    result = await tools_market.stock_quote("AAPL:US")

    assert asked == ["AAPL:US"]
    assert result["errors"] == [{
        "provider": "BLOOMBERG", "code": "UPSTREAM_BLOCKED",
        "message": "page refused",
    }]
    assert result["provider_calls"]["asked"] == ["BLOOMBERG"]
    assert result["provider_calls"]["did_not_answer"] == ["BLOOMBERG"]


@pytest.mark.asyncio
async def test_batch_never_turns_normalized_tickers_into_bloomberg_guesses(monkeypatch):
    """The batch admission rule prevents unverified mechanical Bloomberg fetches."""
    from tapebasis import bb_access as access

    async def resolve(query, provider):
        symbol = None
        return Resolution(
            query=query, provider=provider, symbol=symbol, method="normalise",
        )

    async def no_rows(_symbols):
        return []

    async def forbidden(*_args, **_kwargs):
        raise AssertionError("unverified batch identity reached a quote transport")

    monkeypatch.setattr(tools_market, "resolve", resolve)
    monkeypatch.setattr(
        tools_market, "resolve_sa",
        lambda query: Resolution(query=query, provider="SA", method="normalise"),
    )
    monkeypatch.setattr(tools_market.fv_access, "screener_rows", no_rows)
    monkeypatch.setattr(access, "quote", forbidden)
    result = await tools_market.stock_prices("ZZZZZ")
    row = result["data"][0]

    assert row["data_provider"] == "NONE"
    assert "BLOOMBERG" not in row["asked"]
    assert "unverified" in row["misses"]["BLOOMBERG"]
    assert all(error["provider"] != "BLOOMBERG" for error in row["errors"])


@pytest.mark.asyncio
async def test_search_failure_never_becomes_fake_invalid_symbol(monkeypatch):
    """Preserve typed native-search failure instead of claiming a proven miss."""
    from tapebasis import symbols
    async def failed(_query):
        raise ProviderError("YAHOO", "search refused", code="UPSTREAM_RATE_LIMIT")
    monkeypatch.setattr(symbols, "_yahoo_search", failed)
    symbols.clear_cache()
    resolution = await symbols.resolve_yahoo("ZZZZZ")
    assert resolution.error["provider"] == "YAHOO"
    assert resolution.error["code"] == "UPSTREAM_RATE_LIMIT"

    async def failed_investing(_bare):
        raise ProviderError("INVESTING", "search refused", code="UPSTREAM_BLOCKED")
    from tapebasis import investing_access
    monkeypatch.setattr(investing_access, "search", failed_investing)
    result = await tools_market.stock_quote("ZZZZZ")
    assert {error["code"] for error in result["errors"]} == {
        "UPSTREAM_RATE_LIMIT", "UPSTREAM_BLOCKED",
    }
    assert {error["provider"] for error in result["errors"]} == {"YAHOO", "INVESTING"}
    assert result["provider_calls"] == {
        "asked": ["YAHOO", "INVESTING"], "answered": [],
        "did_not_answer": ["YAHOO", "INVESTING"],
        "not_attempted": ["TRADINGVIEW"], "coverage": "NONE",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(("name", "args"), [
    ("quote", ("NASDAQ:AAPL",)),
    ("quotes", (["NASDAQ:AAPL"],)),
    ("history", ("NASDAQ:AAPL",)),
    ("history_candles", ("NASDAQ:AAPL",)),
    ("stock_screen", ()),
    ("technical_analysis", ("AAPL",)),
    ("news", ("AAPL",)),
    ("index_snapshot", ()),
    ("market_snapshot", ()),
    ("earnings", ("AAPL",)),
])
async def test_legacy_access_has_no_scanner_page_feed_or_search(
    monkeypatch, name, args,
):
    """Legacy access stubs translate to NOT_ATTEMPTED before transport or search."""
    import socket
    from tapebasis import symbols
    from tapebasis.reconcile import _error_dict

    def refuse_socket(*_args, **_kwargs):
        raise AssertionError("retired TradingView access attempted a socket")

    async def refuse_discovery(*_args, **_kwargs):
        raise AssertionError("retired TradingView access attempted symbol discovery")

    monkeypatch.setattr(socket, "create_connection", refuse_socket)
    monkeypatch.setattr(socket.socket, "connect", refuse_socket)
    monkeypatch.setattr(symbols, "shared_client", refuse_discovery)
    monkeypatch.setattr(symbols, "call", refuse_discovery)
    assert not hasattr(symbols, "_tradingview_search")
    assert not hasattr(symbols, "_tradingview_quotes")
    with pytest.raises(NotApplicable) as disabled:
        await getattr(tv_access, name)(*args)
    error = _error_dict("TRADINGVIEW", disabled.value)
    assert error["provider"] == "TRADINGVIEW"
    assert error["code"] == "NOT_ATTEMPTED"
    assert "disabled by policy" in error["message"]


async def _analysis_fixture(monkeypatch, *, yahoo_failure=False):
    """Return analysis with local Finviz and Yahoo legs and guarded disabled access."""
    async def resolve(query, provider):
        symbols = {"FINVIZ": "AAPL", "YAHOO": "AAPL"}
        return Resolution(query=query, provider=provider, symbol=symbols.get(provider))

    async def finviz(_symbol):
        return {"snapshot_numeric": {"Price": 201.0, "RSI (14)": 52.5}}

    async def yahoo(_symbol):
        if yahoo_failure:
            raise ProviderError("YAHOO", "chart refused", code="UPSTREAM_BLOCKED")
        return {"price": 201.0, "change_pct": 0.5, "market_time": 1793739601}

    async def retired(*_args, **_kwargs):
        raise AssertionError("technical analysis must not call retired TradingView access")

    real_ask = tools_market.ask

    async def scoped_ask(tv_fn=None, *args, **kwargs):
        """Reject a disabled call plan before delegating the real fan-out."""
        assert tv_fn is None
        return await real_ask(tv_fn, *args, **kwargs)

    from tapebasis import fv_access, yh_access

    monkeypatch.setattr(tools_market, "resolve", resolve)
    monkeypatch.setattr(tools_market, "ask", scoped_ask)
    monkeypatch.setattr(tv_access, "technical_analysis", retired)
    monkeypatch.setattr(fv_access, "quote", finviz)
    monkeypatch.setattr(yh_access, "quote", yahoo)
    return await tools_market.technical_analysis("AAPL")


@pytest.mark.asyncio
async def test_analysis_disabled_preserves_independent_success(monkeypatch):
    """Keep independent quotes ALL while naming the disabled indicator capability."""
    result = await _analysis_fixture(monkeypatch)
    status = result["data"]["analysis_status"]
    assert result["data"]["analysis"] is None
    assert result["data"]["analysis_available"] is False
    assert status["provider"] == "TRADINGVIEW"
    assert status["attempted"] is False
    assert status["code"] == "NOT_ATTEMPTED"
    assert "disabled by policy" in status["reason"]
    assert result["data"]["finviz_snapshot"]["RSI (14)"] == 52.5
    assert result["data"]["yahoo_quote"] == {
        "price": 201.0, "change_pct": 0.5, "market_time": 1793739601,
    }
    assert result["data_provider"] == "ALL"
    assert result["providers_answered"] == ["FINVIZ", "YAHOO"]
    assert result["errors"] == []
    assert "TRADINGVIEW" not in result["sources"]


@pytest.mark.asyncio
async def test_analysis_keeps_a_genuine_independent_failure_partial(monkeypatch):
    """A failed Yahoo leg remains a failure instead of being hidden by disabled scope."""
    result = await _analysis_fixture(monkeypatch, yahoo_failure=True)
    assert result["data_provider"] == "FINVIZ"
    assert result["data"]["analysis_available"] is False
    assert result["data"]["finviz_snapshot"]["Price"] == 201.0
    assert result["data"]["yahoo_quote"]["price"] is None
    assert result["providers_answered"] == ["FINVIZ"]
    assert result["errors"] == [{
        "provider": "YAHOO", "code": "UPSTREAM_BLOCKED", "message": "chart refused",
    }]
    assert all(error["provider"] != "TRADINGVIEW" for error in result["errors"])
