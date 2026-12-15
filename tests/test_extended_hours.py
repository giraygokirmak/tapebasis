"""Independent Finviz, Yahoo and StockAnalysis extended-hours contracts.

TradingView scanner and BOATS socket access is retired. These tests verify the
remaining providers keep independent readings and that a disabled provider is
neither called nor reported as an attempted upstream failure.
"""
from __future__ import annotations

import pytest
from datetime import datetime, timezone
import urllib.error

from tapebasis import tools_market
from tapebasis.symbols import Resolution


def _resolved(provider: str, symbol: str) -> Resolution:
    return Resolution(
        query="AAPL",
        provider=provider,
        symbol=symbol,
        method="explicit",
        confidence=1.0,
        note="",
    )


@pytest.fixture
def fake_hours(monkeypatch, fv_quote):
    """Return independently configurable Finviz, Yahoo and SA session fakes."""
    from tapebasis import fv_access, sa_access, yh_access

    state = {
        "yh": {},
        "sa": {"price": 331.9, "extended_hours": {}},
        "now": None,
    }

    async def fv_quote_call(symbol):
        return fv_quote

    async def sa_quote_call(symbol):
        return state["sa"]

    async def yh_hours(symbol):
        return state["yh"]

    async def yh_overnight(symbol):
        return None

    async def fake_resolve(query, provider, **kwargs):
        if provider == tools_market.TRADINGVIEW:
            return Resolution(
                query=query,
                provider=provider,
                method="none",
                note="TradingView extended-hours access is disabled",
            )
        symbols = {
            "FINVIZ": query.upper(),
            "YAHOO": query.upper(),
            "SA": query.lower(),
            "BLOOMBERG": f"{query.upper()}:US",
        }
        if provider not in symbols:
            return Resolution(query=query, provider=provider, method="none")
        return _resolved(provider, symbols[provider])

    monkeypatch.setattr(fv_access, "quote", fv_quote_call)
    monkeypatch.setattr(sa_access, "quote", sa_quote_call)
    monkeypatch.setattr(yh_access, "extended_hours", yh_hours)
    monkeypatch.setattr(yh_access, "overnight", yh_overnight)
    monkeypatch.setattr(tools_market, "resolve", fake_resolve)
    monkeypatch.setattr(
        tools_market,
        "_utc_now",
        lambda: state["now"] or datetime.now(timezone.utc),
    )
    return state


def _use_same_premarket_prints(monkeypatch):
    """Serve a dated Yahoo/SA premarket pair without another extended print."""
    from tapebasis import fv_access, sa_access

    async def empty_finviz(symbol):
        return {"after_hours": {}, "snapshot_numeric": {}, "last_close": {}}

    async def sa_quote_call(symbol):
        return {
            "symbol": "NVDA",
            "price": 166.19,
            "extended_hours": {
                "session": "Pre-market",
                "price": 169.9225,
                "previous_close": 166.19,
                "change_percent": (169.9225 / 166.19 - 1) * 100,
                "price_timestamp": "2026-11-13T10:08:11.123+00:00",
            },
        }

    monkeypatch.setattr(fv_access, "quote", empty_finviz)
    monkeypatch.setattr(sa_access, "quote", sa_quote_call)


def _same_yahoo_premarket():
    """Return Yahoo premarket and regular observations used by comparison tests."""
    return {
        "pre_market": {
            "price": 169.9275,
            "as_of_utc": "2026-11-13T10:08:00Z",
            "reference_close": 166.19,
        },
        "regular": {"price": 166.19, "as_of_utc": "2026-11-12T21:00:00Z"},
    }


