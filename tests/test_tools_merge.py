"""Hermetic end-to-end tests of the multi-source tools with faked providers.

These assert the *contract* the server promises: multi-source (``ALL``) when
every provider asked answers, single-source (explicitly labelled) when only one
does, ``NONE`` when none do, one price per field, and drift warnings propagated
into ordinary tool responses. TradingView access is disabled, network-free and
never counted as an attempted provider. Independent news labels stay exact.
"""
from __future__ import annotations

from types import SimpleNamespace

from tapebasis import tv_access as _unpatched_tv_access

_DISABLED_TV_ACCESS = {
    "analyst_forecasts": _unpatched_tv_access.analyst_forecasts,
    "live_session_quotes": _unpatched_tv_access.live_session_quotes,
}

import time

import pytest

from tapebasis import news, tools_finviz, tools_market
from tapebasis.symbols import Resolution


def _resolved(provider: str, symbol: str | None, *, query: str = "AAPL") -> Resolution:
    """A synthetic resolution so no test ever touches a symbol-search endpoint."""
    return Resolution(
        query=query,
        provider=provider,
        symbol=symbol,
        method="explicit" if symbol else "none",
        confidence=1.0 if symbol else 0.0,
        note="" if symbol else f"{provider} does not carry {query}",
    )


@pytest.fixture
def fake_providers(monkeypatch, fv_quote, yh_quote, sa_quote):
    """Patch independent access layers and forbid every retired TV entry point.

    ``None`` for Bloomberg, StockAnalysis or Investing means that instrument is
    outside that provider's scope in this fixture. Set a payload to request it;
    an exception still represents a real requested-provider failure. The TV call
    log is intentionally separate from provider state because TV is never a leg.
    """
    from tapebasis import (
        bb_access, fv_access, investing_access, sa_access, tv_access, yh_access,
    )
    from tapebasis.investing_access import instrument_identity

    state = {
        "fv": fv_quote,
        "fv_rows": [
            {
                "ticker": fv_quote["ticker"],
                "price": fv_quote["last_close"]["price"],
                "change": fv_quote["last_close"]["change_percent"],
                "prevClose": fv_quote["snapshot_numeric"]["Prev Close"],
                "volume": fv_quote["snapshot_numeric"]["Volume"],
                "last_update": "2026-11-03T20:59:00+00:00",
            }
        ],
        "yh": yh_quote,
        "bb": None,
        "sa": None,
        "iw": None,
        "tradingview_calls": [],
    }

    async def refuse_tradingview(*args, **kwargs):
        state["tradingview_calls"].append((args, kwargs))
        raise AssertionError("TradingView access was attempted by a market tool")

    for name in (
        "quote", "quotes", "history", "history_candles", "stock_screen",
        "technical_analysis", "news", "index_snapshot", "market_snapshot",
        "earnings", "analyst_forecasts", "live_session_quotes",
    ):
        monkeypatch.setattr(tv_access, name, refuse_tradingview)

    async def fv_quote_call(symbol):
        if isinstance(state["fv"], Exception):
            raise state["fv"]
        return state["fv"]

    async def fv_screener_rows(symbols, **kwargs):
        """Return native Finviz rows for one independent batch quote scenario."""
        if isinstance(state["fv_rows"], Exception):
            raise state["fv_rows"]
        tickers = set(symbols)
        return [
            row for row in state["fv_rows"]
            if str(row.get("ticker") or "").upper() in tickers
        ]

    async def yh_quote_call(symbol):
        if isinstance(state["yh"], Exception):
            raise state["yh"]
        return state["yh"]

    async def sa_quote_call(symbol):
        if isinstance(state["sa"], Exception):
            raise state["sa"]
        return state["sa"]

    async def bb_quote_call(symbol):
        if isinstance(state["bb"], Exception):
            raise state["bb"]
        return state["bb"], f"https://www.bloomberg.com/quote/{symbol}"

    async def iw_quote_call(resolution):
        """Return the fake Investing reading for its resolved listing."""
        if isinstance(state["iw"], Exception):
            raise state["iw"]
        return state["iw"], "https://www.investing.com/equities/apple-computer-inc"

    async def fake_resolve(query, provider, **kwargs):
        """Resolve only supported identities; disabled TV resolution does no I/O."""
        if provider == "TRADINGVIEW":
            return Resolution(
                query=query,
                provider=provider,
                asset_class="disabled",
                method="none",
                note=(
                    "TradingView symbol search is disabled by policy; "
                    "no request was made"
                ),
            )
        if provider == "INVESTING":
            if state["iw"] is None:
                return _resolved(provider, None, query=query)
            return Resolution(
                query=query, provider=provider, symbol="6408", venue="NASDAQ",
                asset_class="stock", method="search", confidence=1.0,
                native=instrument_identity({
                    "id": 6408, "symbol": "AAPL", "exchange_short_name": "NASDAQ",
                    "currency_code": "USD", "client_type": "stock", "type": "equities",
                    "link": "/equities/apple-computer-inc",
                }),
            )
        symbol = {"FINVIZ": "AAPL", "YAHOO": "AAPL"}.get(provider)
        return _resolved(provider, symbol, query=query)

    monkeypatch.setattr(fv_access, "quote", fv_quote_call)
    monkeypatch.setattr(fv_access, "screener_rows", fv_screener_rows)
    monkeypatch.setattr(yh_access, "quote", yh_quote_call)
    monkeypatch.setattr(sa_access, "quote", sa_quote_call)
    monkeypatch.setattr(bb_access, "quote", bb_quote_call)
    monkeypatch.setattr(investing_access, "quote_with_resolution", iw_quote_call)
    monkeypatch.setattr(tools_market, "resolve", fake_resolve)
    monkeypatch.setattr(
        tools_market,
        "resolve_sa",
        lambda query, **kwargs: _resolved(
            "SA", None if state["sa"] is None else "aapl", query=query,
        ),
    )
    monkeypatch.setattr(
        tools_market,
        "_bloomberg_resolution",
        lambda query: _resolved(
            "BLOOMBERG", None if state["bb"] is None else "AAPL:US", query=query,
        ),
    )
    return state


@pytest.fixture(autouse=True)
def _freeze_quote_observation_date(monkeypatch):
    """Keep the fixed November observations in their intended session."""
    from datetime import datetime, timezone

    class FrozenDateTime(datetime):
        """Freeze the observation clock without removing datetime conversions."""
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 3, 21, 5, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(tools_market, "datetime", FrozenDateTime)


def _bloomberg_quote(*, price=331.9, print_time="2026-11-03T21:00:01+00:00"):
    """Bloomberg's shaped quote, as ``bb_access.shape_quote`` would return it."""
    return {
        "symbol": "AAPL:US",
        "requested": "AAPL",
        "name": "APPLE INC",
        "price": price,
        "change_percent": -1.9,
        "previous_close": 338.32,
        "currency": "USD",
        "exchange": "NASDAQ GS",
        "day_range": [330.5, 338.0],
        "week_52_range": [243.42, 351.73],
        "volume": 63160515.0,
        "pe_ratio": 36.5,
        "eps": 8.98,
        "market_status": "ACTV",
        "is_open": False,
        "is_after_hours": True,
        "is_exchange_delayed": True,
        "exchange_delay": "15 Minutes",
        "trading_date": "2026-11-03",
        "trading_day_close": "2026-11-03T21:00:00.000Z",
        "print_time": print_time,
        "print_time_source": "priceMovements1Day[-1].dateTime",
        "print_time_missing_reason": None,
        "provider_last_update": "2026-11-04T01:00:00.000Z",
    }


@pytest.mark.asyncio
async def test_quote_all_when_every_provider_answers(fake_providers):
    result = await tools_market.stock_quote("AAPL")
    assert result["data_provider"] == "ALL"
    assert result["verification"] == "MULTI_SOURCE"
    assert result["providers_answered"] == ["FINVIZ", "YAHOO"]
    assert result["errors"] == []
    assert all(e["code"] == "NO_DATA" for e in result["errors"])
    assert result["resolutions"]["TRADINGVIEW"]["symbol"] is None
    assert result["resolutions"]["TRADINGVIEW"]["method"] == "none"
    assert fake_providers["tradingview_calls"] == []
    fields = {row["field"]: row["match"] for row in result["comparisons"]}
    assert fields["price"] is True
    assert result["data"]["price"] == pytest.approx(331.9)


@pytest.mark.asyncio
async def test_quote_keeps_independent_analyst_scopes_without_tradingview(
    fake_providers,
):
    """Finviz counts stay distinct; disabled populations stay explicitly null."""
    result = await tools_market.stock_quote("AAPL")
    blocks = result["analyst_targets"]
    assert set(blocks) == {"FINVIZ"}
    assert "TRADINGVIEW" not in result["sources"]
    assert result["data_provider"] == "ALL"
    assert result["errors"] == []

    finviz = blocks["FINVIZ"]
    assert finviz["rating_firm_count"] == 16
    assert finviz["rating_action_count"] == 20
    assert finviz["rating_distribution"]["buy"] == 7
    assert finviz["rating_distribution"]["hold"] == 12
    assert finviz["rating_distribution"]["sell"] == 0
    assert finviz["rating_distribution"]["unclassified"] == 1
    assert sum(finviz["rating_distribution"].values()) == 20
    assert finviz["rating_distribution_method"] == "visible_rating_rows_final_labels"
    assert finviz["includes_previous_ratings"] is True
    assert finviz["ratings"][0]["firm"] == "China Renaissance"
    comparison = next(
        row for row in result["comparisons"]
        if row["field"] == "price_target_average"
    )
    assert comparison["values"] == {"FINVIZ": 348.52}
    assert comparison["match"] is None
    assert result["data"]["price_target_average"] == 348.52
    assert result["fields"]["price_target_average"]["supplied"] == ["FINVIZ"]

    # Retired compatibility fields never invent scanner observations or borrow
    # Finviz's differently scoped visible-rating population.
    for key in (
        "tradingview_price_target_estimate_count",
        "tradingview_rating_analyst_count",
        "tradingview_rating_buy_count",
        "tradingview_rating_hold_count",
        "tradingview_rating_sell_count",
        "tradingview_rating_summary",
    ):
        assert result["data"][key] is None
        assert key not in result["fields"]
    assert result["data"]["finviz_rating_firm_count"] == 16
    assert result["data"]["finviz_rating_action_count"] == 20
    assert result["data"]["finviz_rating_buy_count"] == 7
    assert result["data"]["finviz_rating_hold_count"] == 12
    assert result["data"]["finviz_rating_sell_count"] == 0
    finviz_summary = result["data"]["finviz_rating_summary"]
    assert finviz_summary["total"] == 20
    assert finviz_summary["population"] == "visible_rating_rows_final_labels"
    assert sum(finviz_summary["distribution"].values()) == finviz_summary["total"]
    assert finviz_summary["label_counts"]["Overweight"] == 3
    assert sum(finviz_summary["label_counts"].values()) == finviz_summary["total"]
    assert finviz_summary["unlabeled_row_count"] == 0
    for key in (
        "finviz_rating_summary",
        "finviz_rating_buy_count",
        "finviz_rating_hold_count",
        "finviz_rating_sell_count",
    ):
        assert result["fields"][key]["source"] == "FINVIZ"
    assert result["fields"]["finviz_rating_firm_count"]["supplied"] == ["FINVIZ"]