@pytest.mark.asyncio
async def test_yahoo_and_stockanalysis_premarket_timestamps_compare(
    fake_hours, monkeypatch
):
    """A dated, tight Yahoo/SA premarket pair agrees without a TV reading."""
    _use_same_premarket_prints(monkeypatch)
    fake_hours["yh"] = _same_yahoo_premarket()
    fake_hours["now"] = datetime(2026, 11, 13, 10, 8, tzinfo=timezone.utc)
    result = await tools_market.stock_extended_hours("NVDA")
    data = result["data"]
    comparison = data["after_hours_comparison"]
    pair = next(
        row for row in comparison["pairs"]
        if row["between"] == ["YAHOO", "SA"]
    )

    assert set(comparison["values"]) == {"YAHOO", "SA"}
    assert pair["match"] is True
    assert "not_comparable" not in pair
    assert comparison["match"] is True
    assert comparison["diff_pct"] == pytest.approx(0.0029)
    assert "not_comparable" not in comparison
    assert data["session"] == tools_market.PRE_MARKET
    assert result["verification"] == "MULTI_SOURCE"
    assert data["after_hours_readings"]["YAHOO"]["as_of_utc"] == (
        "2026-11-13T10:08:00Z"
    )
    assert data["after_hours_readings"]["SA"]["as_of_utc"] == (
        "2026-11-13T10:08:11.123000Z"
    )
    assert all(
        reading["as_of_utc"] is not None
        for reading in data["after_hours_readings"].values()
    )


@pytest.mark.asyncio
async def test_after_hours_reading_schema_and_finviz_reference(
    fake_hours, fv_quote
):
    """Every reading has one schema; Finviz prefers its explicit prior close."""
    fv_quote["after_hours"]["change_percent"] = -0.63
    data = (await tools_market.stock_extended_hours("AAPL"))["data"]

    assert set(data["after_hours_readings"]) == {"FINVIZ"}
    for reading in data["after_hours_readings"].values():
        assert set(reading) == {
            "price", "session", "timestamp", "as_of_utc", "reference_close",
            "change", "change_percent", "change_reference",
        }
    finviz = data["after_hours_readings"]["FINVIZ"]
    assert finviz["session"] is None
    assert finviz["timestamp"] is None
    assert finviz["as_of_utc"] is None
    assert finviz["reference_close"] == pytest.approx(338.32)
    assert finviz["reference_close"] != pytest.approx(329.8 / (1 - 0.63 / 100))
    assert finviz["change"] == pytest.approx(329.8 - 338.32)
    assert finviz["change_percent"] == pytest.approx(
        (329.8 - 338.32) / 338.32 * 100
    )
    assert finviz["change_reference"] == "FINVIZ.snapshot_numeric.Prev Close"


@pytest.mark.asyncio
async def test_extended_hour_changes_use_the_last_regular_close(
    fake_hours, monkeypatch
):
    """Yahoo and SA premarket prints share the last regular close as baseline."""
    _use_same_premarket_prints(monkeypatch)
    fake_hours["yh"] = _same_yahoo_premarket()
    data = (await tools_market.stock_extended_hours("NVDA"))["data"]
    for provider in ("YAHOO", "SA"):
        reading = data["after_hours_readings"][provider]
        assert reading["reference_close"] == pytest.approx(166.19)
        assert reading["change_percent"] == pytest.approx(
            (reading["price"] - 166.19) / 166.19 * 100
        )


@pytest.mark.asyncio
async def test_yahoo_sessions_still_win_when_present(fake_hours):
    """Yahoo's own session timeline retains its volume and regular close."""
    fake_hours["yh"] = {
        "pre_market": {"price": 332.0, "change_pct": 0.1, "volume": 5000},
        "regular": {"price": 331.9, "change_pct": -1.9},
        "post_market": None,
    }
    result = await tools_market.stock_extended_hours("AAPL")
    data = result["data"]
    assert data["pre_market"] == {
        "price": 332.0,
        "change_pct": 0.1,
        "volume": 5000,
    }
    assert data["regular"] == {"price": 331.9, "change_pct": -1.9}
    assert data["post_market"] is None
    assert data["tradingview_premarket_volume"] is None
    assert data["tradingview_postmarket_volume"] is None