@pytest.mark.asyncio
async def test_quote_keyless_equibles_never_joins_scope_or_coverage(
    fake_providers, monkeypatch
):
    """An unconfigured licensed provider cannot alter quote coverage."""
    from tapebasis import equibles_reconcile

    monkeypatch.delenv("TAPEBASIS_EQUIBLES_API_KEY", raising=False)

    async def refuse(*_args, **_kwargs):
        raise AssertionError("stock_quote must never ask Equibles for a price")

    monkeypatch.setattr(equibles_reconcile, "fetch_analyst_observations", refuse)
    monkeypatch.setattr(equibles_reconcile, "fetch_short_interest_observations", refuse)
    result = await tools_market.stock_quote("AAPL")
    assert result["providers_answered"] == ["FINVIZ", "YAHOO"]
    assert result["data_provider"] == "ALL"
    assert "EQUIBLES" not in result["sources"]
    assert all(error["provider"] != "EQUIBLES" for error in result["errors"])
    assert not any("EQUIBLES" in row.get("values", {}) for row in result["comparisons"])
    assert "EQUIBLES" not in result["provider_calls"]["not_attempted"]
    assert result["provider_calls"]["not_attempted"] == ["TRADINGVIEW"]


@pytest.mark.asyncio
async def test_disabled_forecast_page_is_never_asked(fake_providers):
    """No forecast capability can affect quote errors or Finviz's population."""
    result = await tools_market.stock_quote("AAPL")
    assert result["data"]["price"] == 331.9
    assert result["data_provider"] == "ALL"
    assert result["errors"] == []
    assert result["analyst_targets"]["FINVIZ"]["rating_firm_count"] == 16
    assert result["data"]["tradingview_price_target_estimate_count"] is None
    assert all(error["provider"] != "TRADINGVIEW" for error in result["errors"])
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_requested_empty_legs_make_independent_coverage_partial(fake_providers):
    """Requested empty reads are failures; disabled TV is not in the ask set."""
    from tapebasis.providers_state import NoDataError

    fake_providers["sa"] = NoDataError("SA", "StockAnalysis returned no quote")
    fake_providers["bb"] = NoDataError("BLOOMBERG", "Bloomberg returned no quote")
    result = await tools_market.stock_quote("AAPL")
    assert result["data_provider"] == "PARTIAL"
    assert result["verification"] == "MULTI_SOURCE"
    assert result["providers_answered"] == ["FINVIZ", "YAHOO"]
    assert [e["provider"] for e in result["errors"]] == ["SA", "BLOOMBERG"]
    assert all(e["code"] == "NO_DATA" for e in result["errors"])
    assert all(e["provider"] != "TRADINGVIEW" for e in result["errors"])
    assert "PARTIAL" in result["notice"]


@pytest.mark.asyncio
async def test_quote_keeps_finviz_single_source_when_yahoo_fails(fake_providers):
    """A yielded Finviz read remains honest when its only peer fails."""
    fake_providers["yh"] = RuntimeError("yahoo outage")
    result = await tools_market.stock_quote("AAPL")
    assert result["data_provider"] == "FINVIZ"
    assert result["verification"] == "SINGLE_SOURCE"
    assert "single-source" in result["notice"].lower()
    assert {e["provider"] for e in result["errors"]} == {"YAHOO"}
    assert result["data"]["price"] == pytest.approx(331.9)


@pytest.mark.asyncio
async def test_quote_can_label_yahoo_as_the_only_source(fake_providers):
    fake_providers["fv"] = RuntimeError("finviz outage")
    result = await tools_market.stock_quote("AAPL")
    assert result["data_provider"] == "YAHOO"
    assert result["verification"] == "SINGLE_SOURCE"
    assert result["data"]["price"] == pytest.approx(331.9)


@pytest.mark.asyncio
async def test_quote_none_when_every_provider_fails(fake_providers):
    for key in ("fv", "yh"):
        fake_providers[key] = RuntimeError("down")
    result = await tools_market.stock_quote("AAPL")
    assert result["data_provider"] == "NONE"
    assert result["verification"] == "UNAVAILABLE"
    assert result["data"] == {}
    assert {e["provider"] for e in result["errors"]} == {"FINVIZ", "YAHOO"}
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_quote_reports_no_data_after_resolution(fake_providers):
    from tapebasis.providers_state import NoDataError

    for key in ("fv", "yh"):
        fake_providers[key] = NoDataError(
            {"fv": "FINVIZ", "yh": "YAHOO"}[key],
            "resolved symbol has empty payload",
        )
    fake_providers["bb"] = _bloomberg_quote()

    result = await tools_market.stock_quote("AAPL")

    assert result["data_provider"] == "BLOOMBERG"
    errors = {e["provider"]: e for e in result["errors"]}
    for provider in ("FINVIZ", "YAHOO"):
        assert errors[provider]["code"] == "NO_DATA"
        assert "empty payload" in errors[provider]["message"]


@pytest.mark.asyncio
async def test_quote_flags_a_real_mismatch_instead_of_hiding_it(fake_providers):
    fake_providers["fv"]["last_close"]["price"] = 300.0
    result = await tools_market.stock_quote("AAPL")
    assert result["data_provider"] == "ALL"
    price_row = next(r for r in result["comparisons"] if r["field"] == "price")
    assert price_row["match"] is False  # ...but they do not agree
    assert "disagree" in result["notice"]
    assert any("disagree" in warning for warning in result["warnings"])


@pytest.mark.asyncio
async def test_symbol_finviz_does_not_carry_is_not_an_error(
    fake_providers, monkeypatch, yh_quote
):
    """Yahoo alone answers; disabled TV and out-of-scope Finviz add no errors."""
    from tapebasis import yh_access

    async def yh_quote_call(symbol):
        return {**yh_quote, "price": 4046.42}

    async def fake_resolve(query, provider, **kwargs):
        if provider == "TRADINGVIEW":
            return Resolution(
                query=query,
                provider=provider,
                asset_class="disabled",
                method="none",
                note="TradingView symbol search is disabled by policy; no request was made",
            )
        symbol = {"YAHOO": "XAUUSD=X"}.get(provider)
        return _resolved(provider, symbol, query=query)

    monkeypatch.setattr(tools_market, "resolve", fake_resolve)
    monkeypatch.setattr(yh_access, "quote", yh_quote_call)
    monkeypatch.setattr(
        tools_market,
        "_bloomberg_resolution",
        lambda query: _resolved("BLOOMBERG", None, query=query),
    )
    monkeypatch.setattr(
        tools_market,
        "resolve_sa",
        lambda query, **kwargs: _resolved("SA", None, query=query),
    )
    result = await tools_market.stock_quote("XAUUSD")
    assert result["data_provider"] == "YAHOO"
    assert result["verification"] == "SINGLE_SOURCE"
    assert result["errors"] == []
    assert result["providers_answered"] == ["YAHOO"]
    assert result["data"]["price"] == pytest.approx(4046.42)
    assert result["resolutions"]["FINVIZ"]["symbol"] is None
    assert result["resolutions"]["TRADINGVIEW"]["symbol"] is None
    assert result["resolutions"]["TRADINGVIEW"]["asset_class"] == "disabled"
    assert result["resolutions"]["YAHOO"]["symbol"] == "XAUUSD=X"


@pytest.mark.asyncio
async def test_bloomberg_only_spot_gold_is_served_without_other_identities(
    fake_providers, monkeypatch,
):
    """A verified Bloomberg identity admits a quote without a Yahoo substitute."""
    for key in ("fv", "yh", "iw"):
        fake_providers[key] = None
    fake_providers["bb"] = {
        **_bloomberg_quote(price=2640.12),
        "symbol": "XAUUSD:CUR", "requested": "XAUUSD", "name": "GOLD SPOT",
        "currency": "USD", "exchange": "XAU",
    }
    monkeypatch.setattr(
        tools_market, "_bloomberg_resolution",
        lambda query: _resolved("BLOOMBERG", "XAUUSD:CUR", query=query),
    )
    original_resolve = tools_market.resolve

    async def resolve_spot_gold(query, provider):
        if provider in {"FINVIZ", "YAHOO"}:
            return _resolved(provider, None, query=query)
        return await original_resolve(query, provider)

    monkeypatch.setattr(tools_market, "resolve", resolve_spot_gold)
    result = await tools_market.stock_quote("XAUUSD")

    assert result["data_provider"] == "BLOOMBERG"
    assert result["providers_answered"] == ["BLOOMBERG"]
    assert result["data"]["price"] == pytest.approx(2640.12)
    assert result["errors"] == []
    assert result["resolutions"]["YAHOO"]["symbol"] is None
    assert result["sources"]["BLOOMBERG"] == (
        "https://www.bloomberg.com/quote/XAUUSD:CUR"
    )
    assert result["sources"]["YAHOO"] == "not carried by Yahoo Finance"
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_bloomberg_only_failure_retains_requested_provider(fake_providers, monkeypatch):
    """A failed Bloomberg-only request returns an explained error, never INVALID_TICKER."""
    from tapebasis.providers_state import ProviderError

    for key in ("fv", "yh", "iw"):
        fake_providers[key] = None
    fake_providers["bb"] = ProviderError("BLOOMBERG", "upstream unavailable", code="NO_DATA")
    monkeypatch.setattr(
        tools_market, "_bloomberg_resolution",
        lambda query: _resolved("BLOOMBERG", "XAUUSD:CUR", query=query),
    )
    original_resolve = tools_market.resolve

    async def resolve_spot_gold(query, provider):
        if provider in {"FINVIZ", "YAHOO"}:
            return _resolved(provider, None, query=query)
        return await original_resolve(query, provider)

    monkeypatch.setattr(tools_market, "resolve", resolve_spot_gold)
    result = await tools_market.stock_quote("XAUUSD")

    assert result["data_provider"] == "NONE"
    assert result["providers_answered"] == []
    assert result["errors"] == [{
        "provider": "BLOOMBERG", "code": "NO_DATA", "message": "upstream unavailable",
    }]
    assert result["provider_calls"] == {
        "asked": ["BLOOMBERG"], "answered": [], "did_not_answer": ["BLOOMBERG"],
        "not_attempted": ["TRADINGVIEW"],
        "coverage": "NONE",
    }