@pytest.mark.asyncio
async def test_only_like_sessions_are_compared(fake_hours, monkeypatch, sa_quote):
    """A pre-market print is not a disagreement with yesterday's post print."""
    from tapebasis import fv_access, sa_access

    fake_hours["yh"] = {
        "pre_market": {
            "price": 332.5,
            "as_of_utc": "2026-11-04T13:30:00+00:00",
        },
        "post_market": {
            "price": 330.1,
            "as_of_utc": "2026-11-03T21:00:00+00:00",
        },
        "regular": {
            "price": 331.9,
            "as_of_utc": "2026-11-03T21:00:00+00:00",
        },
    }
    monkeypatch.setattr(sa_access, "quote", lambda symbol: _async_value(sa_quote))

    async def empty_finviz(symbol):
        return {"after_hours": {}}

    monkeypatch.setattr(fv_access, "quote", empty_finviz)
    data = (await tools_market.stock_extended_hours("AAPL"))["data"]
    comparison = data["after_hours_comparison"]

    assert comparison["values"]["YAHOO"] == pytest.approx(332.5)
    assert comparison["values"]["SA"] == pytest.approx(329.8)
    yahoo_sa = next(
        pair for pair in comparison["pairs"]
        if pair["between"] == ["YAHOO", "SA"]
    )
    assert yahoo_sa["match"] is None
    assert "different trading sessions" in yahoo_sa["not_comparable"]


@pytest.mark.asyncio
async def test_undated_reads_reach_the_envelope_as_not_comparable(
    fake_hours, monkeypatch, sa_quote
):
    """The envelope repeats the unresolved session verdict, not agreement."""
    from tapebasis import fv_access, sa_access

    fake_hours["yh"] = {"post_market": {
        "price": 330.0,
        "as_of_utc": "2026-11-03T21:00:00+00:00",
    }}
    sa_quote["extended_hours"]["price_timestamp"] = None

    async def empty_finviz(symbol):
        return {"after_hours": {}}

    monkeypatch.setattr(fv_access, "quote", empty_finviz)
    monkeypatch.setattr(sa_access, "quote", lambda symbol: _async_value(sa_quote))

    result = await tools_market.stock_extended_hours("AAPL")

    comparison = result["comparisons"][0]
    assert comparison["field"] == "after_hours_price"
    assert comparison["match"] is None
    assert comparison["not_comparable"]
    assert "Compared fields agree within tolerance" not in result["notice"]
    assert "Not cross-checked" in result["notice"]
    assert any("after_hours_price" in warning for warning in result["warnings"])


@pytest.mark.asyncio
async def test_undated_extended_print_is_not_comparable(fake_hours):
    """An undated Finviz print cannot create a session comparison verdict."""
    fake_hours["yh"] = {
        "pre_market": None,
        "post_market": {
            "price": 350.0,
            "as_of_utc": "2026-11-03T21:00:00+00:00",
        },
    }
    data = (await tools_market.stock_extended_hours("AAPL"))["data"]
    comparison = data["after_hours_comparison"]

    assert data["after_hours_readings"]["YAHOO"]["price"] == pytest.approx(350.0)
    assert comparison["match"] is None
    assert comparison["not_comparable"] is True
    for pair in comparison["pairs"]:
        assert pair["match"] is None
        assert pair.get("not_comparable")


@pytest.mark.asyncio
async def test_stockanalysis_keeps_its_named_session_when_undated(
    fake_hours, monkeypatch, sa_quote
):
    """A named but undated extended print cannot contradict another window."""
    from tapebasis import fv_access, sa_access

    fake_hours["yh"] = {
        "post_market": {
            "price": 330.0,
            "as_of_utc": "2026-11-03T21:00:00+00:00",
        },
    }
    sa_quote["extended_hours"]["price_timestamp"] = None
    sa_quote["extended_hours"]["price"] = 350.0
    monkeypatch.setattr(sa_access, "quote", lambda symbol: _async_value(sa_quote))

    async def no_finviz(symbol):
        return {"after_hours": {}}

    monkeypatch.setattr(fv_access, "quote", no_finviz)

    comparison = (await tools_market.stock_extended_hours("AAPL"))["data"][
        "after_hours_comparison"
    ]
    pair = next(
        pair for pair in comparison["pairs"]
        if pair["between"] == ["YAHOO", "SA"]
    )

    assert pair["match"] is None
    assert "undated" in pair["not_comparable"]
    assert "as_of_utc/price_timestamp" in pair["not_comparable"]


async def _async_value(value):
    """Return a fake provider payload from an awaitable access function."""
    return value


# -- Overnight provider and retirement contracts -----------------------------


@pytest.mark.asyncio
async def test_yahoo_only_overnight_is_current_and_never_calls_tradingview(
    fake_hours, monkeypatch
):
    """Yahoo supplies the fresh overnight print without scanner or socket calls."""
    from tapebasis import tv_access, yh_access

    stamp = 1793754000  # 2026-11-04 01:00 UTC: the prior evening at 20:00 ET
    fake_hours["now"] = datetime.fromtimestamp(stamp + 120, timezone.utc)
    tv_calls = []

    async def yahoo_overnight(symbol):
        return {
            "session": "overnight",
            "price": 332.05,
            "change": 0.15,
            "change_percent": 0.045,
            "reference_close": 331.9,
            "print_time": stamp,
            "exchange": "Blue Ocean ATS",
            "feed_mode": "streaming",
        }

    async def forbidden_quote(symbol):
        tv_calls.append(("quote", symbol))
        raise AssertionError("retired TradingView scanner quote was invoked")

    async def forbidden_socket(tickers, **kwargs):
        tv_calls.append(("socket", tickers))
        raise AssertionError("retired TradingView BOATS socket was invoked")

    monkeypatch.setattr(yh_access, "overnight", yahoo_overnight)
    monkeypatch.setattr(tv_access, "quote", forbidden_quote)
    monkeypatch.setattr(tv_access, "live_session_quotes", forbidden_socket)
    result = await tools_market.stock_extended_hours("AAPL")
    data = result["data"]

    assert tv_calls == []
    assert data["overnight"]["price"] == pytest.approx(332.05)
    assert data["overnight"]["print_time"] == stamp
    assert data["overnight"]["as_of_utc"] == "2026-11-04T01:00:00Z"
    assert data["overnight_source"] == tools_market.YAHOO
    assert set(data["overnight_readings"]) == {tools_market.YAHOO}
    assert data["overnight"]["is_current"] is True
    assert data["overnight"]["session_window_start_utc"] == "2026-11-04T01:00:00Z"
    assert data["overnight_is_current"] is True
    assert data["session"] == tools_market.OVERNIGHT
    assert result["fields"]["overnight.price"]["source"] == tools_market.YAHOO
    assert result["fields"]["overnight.price"]["supplied"] == [tools_market.YAHOO]
    assert result["fields"]["overnight.price"]["compared"] == []
    assert result["comparisons"][-1]["field"] == "overnight_price"
    assert result["comparisons"][-1]["values"] == {tools_market.YAHOO: 332.05}


@pytest.mark.asyncio
async def test_retired_tradingview_keys_add_no_coverage_or_errors(fake_hours):
    """The disabled provider leaves null compatibility fields and is not asked."""
    result = await tools_market.stock_extended_hours("AAPL")
    data = result["data"]

    for key in (
        "tradingview_premarket_close",
        "tradingview_premarket_volume",
        "tradingview_postmarket_close",
        "tradingview_postmarket_volume",
    ):
        assert data[key] is None
    assert data["overnight_readings"] == {}
    assert data["overnight"] is None
    assert data["overnight_source"] is None
    assert all(
        error["provider"] != tools_market.TRADINGVIEW
        for error in data["overnight_errors"]
    )
    assert tools_market.TRADINGVIEW not in result["providers_answered"]
    assert all(
        error["provider"] != tools_market.TRADINGVIEW
        for error in result["errors"]
    )
    assert tools_market.TRADINGVIEW not in result["sources"]
    assert result["data_provider"] == "ALL"
    assert result["data_provider"] != "PARTIAL"


@pytest.mark.asyncio
async def test_overnight_failure_does_not_silently_become_no_print(
    fake_hours, monkeypatch
):
    """A Yahoo overnight endpoint failure remains visible beside other sessions."""
    from tapebasis import tv_access, yh_access
    from tapebasis.providers_state import ProviderError

    async def yahoo_overnight(symbol):
        raise ProviderError(tools_market.YAHOO, "not available")

    async def forbidden_quote(symbol):
        raise AssertionError("retired TradingView scanner quote was invoked")

    async def forbidden_socket(tickers, **kwargs):
        raise AssertionError("retired TradingView BOATS socket was invoked")

    monkeypatch.setattr(yh_access, "overnight", yahoo_overnight)
    monkeypatch.setattr(tv_access, "quote", forbidden_quote)
    monkeypatch.setattr(tv_access, "live_session_quotes", forbidden_socket)
    result = await tools_market.stock_extended_hours("AAPL")
    expected = [{
        "provider": tools_market.YAHOO,
        "code": "PROVIDER_ERROR",
        "message": "not available",
        "detail": {"capability": "overnight"},
    }]

    assert result["data"]["overnight"] is None
    assert result["data"]["overnight_source"] is None
    assert result["data"]["overnight_errors"] == expected
    assert result["errors"] == expected
    assert all(
        error["provider"] != tools_market.TRADINGVIEW
        for error in result["errors"]
    )
    assert result["data_provider"] == "ALL"