@pytest.mark.asyncio
async def test_finviz_only_tool_is_explicitly_single_source(monkeypatch):
    from tapebasis import fv_access

    async def fake_why(symbol):
        return {"ticker": "AAPL", "headline": "AAPL rises on product news"}

    monkeypatch.setattr(fv_access, "why_moving", fake_why)
    result = await tools_finviz.stock_why_moving("AAPL")
    assert result["data_provider"] == "FINVIZ"
    assert result["verification"] == "SINGLE_SOURCE"
    assert "single-source" in result["notice"].lower()
    assert result["data"]["headline"].startswith("AAPL rises")


@pytest.mark.asyncio
async def test_finviz_only_tool_reports_none_on_failure(monkeypatch):
    from tapebasis import fv_access
    from tapebasis.providers_state import ProviderError

    async def broken(symbol):
        raise ProviderError("FINVIZ", "upstream blocked", code="UPSTREAM_BLOCKED")

    async def fake_news(symbol, **kwargs):
        return {"block": {
            "items": [], "count": 0, "limit": 10, "unique_stories": 0,
            "errors": [], "data_provider": "YAHOO", "providers_answered": ["YAHOO"],
            "endpoints": {"YAHOO": "Yahoo news"},
            "shortfall_reason": "available feeds supplied no stories; no filler",
        }}

    monkeypatch.setattr(news, "fetch_news", fake_news)
    monkeypatch.setattr(fv_access, "why_moving", broken)
    result = await tools_finviz.stock_why_moving("AAPL")
    assert result["data_provider"] == "NONE"
    assert result["errors"][0]["code"] == "UPSTREAM_BLOCKED"
    assert result["data"] is None
    assert result["news"]["data_provider"] == "YAHOO"


@pytest.mark.asyncio
async def test_drift_warning_reaches_normal_tool_responses(fake_providers, _isolate_health_state):
    from tapebasis import health

    _isolate_health_state.results = {
        "p": health.ProbeResult(
            id="p",
            provider="YAHOO",
            description="chart API",
            url="https://query1.finance.yahoo.com",
            status=health.STATUS_DRIFT,
            message="payload shape changed",
        )
    }
    result = await tools_market.stock_quote("AAPL")
    assert result["degraded"] is True
    assert any("DRIFT" in warning for warning in result["warnings"])
    assert "WARNING" in result["notice"]

    _isolate_health_state.results = {
        "p": health.ProbeResult(
            id="p",
            provider="TRADINGVIEW",
            description="retired scanner",
            url="https://disabled.invalid",
            status=health.STATUS_DRIFT,
            message="retired endpoint must not affect independent responses",
        )
    }
    independent = await tools_market.stock_quote("AAPL")
    assert independent["degraded"] is False
    assert not any("DRIFT" in warning for warning in independent["warnings"])


# ── one price, freshest print ────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_quote_returns_a_single_price_and_explains_which(fake_providers):
    """One price, and the reason it is that one, in the notice."""
    result = await tools_market.stock_quote("AAPL")
    assert isinstance(result["data"]["price"], (int, float))
    # Yahoo prints at the close instant; Finviz renders 3:59 PM, one minute
    # earlier, so the newest independent print wins without a retired tie-break.
    assert result["freshness"]["chosen"] == "YAHOO"
    assert result["freshness"]["decision"] == "newest"
    assert result["freshness"]["finviz"] == "2026-11-03T20:59:00+00:00"
    assert "printed more recently" in result["notice"]


@pytest.mark.asyncio
async def test_quote_prefers_the_provider_that_printed_last(fake_providers):
    """Freshness, not provider identity, decides."""
    fake_providers["fv"]["last_close"]["date"] = "Nov 03 • 4:30 PM ET"
    fake_providers["yh"]["market_time"] = "2026-11-03T20:30:00+00:00"
    result = await tools_market.stock_quote("AAPL")
    assert result["freshness"]["chosen"] == "FINVIZ"
    assert result["freshness"]["decision"] == "newest"
    assert "printed more recently" in result["notice"]

    fake_providers["fv"]["last_close"]["date"] = "Nov 03 • 3:00 PM ET"
    result = await tools_market.stock_quote("AAPL")
    assert result["freshness"]["chosen"] == "YAHOO"


@pytest.mark.asyncio
async def test_every_value_survives_in_comparisons_after_selection(fake_providers):
    """Selecting one value must not discard the audit trail."""
    fake_providers["fv"]["last_close"]["price"] = 340.0
    result = await tools_market.stock_quote("AAPL")
    row = next(c for c in result["comparisons"] if c["field"] == "price")
    assert "TRADINGVIEW" not in row["values"]
    assert row["values"]["FINVIZ"] == pytest.approx(340.0)
    assert row["values"]["YAHOO"] == pytest.approx(331.9)
    assert row["match"] is False
    assert row["chosen"] == "YAHOO"
    assert "Providers disagree on: price" in result["warnings"]


# ── Bloomberg as a reconciliation leg ───────────────────────────────────────


@pytest.mark.asyncio
async def test_quote_counts_bloomberg_when_it_answers(fake_providers):
    """Bloomberg joins coverage and comparisons without TradingView."""
    fake_providers["bb"] = _bloomberg_quote()
    result = await tools_market.stock_quote("AAPL")
    assert result["data_provider"] == "ALL"
    assert result["providers_answered"] == ["FINVIZ", "YAHOO", "BLOOMBERG"]
    assert result["errors"] == []
    price_row = next(c for c in result["comparisons"] if c["field"] == "price")
    assert price_row["values"]["BLOOMBERG"] == pytest.approx(331.9)
    # The delay travels with the payload, not only inside the comparison block.
    assert result["data"]["exchange_delay"] == "15 Minutes"
    assert result["data"]["print_time"] == "2026-11-03T21:00:01+00:00"


@pytest.mark.asyncio
async def test_quote_reports_a_delayed_bloomberg_print_as_not_comparable(fake_providers):
    """15 minutes behind is a different observation, never a disagreement."""
    fake_providers["bb"] = _bloomberg_quote(print_time="2026-11-03T20:30:00+00:00")
    result = await tools_market.stock_quote("AAPL")
    price_row = next(c for c in result["comparisons"] if c["field"] == "price")
    pairs = {tuple(p["between"]): p for p in price_row["pairs"]}
    for other in ("FINVIZ", "YAHOO"):
        pair = pairs[(other, "BLOOMBERG")]
        assert pair["match"] is None
        assert "exchange-delayed" in pair["not_comparable"]
    # The delayed reading is still visible, and it did not become a conflict.
    assert price_row["values"]["BLOOMBERG"] == pytest.approx(331.9)
    assert "disagree" not in result["notice"]


@pytest.mark.asyncio
async def test_bloomberg_never_wins_the_freshness_tie_break(fake_providers):
    """On a tied instant the live feed is shown, not the delayed page."""
    fake_providers["bb"] = _bloomberg_quote()
    result = await tools_market.stock_quote("AAPL")
    assert result["freshness"]["chosen"] != "BLOOMBERG"


@pytest.mark.asyncio
async def test_bloomberg_failure_is_an_error_not_a_lost_response(
    fake_providers, monkeypatch, _no_bloomberg_network
):
    """A real access-layer refusal stays visible beside successful quote legs.

    Bloomberg was asked and failed, so the response is PARTIAL. Its typed 403
    refusal must not be flattened to NO_DATA or hide the other readings.
    """
    from tapebasis import bb_access
    from tapebasis.providers_state import ProviderError

    class BlockedResponse:
        """Minimal upstream refusal for the access-layer surfacing path."""
        status_code = 403
        text = "robot wall"

    class BlockedSession:
        """Serve only a local refusal, never a live page."""
        async def get(self, url):
            """Return the refused response for the expected quote URL."""
            assert url.endswith("/quote/NVDA:US")
            return BlockedResponse()

    async def immediate(_provider, function, *args, **kwargs):
        """Run the supplied local fake without sleeping on provider pacing."""
        return await function()

    real_fetch = _no_bloomberg_network
    real_paced = bb_access.limiter("BLOOMBERG")
    paced = SimpleNamespace(
        cache_get=lambda _key, _ttl: None,
        require_open=lambda: None,
        note_rate_limited=lambda: None,
    )
    monkeypatch.setattr(bb_access, "_session", lambda: BlockedSession())
    monkeypatch.setattr(bb_access, "limiter", lambda _provider: paced)
    monkeypatch.setattr(bb_access, "call", immediate)
    with pytest.raises(ProviderError) as blocked:
        await real_fetch("/quote/NVDA:US", "test:NVDA:US")
    assert blocked.value.code == "UPSTREAM_BLOCKED"
    assert "403" in blocked.value.message
    fake_providers["bb"] = blocked.value
    result = await tools_market.stock_quote("AAPL")
    assert result["data_provider"] == "PARTIAL"
    assert result["providers_answered"] == ["FINVIZ", "YAHOO"]
    assert [e["provider"] for e in result["errors"]] == ["BLOOMBERG"]
    error = next(e for e in result["errors"] if e["provider"] == "BLOOMBERG")
    assert error["code"] == "UPSTREAM_BLOCKED"
    assert "403" in error["message"]
    assert result["data"]["price"] == pytest.approx(331.9)