@pytest.mark.asyncio
async def test_historical_yahoo_overnight_is_quoted_but_not_live(
    fake_hours, monkeypatch
):
    """A dated overnight print stays available without being promoted to live."""
    from tapebasis import yh_access

    stamp = 1794560399
    fake_hours["now"] = datetime(2026, 11, 13, 9, 31, tzinfo=timezone.utc)
    fake_hours["yh"] = {
        "pre_market": {"price": 335.87, "as_of_utc": "2026-11-13T09:30:00Z"},
        "regular": {"price": 333.49, "as_of_utc": "2026-11-12T21:00:00Z"},
    }

    async def yahoo_overnight(symbol):
        return {
            "session": "overnight",
            "price": 166.58,
            "print_time": stamp,
            "exchange": "Blue Ocean ATS",
            "feed_mode": "Yahoo overnight quote header",
        }

    monkeypatch.setattr(yh_access, "overnight", yahoo_overnight)
    data = (await tools_market.stock_extended_hours("NVDA"))["data"]

    assert data["overnight"]["price"] == pytest.approx(166.58)
    assert data["overnight"]["is_current"] is False
    assert data["overnight"]["session_window_start_utc"] == "2026-11-13T01:00:00Z"
    assert data["overnight_is_current"] is False
    assert data["session"] == tools_market.PRE_MARKET
    assert data["pre_market"]["price"] == pytest.approx(335.87)


@pytest.mark.asyncio
async def test_overnight_does_not_claim_pre_market_print_is_live(
    fake_hours, monkeypatch
):
    """A dated Yahoo overnight print inside its window sets the session label."""
    from tapebasis import yh_access

    stamp = 1793754000
    fake_hours["now"] = datetime.fromtimestamp(stamp + 120, timezone.utc)
    fake_hours["yh"] = {
        "pre_market": {"price": 332.47, "as_of_utc": "2026-11-04T01:01:00Z"},
    }

    async def yahoo_overnight(symbol):
        return {
            "session": "overnight",
            "price": 332.0,
            "print_time": stamp,
            "exchange": "Blue Ocean ATS",
        }

    monkeypatch.setattr(yh_access, "overnight", yahoo_overnight)
    data = (await tools_market.stock_extended_hours("AAPL"))["data"]

    assert data["session"] == tools_market.OVERNIGHT
    assert data["overnight"]["session"] == "overnight"
    assert data["overnight_source"] == tools_market.YAHOO
    assert tools_market.TRADINGVIEW not in data["overnight_readings"]


@pytest.mark.asyncio
async def test_yahoo_overnight_reads_the_web_header_fields(
    monkeypatch, _isolate_extended_session_upstreams
):
    """The Blue Ocean header is a quote field, not a 1-minute candle."""
    from tapebasis import yh_access

    calls = []
    async def fake_get(fetch):
        calls.append(fetch)
        return {
            "quoteResponse": {"result": [{
                "symbol": "NVDA",
                "regularMarketPrice": 166.19,
                "overnightMarketPrice": {"raw": 166.0},
                "overnightMarketTime": 1793822400,
                "overnightMarketChangePercent": {"raw": -0.1075},
            }], "error": None},
        }

    monkeypatch.setattr(
        yh_access, "overnight", _isolate_extended_session_upstreams[0]
    )
    monkeypatch.setattr(yh_access, "_yahoo_quote_request", fake_get)
    block = await yh_access.overnight("NVDA")
    assert len(calls) == 1
    assert block["price"] == pytest.approx(166.0)
    assert block["print_time"] == 1793822400
    assert block["reference_close"] == pytest.approx(166.19)
    assert block["change_percent"] == pytest.approx(-0.1075)
    assert block["volume"] is None
    captured = {}

    def capture_page(_opener, params):
        """Capture the prepared quote-header parameters without networking."""
        captured.update(params)
        return {"quoteResponse": {"result": [{}], "error": None}}
    monkeypatch.setattr(yh_access, "_quote_page", capture_page)
    import asyncio
    await asyncio.to_thread(calls[0], object(), {
        "overnightPrice": "true", "formatted": "true", "crumb": "guest",
    })
    assert captured["overnightPrice"] == "true"
    assert captured["symbols"] == "NVDA"
    assert captured["fields"] == ",".join([
        "symbol", "regularMarketPrice", "overnightMarketPrice",
        "overnightMarketChange", "overnightMarketChangePercent", "overnightMarketTime",
    ])