@pytest.mark.asyncio
async def test_prices_ask_bloomberg_and_keep_the_delay_visible(fake_providers):
    fake_providers["bb"] = _bloomberg_quote()

    result = await tools_market.stock_prices("AAPL")
    row = result["data"][0]
    assert row["data_provider"] == "ALL"
    assert row["providers_answered"] == ["FINVIZ", "YAHOO", "BLOOMBERG"]
    assert row["asked"] == ["FINVIZ", "YAHOO", "BLOOMBERG"]
    assert row["exchange_delay"] == "15 Minutes"
    assert row["comparisons"]["price"]["values"]["BLOOMBERG"] == pytest.approx(331.9)
    assert "TRADINGVIEW" not in result["sources"]
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_prices_expose_symbol_errors_and_keep_other_rows(
    fake_providers, monkeypatch
):
    """Yahoo failures stay attached to their symbols without retired-TV noise."""
    from tapebasis import yh_access
    from tapebasis.providers_state import NoDataError, ProviderError

    async def fake_resolve(query, provider, **kwargs):
        symbol = query if provider in {"FINVIZ", "YAHOO"} else None
        return _resolved(provider, symbol, query=query)

    fake_providers["fv_rows"] = [
        {"ticker": "AAPL", "price": 100.0, "change": 1.0,
         "last_update": "2026-11-03T21:00:00+00:00"},
        {"ticker": "MSFT", "price": 200.0, "change": 1.0,
         "last_update": "2026-11-03T21:00:00+00:00"},
    ]

    async def yh_quote(symbol):
        if symbol == "MSFT":
            raise NoDataError("YAHOO", "chart for MSFT is empty")
        if symbol == "IBM":
            raise ProviderError("YAHOO", "IBM transport failed", code="UPSTREAM_ERROR")
        return {
            "price": 100.0, "change_pct": 1.0,
            "market_time": "2026-11-03T21:00:00+00:00",
        }

    monkeypatch.setattr(tools_market, "resolve", fake_resolve)
    monkeypatch.setattr(yh_access, "quote", yh_quote)

    result = await tools_market.stock_prices("AAPL,MSFT,IBM")
    msft, ibm = result["data"][1], result["data"][2]

    assert msft["misses"]["YAHOO"] == "chart for MSFT is empty"
    assert msft["errors"][0]["code"] == "NO_DATA"
    assert msft["errors"][0]["symbol"] == "MSFT"
    assert msft["data_provider"] == "FINVIZ"

    assert "TRADINGVIEW" not in ibm["asked"]
    assert all(error["provider"] != "TRADINGVIEW" for error in ibm["errors"])
    errors_by_provider = {error["provider"]: error for error in ibm["errors"]}
    assert errors_by_provider["YAHOO"]["code"] == "UPSTREAM_ERROR"
    assert errors_by_provider["YAHOO"]["symbol"] == "IBM"
    assert ibm["misses"]["YAHOO"] == "IBM transport failed"
    assert ibm["misses"]["FINVIZ"] == "no Finviz row returned for IBM"
    assert ibm["providers_answered"] == []
    assert "YAHOO" in [error["provider"] for error in result["errors"]]
    assert any(error["symbol"] == "IBM" for error in result["errors"])
    assert result["data_provider"] == "PARTIAL"
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_prices_state_the_source_of_every_field(fake_providers):
    """Coverage and per-field provenance both name only active providers."""
    result = await tools_market.stock_prices("AAPL")
    row = result["data"][0]
    fields = row["fields"]

    assert row["data_provider"] == "ALL"
    assert row["asked"] == ["FINVIZ", "YAHOO"]
    assert row["providers_answered"] == ["FINVIZ", "YAHOO"]
    supplied = {"FINVIZ", "YAHOO"}
    assert set(fields["price"]["supplied"]) == supplied
    assert set(fields["price"]["compared"]) == supplied
    assert all("TRADINGVIEW" not in item["values"] for item in row["comparisons"].values())
    assert fields["price"]["agreement"] is True
    assert fields["price"]["source"] == row["price_source"] == "YAHOO"
    # Compared coverage is separate from fields this tool reports but never
    # judges. Previous close and volume must retain their exact native suppliers.
    for name in ("previous_close", "volume"):
        assert fields[name]["source"] in fields[name]["supplied"]
        assert fields[name]["compared"] == []
        assert fields[name]["agreement"] is None
    assert fields["previous_close"]["supplied"] == ["FINVIZ", "YAHOO"]
    assert fields["volume"]["supplied"] == ["FINVIZ", "YAHOO"]
    assert set(fields) == {"price", "change_percent", "previous_close", "volume"}
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_prices_fill_an_uncontested_field_from_a_provider_that_has_it(
    fake_providers,
):
    """An older Finviz reading supplies volume omitted by Yahoo's winner."""
    fake_providers["yh"].pop("volume")

    row = (await tools_market.stock_prices("AAPL"))["data"][0]
    assert row["price_source"] == "YAHOO"
    assert row["previous_close"] == pytest.approx(338.32)
    # Yahoo printed at21:00:01 and Finviz at 20:59:00, so the newer print
    # supplies the shared previous close rather than default display order.
    assert row["fields"]["previous_close"]["source"] == "YAHOO"
    assert row["volume"] == 63160515
    assert row["fields"]["volume"]["source"] == "FINVIZ"
    assert row["fields"]["volume"]["supplied"] == ["FINVIZ"]
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_prices_fill_ignores_a_provider_with_no_print_time(fake_providers):
    """Undated Finviz data cannot outrank Yahoo's dated usable print."""
    fake_providers["fv_rows"][0].pop("last_update")

    row = (await tools_market.stock_prices("AAPL"))["data"][0]
    assert row["price_source"] == "YAHOO"
    assert row["fields"]["previous_close"]["source"] == "YAHOO"
    assert row["fields"]["previous_close"]["source"] != "FINVIZ"
    assert row["fields"]["previous_close"]["supplied"] == ["FINVIZ", "YAHOO"]
    assert fake_providers["tradingview_calls"] == []


# ── StockAnalysis as the fifth leg ───────────────────────────────────────────


@pytest.mark.asyncio
async def test_quote_counts_stockanalysis_when_it_answers(fake_providers, monkeypatch):
    """StockAnalysis is a leg, not a side channel: it names itself in coverage."""
    fake_providers["sa"] = _stockanalysis_quote()
    monkeypatch.setattr(tools_market, "_bloomberg_resolution", lambda symbol: _resolved("BLOOMBERG", None))
    result = await tools_market.stock_quote("AAPL")
    assert result["data_provider"] == "ALL"
    assert result["providers_answered"] == ["FINVIZ", "YAHOO", "SA"]
    assert result["errors"] == []
    price_row = next(c for c in result["comparisons"] if c["field"] == "price")
    # StockAnalysis says ``session: post`` and puts the post-market print in
    # ``extended_hours``. That is the number it calls the price right now, so it
    # is what the comparison judges; the regular close it also keeps is a
    # different session's observation and comparing it would pit a stale print
    # against live ones.
    assert price_row["values"]["SA"] == pytest.approx(329.8)


@pytest.mark.asyncio
async def test_stockanalysis_disagreement_is_reported_like_any_other(fake_providers):
    """The fifth vote counts both ways: a divergent reading is a real conflict."""
    fake_providers["sa"] = _stockanalysis_quote(price=331.9 * 1.05)
    result = await tools_market.stock_quote("AAPL")
    price_row = next(c for c in result["comparisons"] if c["field"] == "price")
    assert price_row["match"] is False
    # The warning names every field that disagreed, so asserting the exact string
    # would break on an unrelated field joining the list.
    assert any(
        w.startswith("Providers disagree on:") and "price" in w
        for w in result["warnings"]
    )


@pytest.mark.asyncio
async def test_quote_carries_the_stockanalysis_extended_hours_block(fake_providers):
    fake_providers["sa"] = fake_providers["sa"] or _stockanalysis_quote()
    result = await tools_market.stock_quote("AAPL")
    extended = result["data"]["stockanalysis_extended_hours"]
    assert extended["session"] == "Post-market"
    assert extended["price"] == pytest.approx(329.8)


@pytest.mark.asyncio
async def test_prices_ask_stockanalysis_and_keep_its_row(fake_providers):
    fake_providers["sa"] = _stockanalysis_quote()

    result = await tools_market.stock_prices("AAPL")
    row = result["data"][0]
    assert row["asked"] == ["FINVIZ", "YAHOO", "SA"]
    assert row["providers_answered"] == ["FINVIZ", "YAHOO", "SA"]
    assert row["errors"] == []
    # StockAnalysis names its own session (``post``) and carries that session's
    # print in ``extended_hours``. The comparison has to judge the number the
    # provider calls the price right now, which is the post-market print, not
    # the regular close it also keeps. Serving the regular close here made this
    # provider look hours stale on every extended-hours request.
    assert row["comparisons"]["price"]["values"]["SA"] == pytest.approx(329.8)


@pytest.mark.asyncio
async def test_prices_use_the_session_print_and_keep_the_row_coherent(
    fake_providers, monkeypatch
):
    """A pre-market row states its session and measures against its own base.

    An older post-market reading must not replace Yahoo's later pre-market
    block. The winner carries its own baseline, so price, previous close and
    change percent describe the same observation.
    """
    from tapebasis import yh_access

    async def yh_quote_call(symbol):
        return {
            "price": 331.9,
            "previous_close": 338.32,
            "market_time": "2026-11-03T21:00:01+00:00",
            "shortName": "Apple Inc.",
            "pre_market": {
                "price": 335.0,
                "reference_close": 331.9,
                "change_pct": (335.0 / 331.9 - 1) * 100,
                "price_timestamp": "2026-11-04T12:30:00+00:00",
            },
        }

    monkeypatch.setattr(yh_access, "quote", yh_quote_call)

    row = (await tools_market.stock_prices("AAPL"))["data"][0]
    assert row["session"] == "pre_market"
    assert row["price"] == pytest.approx(335.0)
    # The field the price was read from is stated, not implied: the swap from
    # the regular ``close`` to the extended print is the whole point of the row.
    assert row["price_field"] == "pre_market.price"
    assert row["price_source"] == "YAHOO"
    # The same session's own baseline, not another provider's older close.
    assert row["previous_close"] == pytest.approx(331.9)
    # The invariant that was broken: the row's own three numbers describe one
    # session, so the day change they imply is the day change reported.
    implied = (row["price"] - row["previous_close"]) / row["previous_close"] * 100
    assert row["change_percent"] == pytest.approx(implied, abs=1e-3)
    assert row["change_percent"] > 0.5
    # Yahoo publishes the session-inclusive print beside its regular one.
    assert row["comparisons"]["price"]["values"]["YAHOO"] == pytest.approx(335.0)


@pytest.mark.asyncio
async def test_quote_labels_the_session_of_the_print_it_serves(fake_providers):
    """The winning Yahoo print determines the row's session without a TV label."""
    fake_providers["fv"]["last_close"].update(
        price=340.0, date="Nov 03 • 12:55 PM ET", change_percent=1.285,
    )
    fake_providers["fv"]["snapshot_numeric"]["Prev Close"] = 335.683
    fake_providers["yh"].update(
        price=340.0,
        change_pct=1.285,
        previous_close=335.683,
        # 18:00 UTC is 13:00 ET on this date, inside the regular session.
        market_time="2026-11-03T18:00:00+00:00",
    )

    result = await tools_market.stock_quote("AAPL")
    assert (result.get("fields", {}).get("price") or {}).get("source") == "YAHOO"
    assert result["freshness"]["chosen"] == "YAHOO"
    assert result["session"] == "regular"
    assert result["data"]["session"] == "regular"
    assert result["data"]["price_field"] == "price"
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_extended_hours_counts_stockanalysis_when_it_answers(
    fake_providers, monkeypatch
):
    """Native Finviz and StockAnalysis extended prints stay visible without TV."""
    from tapebasis import yh_access

    async def yh_hours(symbol):
        return {
            "post_market": {
                "price": 329.8,
                "reference_close": 331.9,
                "as_of_utc": "2026-11-03T21:00:01+00:00",
            }
        }

    async def yh_overnight(symbol):
        return {
            "session": "overnight",
            "price": 330.1,
            "change": -1.8,
            "change_percent": -0.54,
            "reference_close": 331.9,
            "print_time": "2026-11-04T01:00:00+00:00",
        }

    monkeypatch.setattr(yh_access, "extended_hours", yh_hours)
    monkeypatch.setattr(yh_access, "overnight", yh_overnight)
    fake_providers["sa"] = _stockanalysis_quote()

    result = await tools_market.stock_extended_hours("AAPL")
    data = result["data"]
    assert data["after_hours_readings"]["FINVIZ"]["price"] == pytest.approx(329.8)
    assert data["after_hours_readings"]["YAHOO"]["price"] == pytest.approx(329.8)
    assert data["after_hours_readings"]["SA"]["price"] == pytest.approx(329.8)
    assert data["stockanalysis_extended_hours"]["session"] == "Post-market"
    # Only native, dated prints from the same session participate in agreement.
    assert "SA" in data["after_hours_comparison"]["values"]
    assert "YAHOO" in data["after_hours_comparison"]["values"]
    assert result["errors"] == []
    assert fake_providers["tradingview_calls"] == []


def _stockanalysis_quote(*, price=331.9, extended_price=329.8):
    """StockAnalysis's shaped quote, as ``sa_access.quote`` returns it."""
    return {
        "symbol": "AAPL",
        "requested": "AAPL",
        "price": price,
        "change": -1.9,
        "change_percent": -1.9,
        "previous_close": 338.32,
        "day_open": 337.1,
        "day_high": 338.0,
        "day_low": 330.5,
        "volume": 63160515.0,
        "week_52_high": 351.73,
        "week_52_low": 243.42,
        "exchange": "NASDAQ",
        "market_state": "closed",
        "session": "post",
        "price_date": "2026-11-03",
        "price_timestamp": "2026-11-03T21:00:01+00:00",
        "price_timestamp_source": "ts (epoch ms)",
        "extended_hours": {
            "session": "Post-market",
            "price": extended_price,
            "change": -2.1,
            "change_percent": -0.63,
            "previous_close": price,
            "volume": 120_000.0,
            "price_timestamp": "2026-11-03T21:00:01+00:00",
            "price_date": "2026-11-03",
        },
        "has_extended_hours": True,
        "source": "stockanalysis.com consolidated quote API",
    }


# ── session range and feed mode: data that arrived and was dropped ───────────


@pytest.mark.asyncio
async def test_quote_compares_the_session_range_from_every_provider(fake_providers):
    """Independent session ranges remain comparable after TV retirement.

    Yahoo carries the range in each chart ``meta`` and Bloomberg in its
    ``dayRange`` pair. Finviz has no Open/High/Low row, so it is absent by
    capability rather than by omission.
    """
    fake_providers["bb"] = _bloomberg_quote()
    result = await tools_market.stock_quote("AAPL")
    rows = {r["field"]: r for r in result["comparisons"]}

    for field in ("day_high", "day_low"):
        row = rows[field]
        assert row["match"] is True
        assert set(row["values"]) == {"YAHOO", "BLOOMBERG"}
        assert "FINVIZ" not in row["values"]
    assert rows["day_high"]["values"]["YAHOO"] == pytest.approx(338.0)
    assert rows["day_low"]["values"]["BLOOMBERG"] == pytest.approx(330.5)
    assert result["data"]["day_high"] == pytest.approx(338.0)
    assert result["data"]["day_low"] == pytest.approx(330.5)


@pytest.mark.asyncio
async def test_day_open_is_compared_only_where_both_sides_report_it(fake_providers):
    """Yahoo and StockAnalysis open values agree; Finviz publishes no open."""
    fake_providers["sa"] = {
        **_stockanalysis_quote(), "extended_hours": None, "has_extended_hours": False
    }
    result = await tools_market.stock_quote("AAPL")
    row = next(r for r in result["comparisons"] if r["field"] == "day_open")
    assert set(row["values"]) == {"YAHOO", "SA"}
    assert row["match"] is True
    assert result["data"]["day_open"] == pytest.approx(337.1)


@pytest.mark.asyncio
async def test_yahoo_volume_joins_the_comparison(fake_providers):
    """Yahoo's volume was downloaded and dropped, so the field was 3-way at best."""
    fake_providers["bb"] = _bloomberg_quote()
    result = await tools_market.stock_quote("AAPL")
    row = next(r for r in result["comparisons"] if r["field"] == "volume")
    assert set(row["values"]) == {"FINVIZ", "YAHOO", "BLOOMBERG"}
    assert row["values"]["YAHOO"] == 63160515
    assert row["match"] is True


@pytest.mark.asyncio
async def test_yahoo_volume_disagreement_is_reported(fake_providers):
    """Reading the fourth provider only counts if it can also contradict."""
    fake_providers["yh"]["volume"] = 1
    result = await tools_market.stock_quote("AAPL")
    row = next(r for r in result["comparisons"] if r["field"] == "volume")
    assert row["match"] is False
    assert any("volume" in w for w in result["warnings"])


@pytest.mark.asyncio
async def test_direct_marketaux_news_is_not_a_tradingview_alias(monkeypatch):
    """Direct MARKETAUX success keeps its own identity beside active news legs."""
    from tapebasis import fv_access, marketaux_service, symbols, yh_access

    async def resolve_news_symbol(query, provider, **kwargs):
        return _resolved(provider, query, query=query)

    async def finviz_news(symbol, limit=10, include_reactions=True):
        return {
            "ticker": symbol,
            "news": [{
                "headline": "Apple expands domestic component production",
                "datetime": "2026-11-03T20:30:00+00:00",
                "source": "Reuters",
                "url": "https://finviz.test/apple-components",
            }],
        }

    async def yahoo_news(symbol, limit=10):
        return {
            "symbol": symbol,
            "items": [{
                "title": "Apple updates its quarterly film release schedule",
                "published": "2026-11-03T20:31:00+00:00",
                "source": "Associated Press",
                "url": "https://yahoo.test/apple-films",
            }],
        }

    def direct_marketaux(symbol, limit=10):
        return {
            "symbol": symbol,
            "items": [{
                "title": "Apple supplier expands advanced chip packaging",
                "published": "2026-11-03T20:32:00+00:00",
                "source": "Direct newswire",
                "url": "https://marketaux.test/apple-packaging",
                "summary": "A licensed Marketaux story from its direct endpoint.",
                "tickers": [symbol],
            }],
            "count": 1,
        }

    monkeypatch.setattr(symbols, "resolve", resolve_news_symbol)
    monkeypatch.setattr(fv_access, "news", finviz_news)
    monkeypatch.setattr(yh_access, "news", yahoo_news)
    monkeypatch.setattr(marketaux_service, "fetch_news_summary", direct_marketaux)

    result = await tools_market.stock_news("AAPL")

    assert result["data_provider"] == "ALL"
    assert result["providers_answered"] == ["FINVIZ", "YAHOO", "MARKETAUX"]
    assert result["data"]["count"] == 3
    assert result["data"]["items"][0]["providers"] == ["MARKETAUX"]
    assert result["data"]["items"][0]["consensus"] is False
    assert result["data"]["provider_calls"]["asked"] == [
        "FINVIZ", "YAHOO", "MARKETAUX"
    ]
    assert result["sources"]["MARKETAUX"] == "api.marketaux.com/v1/news/all"
    assert "TRADINGVIEW" not in result["sources"]
    assert result["errors"] == []
    assert all(
        item["providers"] != ["TRADINGVIEW"]
        and "TRADINGVIEW" not in item["providers"]
        for item in result["data"]["items"]
    )


@pytest.mark.asyncio
async def test_independent_yahoo_backtest_failure_is_typed_not_raised(monkeypatch):
    """A failed independent Yahoo backtest keeps its actual provider audit."""
    from tapebasis import tools_tradingview

    async def failing_resolution(_symbol):
        raise RuntimeError("Yahoo history failed")

    monkeypatch.setattr(tools_tradingview, "_yahoo_resolution", failing_resolution)
    result = await tools_tradingview.stock_backtest("AAPL", "sma")

    assert result["data_provider"] == "NONE"
    assert result["data"] is None
    assert result["providers_answered"] == []
    assert result["errors"] == [{
        "provider": "YAHOO", "code": "PROVIDER_ERROR",
        "message": "RuntimeError: Yahoo history failed",
    }]
    assert result["provider_calls"] == {
        "asked": ["YAHOO"], "answered": [], "did_not_answer": ["YAHOO"],
        "coverage": "NONE",
    }