@pytest.mark.asyncio
async def test_yahoo_overnight_never_infers_a_different_reference_close():
    """Yahoo's regular price is the only published overnight change baseline."""
    from tapebasis.yh_access import _shape_overnight

    block = _shape_overnight("NVDA", {
        "quoteResponse": {"result": [{
            "overnightMarketPrice": 166.52,
            "overnightMarketChange": -2,
            "overnightMarketTime": 1794560388,
            "regularMarketPreviousClose": 173.73,
            "fulldayPrice": 168.2,
        }], "error": None},
    })
    assert block["reference_close"] is None
    assert block["price"] == pytest.approx(166.52)
    assert block["change"] == pytest.approx(-2)


def test_yahoo_overnight_rejects_an_undated_print():
    """A price without its observation time is not an overnight observation."""
    from tapebasis.yh_access import _shape_overnight

    block = _shape_overnight("NVDA", {
        "quoteResponse": {"result": [{
            "regularMarketPrice": 166.19,
            "overnightMarketPrice": 166.52,
            "postMarketPrice": 168.0,
        }], "error": None},
    })
    assert block is None


@pytest.mark.asyncio
async def test_yahoo_quote_session_unwraps_cookie_opener_and_cookie_crumb(monkeypatch):
    """Reuse Yahoo's native (crumb, opener) session without swapping identities."""
    from tapebasis import yh_access

    opener = type("Opener", (), {})()
    async def no_handshake():
        raise AssertionError("an unexpired cached session must be reused")
    monkeypatch.setattr(yh_access.blocking_pool, "run", no_handshake)
    yh_access._quote_session.update(opener=opener, crumb="guest", created=9999.0)
    monkeypatch.setattr(yh_access.time, "monotonic", lambda: 10000.0)

    async def cached():
        return await yh_access._quote_session_credentials()

    assert tuple(await cached()) == (opener, "guest")
    yh_access._quote_session.update(opener=None, crumb=None, created=0.0)

    async def handshake(_fn):
        return ("guest", opener)
    monkeypatch.setattr(yh_access.blocking_pool, "run", handshake)
    assert tuple(await cached()) == (opener, "guest")
    yh_access._quote_session.update(opener=None, crumb=None, created=0.0)


@pytest.mark.asyncio
async def test_yahoo_quote_request_refreshes_only_its_failed_session(monkeypatch):
    """A 401 gets one fresh cookie/crumb pair, never an opener/crumb swap."""
    from tapebasis import yh_access

    first, second = object(), object()
    state = {"opener": first, "crumb": "one", "created": 100.0}
    monkeypatch.setattr(yh_access.time, "monotonic", lambda: 100.0)
    monkeypatch.setattr(yh_access, "_quote_session", state)
    calls = []

    async def transport(fn, *args):
        if fn is yh_access._cookie_session:
            return await yh_access._cookie_session()
        opener, params = args
        calls.append((opener, params["crumb"]))
        if len(calls) == 1:
            raise urllib.error.HTTPError(
                "https://query1.finance.yahoo.com", 401, "expired", {}, None
            )
        return {"quoteResponse": {"result": [{}], "error": None}}

    async def cookie_session():
        return "two", second

    async def immediate(_provider, fn):
        return await fn()

    monkeypatch.setattr(yh_access.blocking_pool, "run", transport)
    monkeypatch.setattr(yh_access, "_cookie_session", cookie_session)
    monkeypatch.setattr(yh_access, "call", immediate)
    result = await yh_access._yahoo_quote_request(lambda opener, params: {})
    assert result["quoteResponse"]["error"] is None
    assert calls == [(first, "one"), (second, "two")]
    assert state == {"opener": second, "crumb": "two", "created": 100.0}


@pytest.mark.asyncio
async def test_yahoo_quote_limiter_exhaustion_is_a_typed_rate_limit(monkeypatch):
    """The quote header reports limiter exhaustion as UPSTREAM_RATE_LIMIT."""
    from tapebasis import yh_access
    from tapebasis.providers_state import ProviderError
    from tapebasis.ratelimit import RateLimitError

    async def exhausted(_provider, _fn):
        raise RateLimitError("YAHOO", 5.0)

    monkeypatch.setattr(yh_access, "_quote_session_credentials", lambda: _async_value((object(), "x")))
    monkeypatch.setattr(yh_access, "call", exhausted)
    with pytest.raises(ProviderError) as exc:
        await yh_access._yahoo_quote_request(lambda opener, params: {})
    assert exc.value.code == "UPSTREAM_RATE_LIMIT"


@pytest.mark.asyncio
async def test_yahoo_429_enters_the_shared_limiter(monkeypatch):
    """The real quote-page path records cooldown and reports a typed failure."""
    from tapebasis import yh_access
    from tapebasis.providers_state import ProviderError

    class Opener:
        def open(self, request, timeout):
            """Reject this synthetic request without reaching Yahoo."""
            assert timeout == 15.0
            raise urllib.error.HTTPError(
                request.full_url, 429, "throttled", {}, None
            )

    paced = yh_access.limiter("YAHOO")
    monkeypatch.setattr(paced, "_cooldown_until", 0.0)
    monkeypatch.setattr(paced, "max_retries", 0)
    monkeypatch.setattr(yh_access, "_quote_session", {
        "opener": Opener(), "crumb": "guest", "created": yh_access.time.monotonic(),
    })
    with pytest.raises(ProviderError) as exc:
        await yh_access._yahoo_quote_request(yh_access._quote_page)
    assert exc.value.code == "UPSTREAM_RATE_LIMIT"
    assert paced._cooldown_until > yh_access.time.monotonic()


# -- Yahoo's chart shape ------------------------------------------------------


def _yahoo_chart(*, candles: list[tuple[int, float | None]], periods=None) -> dict:
    """A minimal Yahoo chart payload with per-day session windows."""
    meta = {
        "currency": "USD",
        "exchangeName": "NMS",
        "regularMarketPrice": 348.51,
        "regularMarketTime": 1794344400,
        "previousClose": 350.69,
        "chartPreviousClose": 350.69,
        "currentTradingPeriod": {
            "pre": {"start": 1794387600, "end": 1794407400},
            "regular": {"start": 1794407400, "end": 1794430800},
            "post": {"start": 1794430800, "end": 1794445200},
        },
    }
    if periods is not None:
        meta["tradingPeriods"] = periods
    return {
        "chart": {
            "result": [
                {
                    "meta": meta,
                    "timestamp": [ts for ts, _ in candles],
                    "indicators": {"quote": [{"close": [c for _, c in candles]}]},
                }
            ]
        }
    }


def test_yahoo_range_one_day_no_longer_carries_candles():
    """The request asks for the narrowest window that still has candles.

    ``range=1d`` is answered with ``meta`` alone now, so a shaper that reads
    ``timestamp`` reported "unexpected response shape: 'timestamp'" on every
    call and the session timeline silently disappeared from the response.
    """
    from tapebasis.services.extended_hours_service import (
        _quote_url,
    )
    from tapebasis.yh_access import _CHART

    url = _quote_url("AAPL")
    assert url.startswith(f"{_CHART}/AAPL?")
    assert "range=2d" in url
    assert "includePrePost=true" in url


def test_yahoo_candle_time_is_a_parseable_utc_timestamp():
    """Yahoo preserves candle seconds in an ISO timestamp the freshness parser reads."""
    from tapebasis.freshness import parse_market_timestamp
    from tapebasis.services.extended_hours_service import (
        _fmt_time,
    )

    epoch = int(datetime(2026, 11, 13, 10, 40, tzinfo=timezone.utc).timestamp())
    rendered = _fmt_time(epoch)

    assert rendered == "2026-11-13T10:40:00Z"
    parsed = parse_market_timestamp(rendered)
    assert parsed is not None
    assert parsed.tzinfo == timezone.utc
    assert parsed.timestamp() == epoch