@pytest.mark.asyncio
async def test_direct_coingecko_failures_are_typed_not_raised(monkeypatch):
    """Payload and exception failures preserve COINGECKO's empty attribution."""
    from tapebasis import tools_tradingview

    calls = 0

    def failing_pulse():
        nonlocal calls
        calls += 1
        if calls == 1:
            return {"source": "CoinGecko", "error": "upstream unavailable"}
        raise RuntimeError("upstream unavailable")

    monkeypatch.setattr(
        tools_tradingview.bitcoin_market_service, "get_bitcoin_market_pulse", failing_pulse,
    )
    for _ in range(2):
        result = await tools_tradingview.bitcoin_market_pulse()
        assert result["data_provider"] == "NONE"
        assert result["providers_answered"] == []
        assert result["errors"][0]["provider"] == "COINGECKO"
        assert result["provider_calls"]["asked"] == ["COINGECKO"]
        assert result["provider_calls"]["answered"] == []
        assert result["provider_calls"]["did_not_answer"] == ["COINGECKO"]


@pytest.mark.asyncio
async def test_direct_coingecko_pulse_is_not_a_tradingview_alias(monkeypatch):
    """The direct COINGECKO endpoint is neither asked through nor named TV."""
    from tapebasis import tools_tradingview

    def direct_coingecko():
        return {
            "source": "CoinGecko",
            "bitcoin": {"price_usd": 64000.0},
            "dominance": {"btc_pct": 54.1},
        }

    monkeypatch.setattr(
        tools_tradingview.bitcoin_market_service,
        "get_bitcoin_market_pulse",
        direct_coingecko,
    )
    result = await tools_tradingview.bitcoin_market_pulse()

    assert result["data_provider"] == "COINGECKO"
    assert result["providers_answered"] == ["COINGECKO"]
    assert result["verification"] == "SINGLE_SOURCE"
    assert result["sources"] == {"COINGECKO": "api.coingecko.com/api/v3"}
    assert result["fields"]["bitcoin"]["source"] == "COINGECKO"
    assert result["data"]["bitcoin"]["price_usd"] == 64000.0
    assert "TRADINGVIEW" not in result["sources"]
    assert all(error["provider"] != "TRADINGVIEW" for error in result["errors"])


@pytest.mark.asyncio
async def test_disabled_tradingview_fields_remain_null_without_provenance(fake_providers):
    """Retired scanner fields stay null and never invent single-source provenance."""
    result = await tools_market.stock_quote("AAPL")
    for name in ("feed_mode", "instrument_type", "instrument_subtype"):
        assert result["data"].get(name) is None
        assert name not in result["fields"]
    assert result["data_provider"] == "ALL"
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_finviz_identity_fields_survive_the_shaper(fake_providers):
    """website/logo_url/market_cap_class were parsed then dropped by the shaper."""
    fake_providers["fv"].update(
        {
            "website": "http://www.apple.com",
            "logo_url": "https://logo.finviz.com/AAPL.svg",
            "market_cap_class": "Mega",
            "etf_type": None,
        }
    )
    result = await tools_market.stock_quote("AAPL")
    assert result["data"]["website"] == "http://www.apple.com"
    assert result["data"]["logo_url"] == "https://logo.finviz.com/AAPL.svg"
    assert result["data"]["market_cap_class"] == "Mega"


@pytest.mark.asyncio
async def test_quote_carries_the_income_breakdown_finviz_already_downloaded(
    fake_providers,
):
    """The breakdown island is on the same page the quote fetched."""
    fake_providers["fv"]["income_breakdown"] = {
        "statement": {
            "currency": "USD",
            "scale_applied": 1_000_000.0,
            "periods": ["2026FY"],
            "rows": [{"label": "Total Revenue", "values": [478_834_000_000.0]}],
        },
        "revenue": {"years": ["2026"], "axes": {}},
    }
    result = await tools_market.stock_quote("AAPL")
    breakdown = result["data"]["income_breakdown"]
    assert breakdown["statement"]["scale_applied"] == 1_000_000.0
    assert result["fields"]["income_breakdown"] == {
        "source": "FINVIZ",
        "supplied": ["FINVIZ"],
        "compared": [],
        "agreement": None,
    }


# ── coverage and the supplied/compared split ────────────────────────────────


@pytest.mark.asyncio
async def test_a_leg_that_was_asked_and_errored_is_partial_not_all(fake_providers):
    """A genuine Yahoo failure makes coverage PARTIAL when other legs answer."""
    fake_providers["yh"] = RuntimeError("yahoo outage")
    fake_providers["bb"] = _bloomberg_quote()
    result = await tools_market.stock_quote("iphone")

    assert result["data_provider"] == "PARTIAL"
    assert result["verification"] == "MULTI_SOURCE"
    assert result["providers_answered"] == ["FINVIZ", "BLOOMBERG"]
    assert [e["provider"] for e in result["errors"]] == ["YAHOO"]
    assert result["notice"].startswith("Not every provider asked answered")
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_an_unasked_leg_does_not_turn_coverage_partial(fake_providers, monkeypatch):
    """``NOT_ATTEMPTED`` means the provider was never asked, so ALL still holds.

    This is the difference the ask set exists for: a provider with no endpoint
    for the request, or one that does not carry the instrument, must not be
    counted as a failure that downgrades the response. These resolutions are
    uncarried, unlike the shared fixture's asked-but-empty legs.
    """
    monkeypatch.setattr(tools_market, "resolve_sa", lambda query, **kwargs: _resolved("SA", None))
    monkeypatch.setattr(tools_market, "_bloomberg_resolution", lambda symbol: _resolved("BLOOMBERG", None))
    result = await tools_market.stock_quote("AAPL")

    assert result["data_provider"] == "ALL"
    assert result["providers_answered"] == ["FINVIZ", "YAHOO"]
    assert "BLOOMBERG" not in result["providers_answered"]
    assert "TRADINGVIEW" not in result["sources"]
    # Nothing was reported as a failed leg, because none was asked and failed.
    assert [e for e in result["errors"] if e["code"] != "NOT_ATTEMPTED"] == []
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_compared_is_narrower_than_supplied_when_pairs_were_not_judged():
    """``supplied`` names who answered; ``compared`` only who was judged.

    Two prints a session apart are two observations, so the pair reached no
    verdict. Reading ``agreement`` as "every provider agreed" is the mistake the
    split exists to stop, so the field must say every supplier and fewer
    comparands.
    """
    from tapebasis.reconcile import (
        FINVIZ,
        SA,
        YAHOO,
        compare_values,
        compared_providers,
    )

    row = compare_values(
        {FINVIZ: 10.0, SA: 10.0, YAHOO: 10.0},
        times={
            FINVIZ: "2026-11-03T20:00:00+00:00",
            SA: "2026-11-03T20:00:00+00:00",
            YAHOO: "2026-11-04T20:00:00+00:00",
        },
        session_boundary=True,
    )
    assert row["match"] is True
    compared = compared_providers(row)
    assert compared == [FINVIZ, SA]
    assert YAHOO in row["values"]


@pytest.mark.asyncio
async def test_the_two_quote_tools_reach_the_same_verdict(fake_providers, monkeypatch):
    """An undatable screener print is not a disagreement in either quote tool.

    Finviz's native screener row has no print timestamp, unlike its quote page.
    Dated Yahoo and StockAnalysis regular prints independently corroborate the
    same close. Their own timestamps, not a retired scanner clock, select Yahoo.
    """
    from tapebasis import yh_access

    fake_providers["fv"]["last_close"].update(
        price=346.82,
        date="Nov 10 • 3:59 PM ET",
        change_percent=-0.62,
    )
    fake_providers["fv_rows"] = [
        {"ticker": "AAPL", "price": 346.82, "change": -0.62, "prevClose": 349.0}
    ]

    async def yh_quote(symbol):
        return {
            "price": 348.51,
            "change_pct": -0.62,
            "previous_close": 350.69,
            "market_time": "2026-11-10T21:00:00+00:00",
            "shortName": "Apple Inc.",
        }

    stockanalysis = _stockanalysis_quote()
    stockanalysis.update(
        price=348.51,
        change_percent=-0.62,
        previous_close=350.69,
        session="regular",
        price_timestamp="2026-11-10T21:00:00+00:00",
        extended_hours=None,
        has_extended_hours=False,
    )
    fake_providers["sa"] = stockanalysis
    monkeypatch.setattr(yh_access, "quote", yh_quote)

    prices = (await tools_market.stock_prices("AAPL"))["data"][0]
    quote = await tools_market.stock_quote("AAPL")

    prices_match = prices["comparisons"]["price"]["match"]
    quote_match = next(
        row["match"] for row in quote["comparisons"] if row["field"] == "price"
    )

    assert prices_match is True
    assert quote_match is True
    assert prices["agrees"] is True
    assert prices["price_source"] == "YAHOO"
    assert quote["freshness"]["chosen"] == "YAHOO"
    assert prices["price"] == pytest.approx(348.51)
    assert quote["data"]["price"] == pytest.approx(348.51)
    # The undated batch Finviz row remains supplied, but is not used as a pair
    # verdict or allowed to outrank either provider's own regular print time.
    assert prices["fields"]["price"]["supplied"] == ["FINVIZ", "YAHOO", "SA"]
    assert set(prices["fields"]["price"]["compared"]) == {"YAHOO", "SA"}
    assert "FINVIZ" in prices["field_comparison_notes"]["price"]["not_compared"]
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_prices_keep_provider_wide_empty_batch_as_no_data(
    fake_providers, monkeypatch
):
    """Every empty active leg is NO_DATA; disabled TV adds no scoped error."""
    from tapebasis import yh_access
    from tapebasis.providers_state import NoDataError

    async def empty_yahoo(symbol):
        raise NoDataError("YAHOO", f"{symbol} has no quote")

    fake_providers["fv_rows"] = NoDataError("FINVIZ", "Finviz returned no rows")
    fake_providers["sa"] = NoDataError("SA", "StockAnalysis returned no rows")
    fake_providers["bb"] = NoDataError("BLOOMBERG", "Bloomberg returned no rows")
    fake_providers["iw"] = NoDataError("INVESTING", "Investing returned no rows")
    monkeypatch.setattr(yh_access, "quote", empty_yahoo)

    result = await tools_market.stock_prices("AAPL")
    row = result["data"][0]

    assert result["data_provider"] == "NONE"
    assert row["data_provider"] == "NONE"
    active = {"FINVIZ", "YAHOO", "SA", "INVESTING", "BLOOMBERG"}
    assert active <= set(row["misses"])
    assert "TRADINGVIEW" not in row["asked"]
    row_errors = {(error["provider"], error["symbol"]): error for error in row["errors"]}
    envelope_errors = {
        (error["provider"], error["symbol"]): error for error in result["errors"]
    }
    assert {provider for provider, _symbol in row_errors} == active
    for provider in active:
        error = row_errors[(provider, "AAPL")]
        assert error["code"] == "NO_DATA"
        assert envelope_errors[(provider, "AAPL")] == error
    assert row_errors[("YAHOO", "AAPL")]["message"] == "AAPL has no quote"
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_batch_coverage_and_notices_follow_each_symbol(
    fake_providers, monkeypatch
):
    """A miss on symbol X cannot split complete coverage for symbol Y."""
    from tapebasis import yh_access

    async def resolve(query, provider, **kwargs):
        if provider == "TRADINGVIEW":
            return Resolution(
                query=query, provider=provider, asset_class="disabled",
                method="none", note="TradingView is disabled; no request was made",
            )
        symbol = query if provider in {"FINVIZ", "YAHOO"} else None
        return _resolved(provider, symbol, query=query)

    fake_providers["fv_rows"] = [
        {"ticker": "AAPL", "price": 100, "change": 1,
         "last_update": "2026-11-03T21:00:00+00:00"}
    ]

    async def yh_quote(symbol):
        if symbol == "MSFT":
            return {"price": None, "change_pct": None, "market_time": None}
        return {"price": 100, "change_pct": 1,
                "market_time": "2026-11-03T21:00:00+00:00"}

    monkeypatch.setattr(tools_market, "resolve", resolve)
    monkeypatch.setattr(yh_access, "quote", yh_quote)

    result = await tools_market.stock_prices("AAPL,MSFT")
    apple, microsoft = result["data"]

    assert apple["asked"] == ["FINVIZ", "YAHOO"]
    assert apple["data_provider"] == "ALL"
    assert apple["agrees"] is True
    assert result["data_provider"] == "PARTIAL"
    assert {error["symbol"] for error in result["errors"]} == {"MSFT"}
    assert all(comparison["symbol"] for comparison in result["comparisons"])
    assert "Compared fields agree within tolerance" in result["notice"]
    assert fake_providers["tradingview_calls"] == []

    async def undated_yahoo(symbol):
        return {"price": 100.0, "change_pct": 1.0}

    monkeypatch.setattr(yh_access, "quote", undated_yahoo)
    fake_providers["fv_rows"][0].pop("last_update")
    result = await tools_market.stock_prices("AAPL")
    row = result["data"][0]

    assert row["agrees"] is None
    assert "Compared fields agree within tolerance" not in result["notice"]
    assert result["notice"].count("Not cross-checked") == 1
    assert "AAPL.price" in result["notice"]
    assert "AAPL.change_percent" in result["notice"]


async def test_batch_budget_cutoff_is_not_an_attempted_failure(
    fake_providers, monkeypatch
):
    """A cutoff before the request leaves Bloomberg out of that row's ask set."""
    from tapebasis import bb_access, yh_access

    budget_clock = iter([0.0, 0.0, tools_market.BLOOMBERG_BATCH_BUDGET_SECONDS + 1.0])
    bloomberg_attempts = []
    fake_providers["bb"] = _bloomberg_quote()
    fake_providers["fv_rows"] = [
        {"ticker": "AAPL", "price": 100.0, "change": 1.0,
         "last_update": "2026-11-03T21:00:00+00:00"}
    ]

    async def bb_quote(symbol):
        """Record attempted Bloomberg symbols while serving the native quote."""
        bloomberg_attempts.append(symbol)
        return _bloomberg_quote(), f"https://www.bloomberg.com/quote/{symbol}"

    async def yh_quote(symbol):
        return {"price": 100.0, "change_pct": 1.0,
                "market_time": "2026-11-03T21:00:00+00:00"}

    # This module owns the batch budget clock. Patching the shared ``time``
    # module also patches pytest's timing and fixture teardown.
    def monotonic() -> float:
        """Advance the batch clock, delegating framework timing to the real clock."""
        return next(budget_clock, time.monotonic())

    monkeypatch.setattr(tools_market, "time", SimpleNamespace(monotonic=monotonic))
    monkeypatch.setattr(tools_market, "resolve_sa", lambda query, **kwargs: _resolved("SA", None))
    monkeypatch.setattr(
        tools_market, "_bloomberg_resolution",
        lambda query: _resolved("BLOOMBERG", f"{query}:US", query=query),
    )

    async def resolve(query, provider, **kwargs):
        """Leave MSFT to the Bloomberg cutoff rather than another provider."""
        if provider == "TRADINGVIEW":
            return Resolution(
                query=query, provider=provider, asset_class="disabled",
                method="none", note="TradingView is disabled; no request was made",
            )
        symbol = query if provider in {"FINVIZ", "YAHOO"} and query == "AAPL" else None
        return _resolved(provider, symbol, query=query)

    monkeypatch.setattr(tools_market, "resolve", resolve)
    monkeypatch.setattr(bb_access, "quote", bb_quote)
    monkeypatch.setattr(yh_access, "quote", yh_quote)
    result = await tools_market.stock_prices("AAPL,MSFT")
    apple, microsoft = result["data"]

    assert bloomberg_attempts == ["AAPL"]
    assert apple["asked"] == ["FINVIZ", "YAHOO", "BLOOMBERG"]
    assert apple["data_provider"] == "ALL"
    assert apple["providers_answered"] == ["FINVIZ", "YAHOO", "BLOOMBERG"]
    assert apple["errors"] == []
    assert "BLOOMBERG" not in microsoft["asked"]
    assert microsoft["asked"] == []
    assert microsoft["data_provider"] == "NONE"
    assert not microsoft["errors"]
    assert "not asked" in microsoft["misses"]["BLOOMBERG"]
    assert any("MSFT" in warning and "budget" in warning for warning in result["warnings"])
    assert result["errors"] == []
    assert result["data_provider"] == "ALL"
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("method,args", [
    ("quote", ("AAPL",)),
    ("quotes", (["AAPL"],)),
    ("history", ("AAPL",)),
    ("history_candles", ("AAPL",)),
    ("stock_screen", ()),
    ("technical_analysis", ("AAPL",)),
    ("news", ("AAPL",)),
    ("index_snapshot", ()),
    ("market_snapshot", ()),
    ("earnings", ("AAPL",)),
    ("analyst_forecasts", ("AAPL",)),
    ("live_session_quotes", (["AAPL"],)),
])
async def test_disabled_tv_access_raises_not_applicable_without_network(
    method, args, monkeypatch,
):
    """The real retired functions refuse access and never open a socket."""
    import socket

    from tapebasis.providers_state import NotApplicable
    from tapebasis.reconcile import Attempt, _error_dict

    def refuse_socket(*_args, **_kwargs):
        raise AssertionError("disabled TradingView access attempted network I/O")

    monkeypatch.setattr(socket, "create_connection", refuse_socket)
    monkeypatch.setattr(socket.socket, "connect", refuse_socket)
    access = _DISABLED_TV_ACCESS.get(method) or getattr(_unpatched_tv_access, method)
    if method in _DISABLED_TV_ACCESS:
        assert access is not getattr(
            _unpatched_tv_access, method
        ), "the autouse fixtures still replace retired functions"

    with pytest.raises(NotApplicable) as error:
        await access(*args)
    assert error.value.provider == "TRADINGVIEW"
    from tapebasis.providers_state import error_code
    attempt_error = _error_dict("TRADINGVIEW", error.value)
    assert attempt_error["code"] == "NOT_ATTEMPTED"
    attempt = Attempt("TRADINGVIEW", False, error=attempt_error)
    assert attempt.failed
    assert not attempt.ok
    assert attempt.payload is None
    assert "disabled" in str(error.value).lower()


@pytest.mark.asyncio
async def test_session_precedence_and_notice_override_are_explicit():
    """An adapter exposes batch verdicts only once, named by symbol."""
    from tapebasis.providers_state import DataProvider
    from tapebasis.reconcile import Attempt, Pair, finalize

    pair = Pair(attempts={
        "AA": Attempt("AA", True, value={}),
        "BB": Attempt("BB", True, value={}),
    })
    row = {"match": None, "not_comparable": True}
    result = finalize(
        pair,
        provider=DataProvider.ALL,
        answered=["AA", "BB"],
        data=[{"symbol": "AA"}, {"symbol": "BB"}],
        comparisons=[
            {"symbol": "AA", "field": "price", **row},
            {"symbol": "AA", "field": "change_percent", **row},
            {"symbol": "BB", "field": "price", **row},
        ],
    )

    assert result["notice"].count("Not cross-checked") == 1
    assert result["notice"].split(": ")[-1] == (
        "AA.price, AA.change_percent, BB.price."
    )
    assert "Compared fields agree within tolerance" not in result["notice"]