def test_yahoo_candle_shaping_carries_the_parseable_time():
    """The public Yahoo premarket block exposes the candle's own ISO timestamp."""
    from tapebasis.services.extended_hours_service import (
        _shape_extended_hours,
    )

    epoch = 1794395000  # Inside the fixture's actual premarket window.
    expected = datetime.fromtimestamp(epoch, timezone.utc).isoformat().replace(
        "+00:00", "Z"
    )
    shaped = _shape_extended_hours(
        "NVDA", _yahoo_chart(candles=[(epoch, 169.9275)])
    )

    assert shaped["pre_market"]["as_of_utc"] == expected


def test_candles_are_classified_by_their_own_day():
    """Two days of candles must not be read against one day's windows.

    ``range=2d`` is what still returns candles, and it brings two session days.
    Walking them against ``currentTradingPeriod`` (today only) filed yesterday's
    regular prints as today's pre-market, which is the wrong session entirely.
    """
    from tapebasis.services.extended_hours_service import (
        _shape_extended_hours,
    )

    periods = {
        "pre": [
            [{"start": 1794301200, "end": 1794321000}],
            [{"start": 1794387600, "end": 1794407400}],
        ],
        "regular": [
            [{"start": 1794321000, "end": 1794344400}],
            [{"start": 1794407400, "end": 1794430800}],
        ],
        "post": [
            [{"start": 1794344400, "end": 1794358800}],
            [{"start": 1794430800, "end": 1794445200}],
        ],
    }
    payload = _yahoo_chart(
        candles=[
            (1794310000, 340.0),  # yesterday pre-market
            (1794330000, 346.0),  # yesterday regular
            (1794350000, 347.5),  # yesterday post-market
            (1794395000, 345.89),  # today pre-market (the latest print)
        ],
        periods=periods,
    )
    shaped = _shape_extended_hours("AAPL", payload)

    assert shaped["pre_market"]["price"] == pytest.approx(345.89)
    # The regular block keeps the consolidated tape, not yesterday's last candle.
    assert shaped["regular"]["price"] == pytest.approx(348.51)
    # The post block is yesterday's after-hours print, which is the most recent
    # print in that session: the tool reports "no after-hours print yet" by
    # leaving the block null, not by hiding an older one that exists.
    assert shaped["post_market"]["price"] == pytest.approx(347.5)
    assert shaped["post_market"]["as_of_utc"].startswith("2026-11-10")


def test_a_post_window_past_midnight_is_not_tomorrows_pre_market():
    """The post session ends at 01:00 UTC, after the day has rolled.

    A candle at 00:30 UTC belongs to the previous session's after-hours, and
    filing it under the next day's pre-market would report a print that has not
    happened yet.
    """
    from tapebasis.services.extended_hours_service import (
        _shape_extended_hours,
    )

    periods = {
        "pre": [[{"start": 1794301200, "end": 1794321000}]],
        "regular": [[{"start": 1794321000, "end": 1794344400}]],
        "post": [[{"start": 1794344400, "end": 1794370200}]],
    }
    payload = _yahoo_chart(
        candles=[(1794365000, 349.25)],  # 00:03 UTC, inside yesterday's post
        periods=periods,
    )
    shaped = _shape_extended_hours("AAPL", payload)

    assert shaped["post_market"]["price"] == pytest.approx(349.25)
    assert shaped["pre_market"] is None


def test_a_payload_without_a_candle_array_stays_an_error_not_a_crash():
    """A shape change is reported as NO_DATA, never as an exception."""
    from tapebasis.services.extended_hours_service import (
        _shape_extended_hours,
    )

    shaped = _shape_extended_hours("AAPL", _yahoo_chart(candles=[]))
    # An empty candle list is a real (if empty) answer, not a shape error.
    assert "error" not in shaped

    shaped = _shape_extended_hours("AAPL", {"chart": {"result": [{"meta": {}}]}})
    assert "timestamp" in shaped["error"]