@pytest.mark.asyncio
async def test_screener_uses_finviz_native_sort_filter_and_pagination(
    fake_providers, monkeypatch
):
    """Native filtering and sorting consume needed pages and cap output rows."""
    from tapebasis import fv_access

    calls = []

    async def screen(*, filters=None, order="-change", view="111", page=1):
        """Return pages using Finviz's fixed 20-row native page size."""
        calls.append({"filters": filters, "order": order, "view": view, "page": page})
        rows = (
            [{"ticker": f"T{number:02d}", "price": float(1000 - number)}
             for number in range(1, 21)]
            if page == 1
            else [{"ticker": f"T{number:02d}", "price": float(1000 - number)}
                  for number in range(21, 43)]
        )
        return {
            "rows": rows,
            "page_size": 20,
            "page": page,
            "total_count": 42,
            "total_pages": 2,
            "has_more": page < 2,
            "applied": {"filters": filters, "order": order, "view": view},
            "source": "finviz.com/screener/stocks",
        }

    monkeypatch.setattr(fv_access, "screen", screen)
    result = await tools_market.stock_screener(
        country="US", sort_by="market_cap", limit=25,
        finviz_filters="cap_largeover,sec_technology",
    )

    expected_call = {
        "filters": "cap_largeover,sec_technology",
        "order": "-marketcap",
        "view": "152",
    }
    assert calls == [{**expected_call, "page": page} for page in (1, 2)]
    data = result["data"]
    assert data["rows"] == [
        {"ticker": f"T{number:02d}", "price": float(1000 - number)}
        for number in range(1, 26)
    ]
    assert data["finviz_rows"] == 25
    assert data["total_matches"] == 42
    assert data["pages_fetched"] == 2
    assert data["page_size"] == 20
    # Unreturned rows prove more results exist even though the final page was
    # used to satisfy the requested limit.
    assert data["has_more"] is True
    assert data["cross_checked_rows"] == 0
    assert result["providers_answered"] == ["FINVIZ"]
    assert result["data_provider"] == "FINVIZ"
    assert "TRADINGVIEW" not in result["sources"]
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_screener_stops_pagination_on_an_empty_terminal_page(
    fake_providers, monkeypatch
):
    """A terminal page prevents extra Finviz and retired scanner callbacks."""
    from tapebasis import fv_access

    calls = []
    disabled_calls = []

    async def screen(*, filters=None, order="-change", view="111", page=1):
        """Model a native page boundary followed by an empty terminal page."""
        calls.append(page)
        return {
            "rows": [{"ticker": f"T{page}"}] if page < 10 else [],
            "page_size": 20,
            "page": page,
            "total_count": 9,
            "total_pages": 9,
            "has_more": page < 10,
            "applied": {"filters": filters, "order": order, "view": view},
            "source": f"finviz.com/screener/stocks?page={page}",
        }

    def refuse_disabled_screen(*args, **kwargs):
        """Refuse the retired callback without creating an un-awaited coroutine."""
        disabled_calls.append((args, kwargs))
        raise AssertionError("retired TradingView scanner was called")

    monkeypatch.setattr(fv_access, "screen", screen)
    monkeypatch.setattr(_unpatched_tv_access, "stock_screen", refuse_disabled_screen)
    result = await tools_market.stock_screener(
        country="US", sort_by="price", limit=200,
        finviz_filters="sec_technology",
    )
    assert calls == list(range(1, 11))
    assert disabled_calls == []
    assert result["data"]["finviz_rows"] == 9
    assert result["data"]["pages_fetched"] == 10
    assert result["data"]["total_matches"] == 9
    assert result["data"]["has_more"] is False
    assert result["data_provider"] == "FINVIZ"
    assert result["providers_answered"] == ["FINVIZ"]
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_screener_leaves_no_past_terminal_page_coroutines(
    fake_providers, monkeypatch
):
    """Early termination never allocates a later page's un-awaited coroutine."""
    import asyncio
    import gc
    import types

    from tapebasis import fv_access

    async def screen(*, filters=None, order="-price", view="152", page=1):
        """Return a terminal first page before a second request can be created."""
        return {
            "rows": [{"ticker": "AAPL"}], "page_size": 20, "page": page,
            "total_count": 1, "total_pages": 1, "has_more": False,
            "applied": {"filters": filters, "order": order, "view": view},
            "source": "finviz.com/screener/stocks?page=1",
        }

    monkeypatch.setattr(fv_access, "screen", screen)
    result = await tools_market.stock_screener(sort_by="price", limit=200)
    unentered = [
        coroutine.cr_frame.f_locals["page"]
        for coroutine in gc.get_objects()
        if asyncio.iscoroutine(coroutine)
        # Python 3.10 and 3.11 also recognize generators as coroutine-like.
        # Only native coroutines expose the code and frame this assertion inspects.
        and isinstance(coroutine, types.CoroutineType)
        and coroutine.cr_code is screen.__code__
        and coroutine.cr_frame.f_lasti < 0
    ]
    assert unentered == []
    assert result["data"]["pages_fetched"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("country", ["Canada", " Germany ", "Egypt"])
async def test_screener_disables_unsupported_countries_without_network(
    country, fake_providers, monkeypatch
):
    """Non-US screens never fall back to Finviz or the retired scanner."""
    from tapebasis import fv_access

    calls = []

    async def refuse_screen(**kwargs):
        calls.append(kwargs)
        raise AssertionError("unsupported country must not call Finviz")

    monkeypatch.setattr(fv_access, "screen", refuse_screen)
    result = await tools_market.stock_screener(country=country)

    assert calls == []
    assert fake_providers["tradingview_calls"] == []
    assert result["data"] is None
    assert result["data_provider"] == "NONE"
    assert result["errors"] == []
    assert result["availability"] == "DISABLED"
    assert result["tradingview"]["attempted"] is False
    assert result["tradingview"]["code"] == "NOT_ATTEMPTED"
    assert result["provider_calls"] == {
        "asked": [],
        "answered": [],
        "did_not_answer": [],
        "not_attempted": ["TRADINGVIEW"],
        "coverage": "NONE",
    }


@pytest.mark.asyncio
async def test_earnings_does_not_promote_finviz_last_report_to_next(
    fake_providers, monkeypatch
):
    """A historical Finviz report cannot masquerade as the next release."""
    from tapebasis import fv_access, yh_access

    async def fv_earnings(symbol):
        return {"earnings_date": "2026-11-03T20:00:00+00:00"}

    async def yahoo_quote(symbol):
        return {"earnings_timestamp": 1794000000}

    monkeypatch.setattr(fv_access, "earnings", fv_earnings)
    monkeypatch.setattr(yh_access, "quote", yahoo_quote)

    result = await tools_market.stock_earnings("AAPL")

    assert result["data"]["finviz_earnings_date"] == "2026-11-03T20:00:00+00:00"
    assert result["data"]["next_earnings_date"] == result["data"]["yahoo_next_earnings"]
    assert result["data"]["next_earnings_date"] is not None
    assert result["data"]["tradingview_last_earnings"] is None
    assert result["data"]["tradingview_next_earnings"] is None
    assert "last *reported*" in result["data"]["finviz_note"]
    assert all("tradingview_" not in field for field in result["fields"])
    assert all(
        "TRADINGVIEW" not in row.get("values", {})
        for row in result["comparisons"]
    )
    assert "TRADINGVIEW" not in result["sources"]
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_technical_analysis_is_explicitly_disabled_without_a_tv_request(
    fake_providers,
):
    """Independent observations remain; retired indicator requests never occur."""
    result = await tools_market.technical_analysis(
        "AAPL", exchange="NASDAQ", timeframe="1H"
    )

    data = result["data"]
    assert data["analysis"] is None
    assert data["analysis_available"] is False
    assert data["analysis_status"]["provider"] == "TRADINGVIEW"
    assert data["analysis_status"]["code"] == "NOT_ATTEMPTED"
    assert data["analysis_status"]["attempted"] is False
    assert "disabled" in data["analysis_status"]["reason"]
    assert data["exchange"] == "NASDAQ"
    assert data["timeframe"] == "1H"
    assert data["finviz_snapshot"]["RSI (14)"] == pytest.approx(41.7)
    assert data["finviz_snapshot"]["ATR (14)"] == pytest.approx(7.44)
    assert data["yahoo_quote"]["price"] == pytest.approx(331.9)
    assert result["providers_answered"] == ["FINVIZ", "YAHOO"]
    assert result["data_provider"] == "ALL"
    assert result["errors"] == []
    assert "TRADINGVIEW" not in result["sources"]
    assert fake_providers["tradingview_calls"] == []


# ── options chains ──────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_options_chain_marks_different_nearest_expiries_not_comparable(
    fake_providers, monkeypatch
):
    """Different expiry dates never agree, while a shared date compares normally."""
    from tapebasis import fv_access, yh_access

    yahoo_payload = {
        "requested_expiry": "2026-12-18",
        "available_expiries": ["2026-12-18", "2027-01-15"],
        "underlying_price": 100,
        "calls": [
            {
                "strike": 100,
                "expiration": "2026-12-18",
                "volume": 0,
                "open_interest": 0,
            }
        ],
        "puts": [],
        "call_count": 1,
        "put_count": 0,
    }

    async def fake_resolve(query, provider, **kwargs):
        if provider == "TRADINGVIEW":
            return Resolution(
                query=query, provider=provider, asset_class="disabled",
                method="none", note="TradingView is disabled; no request was made",
            )
        symbol = query if provider in {"FINVIZ", "YAHOO"} else None
        return _resolved(provider, symbol, query=query)

    async def fv_options(symbol, expiry):
        return {
            "expiry": "2026-11-20",
            "expiries": ["2026-11-20", "2026-12-18"],
            "last_close": 100,
            "contracts": [
                {
                    "type": "call",
                    "strike": 100,
                    "expiry": "2026-11-20",
                    "lastVolume": 0,
                    "openInterest": 0,
                }
            ],
            "count": 1,
        }

    async def yh_options(symbol, expiry):
        assert expiry is None
        return yahoo_payload

    monkeypatch.setattr(tools_market, "resolve", fake_resolve)
    monkeypatch.setattr(fv_access, "options", fv_options)
    monkeypatch.setattr(yh_access, "options", yh_options)

    result = await tools_market.stock_options_chain("AAPL")
    overlap = result["data"]["overlap"]
    assert overlap["not_comparable"] is True
    assert "2026-11-20" in overlap["reason"]
    assert "2026-12-18" in overlap["reason"]
    assert result["data"]["expiry"] is None
    assert result["data"]["expiries"] == {
        "FINVIZ": ["2026-11-20", "2026-12-18"],
        "YAHOO": ["2026-12-18", "2027-01-15"],
    }

    yahoo_payload["requested_expiry"] = "2026-11-20"
    yahoo_payload["calls"][0]["expiration"] = "2026-11-20"

    async def yh_same_options(symbol, expiry):
        assert expiry == "2026-11-20"
        return yahoo_payload

    monkeypatch.setattr(yh_access, "options", yh_same_options)
    same = await tools_market.stock_options_chain("AAPL", expiry="2026-11-20")
    assert same["data"]["expiry"] == "2026-11-20"
    assert same["data"]["overlap"]["calls"]["matched_contracts"] == 1
    assert same["data"]["overlap"]["calls"]["volume_agreeing"] == 1
