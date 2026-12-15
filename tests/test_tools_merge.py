"""Hermetic end-to-end tests of the multi-source tools with faked providers.

These assert the *contract* the server promises: multi-source (``ALL``) when
every provider asked answers, single-source (explicitly labelled) when only one
does, ``NONE`` when none do, one price per field, and drift warnings propagated
into ordinary tool responses. The shared fixture returns native TradingView rows
without opening a socket; transport and failure cases use focused tests.
Independent news labels stay exact.
"""
from __future__ import annotations

from types import SimpleNamespace

import json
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
def fake_providers(monkeypatch, tv_quote, fv_quote, yh_quote, sa_quote):
    """Patch every access layer with deterministic in-memory providers.

    ``None`` for Bloomberg, StockAnalysis or Investing means that instrument is
    outside that provider's scope in this fixture. Set a payload to request it;
    an exception still represents a real requested-provider failure. TradingView
    returns its own scanner payload and never redirects to another provider.
    """
    from tapebasis import (
        bb_access, fv_access, investing_access, sa_access, tv_access, yh_access,
    )
    from tapebasis.investing_access import instrument_identity

    state = {
        "tv": tv_quote,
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

    async def tv_quote_call(symbol):
        """Return only the scenario's native scanner payload."""
        state["tradingview_calls"].append(((symbol,), {}))
        if isinstance(state["tv"], Exception):
            raise state["tv"]
        return state["tv"]

    monkeypatch.setattr(tv_access, "quote", tv_quote_call)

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
        """Resolve only the identities each scenario intends to exercise."""
        if provider == "TRADINGVIEW":
            return Resolution(
                query=query,
                provider=provider,
                method="none",
                note="The TradingView access stub supplies this scanner fixture",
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


def _finviz_island_html(rows, *, total, page):
    """Return a Finviz SSR island for a real 20-row pagination boundary."""
    island = {
        "data": {
            "rows": rows,
            "totalCount": total,
            "pageSize": 20,
            "firstRow": (page - 1) * 20,
        },
    }
    return (
        '<script type="application/json" data-ssr-props="ssr-island-1">'
        + json.dumps(island)
        + "</script>"
    )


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
    """Unanswered populations stay null without changing Finviz's distinct counts."""
    result = await tools_market.stock_quote("AAPL")
    blocks = result["analyst_targets"]
    assert set(blocks) == {"FINVIZ"}
    assert "TRADINGVIEW" not in result["providers_answered"]
    assert "TRADINGVIEW" in result["provider_calls"]["not_attempted"]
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
    assert result["provider_calls"]["not_attempted"] == [
        "TRADINGVIEW", "SA", "INVESTING", "BLOOMBERG", "EQUIBLES",
    ]


@pytest.mark.asyncio
async def test_unresolved_forecast_page_is_never_asked(fake_providers):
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
    """Requested empty reads fail; unresolved TV stays outside the ask set."""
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
    """Yahoo alone answers; unresolved TV and out-of-scope Finviz add no errors."""
    from tapebasis import yh_access

    async def yh_quote_call(symbol):
        return {**yh_quote, "price": 4046.42}

    async def fake_resolve(query, provider, **kwargs):
        if provider == "TRADINGVIEW":
            return Resolution(
                query=query,
                provider=provider,
                method="none",
                note="No TradingView symbol for this spot-gold fixture",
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
    assert result["resolutions"]["TRADINGVIEW"]["method"] == "none"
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
        "not_attempted": [
            "TRADINGVIEW", "FINVIZ", "YAHOO", "SA", "INVESTING", "EQUIBLES",
        ],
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
    assert "TRADINGVIEW" not in result["providers_answered"]
    assert "TRADINGVIEW" in result["provider_calls"]["not_attempted"]
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_prices_expose_symbol_errors_and_keep_other_rows(
    fake_providers, monkeypatch
):
    """Yahoo failures stay attached without unrelated native-resolution errors."""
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
    """A failed Yahoo leg cannot erase TradingView's independent backtest data."""
    from tapebasis import tools_tradingview

    async def failing_resolution(_symbol):
        raise RuntimeError("Yahoo history failed")

    async def no_tv_symbol(_symbol):
        return _resolved("TRADINGVIEW", None)

    monkeypatch.setattr(tools_tradingview, "_yahoo_resolution", failing_resolution)
    monkeypatch.setattr(tools_tradingview, "resolve_tradingview", no_tv_symbol)
    result = await tools_tradingview.stock_backtest("AAPL", "sma")

    assert result["data_provider"] == "NONE"
    assert not result["data"]
    assert result["providers_answered"] == []
    assert [error["provider"] for error in result["errors"]] == ["YAHOO"]
    assert all(error["code"] == "PROVIDER_ERROR" for error in result["errors"])
    assert "Yahoo history failed" in result["errors"][0]["message"]
    assert result["provider_calls"]["asked"] == ["YAHOO"]
    assert result["provider_calls"]["answered"] == []
    assert result["provider_calls"]["did_not_answer"] == ["YAHOO"]
    assert result["provider_calls"]["coverage"] == "NONE"


@pytest.mark.asyncio
@pytest.mark.parametrize("compare", [False, True])
async def test_backtest_preserves_failed_native_identity_search(monkeypatch, compare):
    """A timed-out native search stays failed beside successful Yahoo history."""
    from tapebasis import tools_tradingview, tv_access, yh_access
    from tapebasis.services import backtest_service

    async def failed_native(_symbol):
        return Resolution(
            query="AAPL", provider="TRADINGVIEW", note="native search timed out",
            error={
                "provider": "TRADINGVIEW", "code": "UPSTREAM_TIMEOUT",
                "message": "native search timed out",
            },
        )

    async def yahoo_identity(_symbol):
        return _resolved("YAHOO", "AAPL")

    async def yahoo_history(_symbol, **_kwargs):
        return {"candles": [{"date": "2026-01-02"}]}

    monkeypatch.setattr(tools_tradingview, "resolve_tradingview", failed_native)
    monkeypatch.setattr(tools_tradingview, "_yahoo_resolution", yahoo_identity)
    monkeypatch.setattr(yh_access, "history_candles", yahoo_history)
    monkeypatch.setattr(
        backtest_service,
        "compare_strategies" if compare else "run_backtest",
        lambda *args, **kwargs: {"history_source": kwargs["data_source"]},
    )

    result = await (
        tools_tradingview.stock_backtest_compare("AAPL")
        if compare else tools_tradingview.stock_backtest("AAPL", "rsi")
    )

    assert result["data_provider"] == "YAHOO"
    assert result["provider_calls"]["asked"] == ["TRADINGVIEW", "YAHOO"]
    assert result["provider_calls"]["answered"] == ["YAHOO"]
    assert result["provider_calls"]["did_not_answer"] == ["TRADINGVIEW"]
    error = next(row for row in result["errors"] if row["provider"] == "TRADINGVIEW")
    assert error["code"] == "UPSTREAM_TIMEOUT"
    assert "native search timed out" in error["message"]


@pytest.mark.asyncio
async def test_native_backtest_survives_a_yahoo_failure(monkeypatch):
    """Native chart candles and Yahoo history remain genuinely independent."""
    from tapebasis import tv_access, tools_tradingview

    async def tv_symbol(_symbol):
        return _resolved("TRADINGVIEW", "NASDAQ:AAPL")

    async def failing_resolution(_symbol):
        raise RuntimeError("Yahoo history failed")

    async def native_history(_symbol, **_kwargs):
        return {"candles": [{"date": f"2026-01-{index:02d}"} for index in range(1, 91)]}

    def backtest(*args, **kwargs):
        """Return only the native result derived from the native candles."""
        return {"data_source": kwargs["data_source"], "total_return_pct": 4.0}

    monkeypatch.setattr(tools_tradingview, "resolve_tradingview", tv_symbol)
    monkeypatch.setattr(tools_tradingview, "_yahoo_resolution", failing_resolution)
    monkeypatch.setattr(tv_access, "history_candles", native_history)
    from tapebasis.services import backtest_service
    monkeypatch.setattr(backtest_service, "run_backtest", backtest)
    result = await tools_tradingview.stock_backtest("AAPL", "rsi")

    assert result["data_provider"] == "TRADINGVIEW"
    assert result["providers_answered"] == ["TRADINGVIEW"]
    assert result["data"]["data_source"] == "TradingView"
    assert "TradingView chart websocket" in result["sources"]["TRADINGVIEW"]
    assert [error["provider"] for error in result["errors"]] == ["YAHOO"]
    assert result["provider_calls"]["asked"] == ["TRADINGVIEW", "YAHOO"]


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
async def test_unresolved_tradingview_fields_remain_null_without_provenance(fake_providers):
    """An unresolved scanner identity cannot invent fields or source coverage."""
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
    assert "TRADINGVIEW" not in result["providers_answered"]
    assert "TRADINGVIEW" in result["provider_calls"]["not_attempted"]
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
    same close. Their own timestamps, not an unasked native clock, select Yahoo.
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
    """Every empty active leg is NO_DATA; unasked TV adds no scoped error."""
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
                query=query, provider=provider, method="none",
                note="TradingView is unresolved in this batch fixture",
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
                query=query, provider=provider, method="none",
                note="TradingView is unresolved in this batch fixture",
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
async def test_native_access_dispatches_without_a_scanner_package(
    method, args, monkeypatch, _isolate_extended_session_upstreams,
    _isolate_analyst_forecast_upstreams,
):
    """Every restored entry point forwards to native transport, never a package alias."""
    from tapebasis import tv_access
    from tapebasis.providers.tradingview import native, quote_socket
    from tapebasis.providers.tradingview.core.services import (
        screener_service,
        stock_screener_service,
    )
    from tapebasis import symbols

    calls = []

    async def native_quote(ticker):
        """Return scanner observations, including the two earnings dates."""
        calls.append(("quote", ticker))
        return {"ticker": ticker, "earnings_release_date": 1,
                "earnings_release_next_date": 2}

    async def native_scan(tickers, **_kwargs):
        """Return scanner rows keyed by symbol for the bulk access adapter."""
        calls.append(("scan", tuple(tickers)))
        return [{"name": str(ticker).split(":")[-1], "close": 1.5}
                for ticker in tickers]

    async def native_history(ticker, **_kwargs):
        """Return native chart bars, which no other provider supplies."""
        calls.append(("history", ticker))
        return {"bars": [{
            "timestamp": 1793739601, "open": 1, "high": 2,
            "low": 0.5, "close": 1.5, "volume": 100,
        }]}

    async def native_snapshot(*call_args, **_kwargs):
        """Record a scanner snapshot call with a minimal native payload."""
        calls.append((method, call_args))
        return {"ticker": call_args[0] if call_args else None, "rows": []}

    async def native_socket(tickers, **_kwargs):
        """Return a websocket value map rather than scanner-shaped rows."""
        calls.append(("socket", tuple(tickers)))
        return {ticker: {"lp": 1.5} for ticker in tickers}

    async def run(worker, *worker_args, **worker_kwargs):
        """Dispatch synchronous service stand-ins without opening a worker socket."""
        name = getattr(worker, "__name__", "")
        calls.append((name, worker_args))
        if worker is stock_screener_service.screen_stocks:
            return {"rows": [{"symbol": "AAPL"}]}
        if worker is screener_service.analyze_coin:
            return {"price_data": {"current_price": 1.5}}
        if name == "fetch_news_summary":
            return {"items": [{"title": "direct Marketaux story"}]}
        raise AssertionError(f"unexpected synchronous service: {worker!r}")

    monkeypatch.setattr(native, "quote", native_quote)
    monkeypatch.setattr(native, "scan", native_scan)
    monkeypatch.setattr(native, "history", native_history)
    monkeypatch.setattr(native, "index_snapshot", native_snapshot)
    monkeypatch.setattr(native, "market_snapshot", native_snapshot)
    monkeypatch.setattr(native, "analyst_forecasts", native_snapshot)
    monkeypatch.setattr(
        tv_access, "analyst_forecasts", _isolate_analyst_forecast_upstreams,
    )
    monkeypatch.setattr(quote_socket, "quotes", native_socket)
    monkeypatch.setattr(
        tv_access, "live_session_quotes", _isolate_extended_session_upstreams[1],
    )
    monkeypatch.setattr(tv_access.blocking_pool, "run", run)
    async def resolved_symbol(symbol, **_kwargs):
        """Return earnings identity without contacting symbol search."""
        return _resolved("TRADINGVIEW", f"NASDAQ:{symbol}")

    monkeypatch.setattr(symbols, "resolve_tradingview", resolved_symbol)
    result = await getattr(tv_access, method)(*args)
    assert result is not None
    assert calls
    if method == "analyst_forecasts":
        assert calls == [("analyst_forecasts", args)]
    elif method == "history_candles":
        assert result["source"] == "tradingview"
    elif method == "stock_screen":
        assert result == {"rows": [{"symbol": "AAPL"}]}
        assert calls == [("screen_stocks", ())]
    elif method == "technical_analysis":
        assert result == {"price_data": {"current_price": 1.5}}
        assert calls == [("analyze_coin", ("AAPL",))]
    elif method == "live_session_quotes":
        assert result == {"AAPL": {"lp": 1.5}}
        assert calls == [("socket", ("AAPL",))]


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
    """Finviz owns the selected order while native quotes enrich only its rows."""
    from tapebasis import fv_access, symbols, tv_access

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
        if page == 1:
            rows[0].update({"change": 2.5, "last_update": 1793739601})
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

    quote_calls = []

    async def quotes(tickers):
        """Enrich the first selected row through its resolved qualified identity."""
        quote_calls.append(tickers)
        if len(quote_calls) == 1:
            return {"NASDAQ:T01": {
                "ticker": "NASDAQ:T01", "price": 999.0, "change": 2.5,
                "update_time": 1793739601,
            }}
        assert tickers == [f"NASDAQ:T{number:02d}" for number in range(2, 26)]
        return {}

    async def resolve_tradingview(symbol):
        """Resolve an unmatched Finviz ticker through native TradingView search."""
        from tapebasis.symbols import Resolution
        return Resolution(
            query=symbol, provider="TRADINGVIEW", symbol=f"NASDAQ:{symbol}",
            venue="NASDAQ", method="search", confidence=1.0,
        )

    monkeypatch.setattr(fv_access, "screen", screen)
    monkeypatch.setattr(tv_access, "quotes", quotes)
    monkeypatch.setattr(symbols, "resolve_tradingview", resolve_tradingview)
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
    assert quote_calls[0] == [
        candidate
        for number in range(1, 26)
        for candidate in (
            f"NASDAQ:T{number:02d}", f"NYSE:T{number:02d}", f"AMEX:T{number:02d}"
        )
    ]
    assert quote_calls[1:] == [[
        f"NASDAQ:T{number:02d}" for number in range(2, 26)
    ]]
    data = result["data"]
    expected_rows = [
        {"ticker": f"T{number:02d}", "price": float(1000 - number)}
        for number in range(1, 26)
    ]
    for row in expected_rows[1:]:
        row["tradingview_enriched"] = False
    expected_rows[0] = {
        "ticker": "T01", "price": 999.0, "change": 2.5,
        "last_update": 1793739601,
        "tradingview_change": 2.5,
        "tradingview_price": 999.0,
        "tradingview_change_percent": 2.5,
        "tradingview_update_time": 1793739601,
        "tradingview_enriched": True,
        "finviz_price": 999.0, "finviz_change_percent": 2.5,
        "comparison": data["rows"][0]["comparison"],
    }
    enriched_row = dict(data["rows"][0])
    assert enriched_row.pop("finviz_match") is True
    assert enriched_row == expected_rows[0]
    assert data["rows"][1:] == expected_rows[1:]
    assert data["rows"][0]["comparison"]["match"] is True
    assert data["finviz_rows"] == 25
    assert data["total_matches"] == 42
    assert data["pages_fetched"] == 2
    assert data["page_size"] == 20
    # Unreturned rows prove more results exist even though the final page was
    # used to satisfy the requested limit.
    assert data["has_more"] is True
    assert data["cross_checked_rows"] == 1
    assert data["not_comparable_rows"] == 0
    assert data["agreeing_rows"] == 1
    assert result["providers_answered"] == ["FINVIZ", "TRADINGVIEW"]
    assert result["data_provider"] == "PARTIAL"
    assert result["sources"]["TRADINGVIEW"] == (
        "scanner.tradingview.com native quotes for Finviz page rows"
    )
    assert len(result["errors"]) == 24
    assert {error["symbol"] for error in result["errors"]} == {
        f"T{number:02d}" for number in range(2, 26)
    }
    assert all(error["code"] == "NO_DATA" for error in result["errors"])
    assert result["data"]["enrichment_errors"] == result["errors"]
    assert result["provider_calls"]["did_not_answer"] == ["TRADINGVIEW"]
    assert result["provider_calls"]["coverage"] == "PARTIAL"
    assert any("no native quote row for some Finviz rows" in warning
               for warning in result["warnings"])
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_screener_resolves_venues_and_audits_missing_native_rows(
    fake_providers, monkeypatch
):
    """Qualified rows enrich while their identity failures reach the envelope."""
    from tapebasis import fv_access, symbols, tv_access
    from tapebasis.symbols import Resolution

    calls: list[list[str]] = []
    searches: list[str] = []

    async def screen(**kwargs):
        """Return rows for direct, searched and unresolved native identities."""
        return {
            "rows": [
                {"ticker": "AAPL", "price": 100.0},
                {"ticker": "F", "price": 12.0},
                {"ticker": "ZZ", "price": 20.0},
            ],
            "page_size": 20, "total_count": 3, "has_more": False,
        }

    async def quotes(tickers):
        """Return only actual requested identities, never an AMERICA alias."""
        calls.append(tickers)
        assert all(not ticker.startswith("AMERICA:") for ticker in tickers)
        if len(calls) == 2:
            assert tickers == ["NASDAQ:AAPL"]
            return {"NASDAQ:AAPL": {"ticker": "NASDAQ:AAPL", "price": 100.0}}
        assert set(tickers) == {
            f"{venue}:{symbol}"
            for symbol in ("AAPL", "F", "ZZ")
            for venue in ("NASDAQ", "NYSE", "AMEX")
        }
        return {"NYSE:F": {"ticker": "NYSE:F", "price": 12.0}}

    async def resolve_tradingview(symbol):
        """Resolve one native identity and retain another row's search error."""
        searches.append(symbol)
        if symbol == "ZZ":
            return Resolution(
                query=symbol, provider="TRADINGVIEW",
                error={
                    "provider": "TRADINGVIEW", "code": "UPSTREAM_RATE_LIMIT",
                    "message": "native search was rate limited",
                },
            )
        return Resolution(
            query=symbol, provider="TRADINGVIEW", symbol=f"NASDAQ:{symbol}",
            venue="NASDAQ", method="search", confidence=1.0,
        )

    monkeypatch.setattr(fv_access, "screen", screen)
    monkeypatch.setattr(tv_access, "quotes", quotes)
    monkeypatch.setattr(symbols, "resolve_tradingview", resolve_tradingview)

    result = await tools_market.stock_screener(country="US", limit=3, sort_by="ticker")

    assert calls[0] == [
        candidate
        for symbol in ("AAPL", "F", "ZZ")
        for candidate in (f"NASDAQ:{symbol}", f"NYSE:{symbol}", f"AMEX:{symbol}")
    ]
    assert calls[1:] == [["NASDAQ:AAPL"]]
    assert sorted(searches) == ["AAPL", "ZZ"]
    assert result["data"]["rows"][0]["tradingview_price"] == 100.0
    assert result["data"]["rows"][0]["tradingview_enriched"] is True
    assert result["data"]["rows"][1]["tradingview_enriched"] is True
    assert result["data"]["rows"][2]["tradingview_enriched"] is False
    assert result["providers_answered"] == ["FINVIZ", "TRADINGVIEW"]
    assert result["errors"] == [{
        "provider": "TRADINGVIEW", "code": "UPSTREAM_RATE_LIMIT",
        "message": "native search was rate limited", "symbol": "ZZ",
    }]
    assert result["provider_calls"]["answered"] == ["TRADINGVIEW", "FINVIZ"]
    assert result["provider_calls"]["not_attempted"] == [
        "YAHOO", "SA", "INVESTING", "BLOOMBERG", "EQUIBLES"
    ]
    assert result["provider_calls"]["did_not_answer"] == ["TRADINGVIEW"]
    assert result["provider_calls"]["coverage"] == "PARTIAL"
    assert result["data"]["enrichment_errors"] == result["errors"]
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_screener_stops_pagination_on_an_empty_terminal_page(
    fake_providers, monkeypatch
):
    """A terminal adapter refusal retains earlier rows without a new ranking."""
    from tapebasis import symbols, tv_access
    from tapebasis.providers.finviz.core.services import finviz_client, screener_service

    calls = []
    screen_calls = []

    async def fetch_html(url, *, elite_check=False):
        """Serve realistic full-page islands followed by an empty zero-match page."""
        assert elite_check is False
        page_marker = "&r="
        page = 1 if page_marker not in url else int(url.split(page_marker)[1]) // 20 + 1
        calls.append(page)
        rows = (
            [
                {"text": {"ticker": f"T{number:03d}"}}
                for number in range((page - 1) * 20 + 1, page * 20 + 1)
            ]
            if page < 10
            else [{"text": {"ticker": "T181"}}] if page == 10
            else []
        )
        return _finviz_island_html(rows, total=181 if page < 11 else 0, page=page)

    async def native_quotes(tickers):
        """Confirm no native row or search fills a selected Finviz identity."""
        assert set(tickers) == {
            f"{venue}:T{number:03d}"
            for number in range(1, 182)
            for venue in ("NASDAQ", "NYSE", "AMEX")
        }
        return {}

    async def no_native_identity(symbol):
        """Return a proven search miss without inventing another listing."""
        from tapebasis.symbols import Resolution

        return Resolution(
            query=symbol, provider="TRADINGVIEW", symbol=None, method="search",
            note="The native search found no matching symbol for this fixture",
        )

    def refuse_stock_screen(*args, **kwargs):
        """Reject whole-market screening, which must never replace Finviz rows."""
        screen_calls.append((args, kwargs))
        raise AssertionError("US requests must not call the native stock screen")

    monkeypatch.setattr(finviz_client, "fetch_html", fetch_html)
    monkeypatch.setattr(tv_access, "quotes", native_quotes)
    monkeypatch.setattr(symbols, "resolve_tradingview", no_native_identity)
    monkeypatch.setattr(tv_access, "stock_screen", refuse_stock_screen)
    result = await tools_market.stock_screener(
        country="US", sort_by="price", limit=200,
        finviz_filters="sec_technology",
    )
    assert calls == list(range(1, 11))
    assert screen_calls == []
    assert result["data"]["rows"] == [
        {"ticker": f"T{number:03d}", "tradingview_enriched": False}
        for number in range(1, 182)
    ]
    assert result["data"]["finviz_rows"] == 181
    assert result["data"]["pages_fetched"] == 10
    assert result["data"]["total_matches"] == 181
    assert result["data"]["has_more"] is False
    assert result["providers_answered"] == ["FINVIZ"]
    assert set(result["provider_calls"]["asked"]) == {"FINVIZ", "TRADINGVIEW"}
    assert any("no native quote row" in warning for warning in result["warnings"])
    assert len(result["errors"]) == 181
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_screener_preserves_an_initial_empty_finviz_no_data(
    fake_providers, monkeypatch,
):
    """The adapter's first-page zero-match failure is never a partial success."""
    from tapebasis import tv_access
    from tapebasis.providers.finviz.core.services import finviz_client

    async def fetch_html(_url, *, elite_check=False):
        """Serve the same zero-row HTML that the Finviz adapter types."""
        assert elite_check is False
        return _finviz_island_html([], total=0, page=1)

    async def refuse_native(_tickers):
        """Reject enrichment when no Finviz row universe was selected."""
        raise AssertionError("native enrichment must not run after an empty first page")

    monkeypatch.setattr(finviz_client, "fetch_html", fetch_html)
    monkeypatch.setattr(tv_access, "quotes", refuse_native)
    result = await tools_market.stock_screener(
        country="US", sort_by="price", limit=200,
        finviz_filters="sec_technology",
    )
    assert result["data_provider"] == "NONE"
    assert result["providers_answered"] == []
    assert result["provider_calls"]["did_not_answer"] == ["FINVIZ"]
    assert result["errors"] == [{
        "provider": "FINVIZ", "code": "NO_DATA",
        "message": "Screener returned zero rows: the filter combination matches nothing",
    }]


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
async def test_screener_preserves_native_country_screens_without_finviz(
    country, fake_providers, monkeypatch
):
    """Non-US screens keep native TradingView filtering and ordering."""
    from tapebasis import fv_access, tv_access

    calls = []
    tv_calls = []

    async def refuse_screen(**kwargs):
        calls.append(kwargs)
        raise AssertionError("a non-US request must not call Finviz")

    async def native_screen(**kwargs):
        """Return this country's native rows without an implicit fallback."""
        tv_calls.append(kwargs)
        return {
            "country": kwargs["country"].lower(),
            "rows": [
                {"ticker": "XETR:SAP", "symbol": "SAP", "price": 240.5},
                {"ticker": "XETR:SIE", "symbol": "SIE", "price": 180.0},
            ],
            "total_matches": 2,
            "source": "scanner.tradingview.com/germany/scan",
        }

    monkeypatch.setattr(fv_access, "screen", refuse_screen)
    monkeypatch.setattr(tv_access, "stock_screen", native_screen)
    result = await tools_market.stock_screener(country=country)

    assert calls == []
    assert tv_calls == [{
        "country": country.strip(), "limit": 25, "sort_by": "market_cap",
    }]
    assert result["data"]["country"] == country
    assert result["data"]["rows"] == [
        {"ticker": "XETR:SAP", "symbol": "SAP", "price": 240.5},
        {"ticker": "XETR:SIE", "symbol": "SIE", "price": 180.0},
    ]
    assert result["data"]["total_matches"] == 2
    assert result["data"]["tradingview_total_matches"] == 2
    assert result["data"]["finviz_rows"] == 0
    assert result["data"]["pages_fetched"] == 0
    assert result["data"]["applied"] == {
        "country": country.strip(), "sort_by": "market_cap", "limit": 25,
        "provider": "TRADINGVIEW",
    }
    assert result["data_provider"] == "TRADINGVIEW"
    assert result["providers_answered"] == ["TRADINGVIEW"]
    assert result["provider_calls"] == {
        "asked": ["TRADINGVIEW"],
        "answered": ["TRADINGVIEW"],
        "did_not_answer": [],
        "not_attempted": ["FINVIZ", "YAHOO", "SA", "INVESTING", "BLOOMBERG", "EQUIBLES"],
        "coverage": "TRADINGVIEW",
    }
    assert result["sources"]["TRADINGVIEW"] == "scanner.tradingview.com/germany/scan"
    assert result["errors"] == []
    assert fake_providers["tradingview_calls"] == []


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
    assert "TRADINGVIEW" not in result["providers_answered"]
    assert "TRADINGVIEW" in result["provider_calls"]["not_attempted"]
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_native_technical_analysis_keeps_independent_quote_checks(
    fake_providers, monkeypatch,
):
    """Native indicator shapes and their independent quote comparisons remain intact."""
    from tapebasis import tv_access

    calls = []
    native_analysis = {
        "symbol": "NASDAQ:AAPL",
        "exchange": "NASDAQ",
        "timeframe": "1h",
        "update_time": 1793739601,
        "price_data": {"current_price": 331.9, "volume": 63160515},
        "rsi": {"value": 41.7, "signal": "Neutral"},
        "atr": {"value": 7.44, "volatility": "Medium"},
        "market_sentiment": {"overall_rating": "Neutral", "buy_sell_signal": 0.0},
    }

    async def analysis(symbol, exchange="NASDAQ", timeframe="1D"):
        """Return the native access payload using its resolved venue and interval."""
        calls.append((symbol, exchange, timeframe))
        return native_analysis

    async def resolve(query, provider, **kwargs):
        """Resolve native identity while retaining the independent quote fixtures."""
        if provider == "TRADINGVIEW":
            return Resolution(
                query=query, provider=provider, symbol="NASDAQ:AAPL",
                venue="NASDAQ", asset_class="stock", method="search", confidence=1.0,
            )
        return _resolved(
            provider, query if provider in {"FINVIZ", "YAHOO"} else None, query=query,
        )

    monkeypatch.setattr(tv_access, "technical_analysis", analysis)
    monkeypatch.setattr(tools_market, "resolve", resolve)
    result = await tools_market.technical_analysis(
        "AAPL", exchange="AMEX", timeframe="1h"
    )

    data = result["data"]
    assert calls == [("NASDAQ:AAPL", "NASDAQ", "1h")]
    assert data["analysis"] == native_analysis
    assert data["finviz_snapshot"].get("Price") is None
    assert data["analysis"]["price_data"]["current_price"] == pytest.approx(331.9)
    assert data["analysis"]["rsi"] == {"value": 41.7, "signal": "Neutral"}
    assert data["analysis"]["atr"] == {"value": 7.44, "volatility": "Medium"}
    assert data["analysis_available"] is True
    assert data["analysis_status"]["provider"] == "TRADINGVIEW"
    assert data["analysis_status"]["code"] == "OK"
    assert data["analysis_status"]["attempted"] is True
    assert data["exchange"] == "AMEX"
    assert data["timeframe"] == "1h"
    assert data["resolutions"]["TRADINGVIEW"]["venue"] == "NASDAQ"
    assert data["finviz_snapshot"]["RSI (14)"] == pytest.approx(41.7)
    assert data["finviz_snapshot"]["ATR (14)"] == pytest.approx(7.44)
    assert data["yahoo_quote"]["price"] == pytest.approx(331.9)
    assert data["cross_check"]["price"]["values"] == {
        "TRADINGVIEW": 331.9, "YAHOO": 331.9,
    }
    assert data["cross_check"]["rsi_14"]["match"] is True
    assert data["cross_check"]["atr_14"]["match"] is True
    assert result["providers_answered"] == ["TRADINGVIEW", "FINVIZ", "YAHOO"]
    assert result["data_provider"] == "ALL"
    assert result["errors"] == []
    assert result["sources"]["TRADINGVIEW"] == "TradingView technical analysis engine"
    assert result["technical_analysis"] == data
    assert fake_providers["tradingview_calls"] == []


@pytest.mark.asyncio
async def test_options_identity_failures_remain_in_the_call_audit(monkeypatch):
    """Both failed identity searches remain asked errors, not missing options legs."""
    async def failed(query, provider, **_kwargs):
        return Resolution(
            query=query, provider=provider, method="search",
            note=f"{provider} identity search timed out",
            error={
                "provider": provider, "code": "UPSTREAM_TIMEOUT",
                "message": f"{provider} identity search timed out",
            },
        )

    monkeypatch.setattr(tools_market, "resolve", failed)
    result = await tools_market.stock_options_chain("UNKNOWN")

    assert result["data_provider"] == "NONE"
    assert result["provider_calls"]["asked"] == ["FINVIZ", "YAHOO"]
    assert result["provider_calls"]["did_not_answer"] == ["FINVIZ", "YAHOO"]
    assert {
        (row["provider"], row["code"])
        for row in result["errors"]
    } == {("FINVIZ", "UPSTREAM_TIMEOUT"), ("YAHOO", "UPSTREAM_TIMEOUT")}


@pytest.mark.asyncio
async def test_earnings_native_identity_failure_survives_the_access_layer(
    monkeypatch,
):
    """An identity timeout stays a native error rather than scanner NO_DATA."""
    async def failed(query, provider, **_kwargs):
        if provider != "TRADINGVIEW":
            return _resolved(provider, None, query=query)
        return Resolution(
            query=query, provider=provider, method="search",
            note="native identity timed out",
            error={
                "provider": provider, "code": "UPSTREAM_TIMEOUT",
                "message": "native identity timed out",
            },
        )

    monkeypatch.setattr(tools_market, "resolve", failed)
    result = await tools_market.stock_earnings("UNKNOWN")

    error = next(row for row in result["errors"] if row["provider"] == "TRADINGVIEW")
    assert error["code"] == "UPSTREAM_TIMEOUT"
    assert result["provider_calls"]["asked"] == ["TRADINGVIEW",]
    assert "TRADINGVIEW" not in result["provider_calls"]["not_attempted"]


@pytest.mark.asyncio
async def test_failed_quote_search_is_not_also_unattempted(monkeypatch):
    """A requested native identity failure cannot also claim it was not asked."""
    async def failed(query, provider, **_kwargs):
        return Resolution(
            query=query, provider=provider, method="search", note="search timed out",
            error={
                "provider": provider, "code": "UPSTREAM_TIMEOUT",
                "message": "search timed out",
            },
        )

    monkeypatch.setattr(tools_market, "resolve", failed)
    monkeypatch.setattr(
        tools_market.bb_access,
        "resolve_bloomberg",
        lambda query: Resolution(query=query, provider="BLOOMBERG"),
    )
    monkeypatch.setattr(
        tools_market,
        "resolve_sa",
        lambda query: Resolution(query=query, provider="SA"),
    )

    result = await tools_market.stock_quote("UNKNOWN")

    calls = result["provider_calls"]
    assert "TRADINGVIEW" in calls["did_not_answer"]
    assert "TRADINGVIEW" not in calls["not_attempted"]
    assert not set(calls["did_not_answer"]) & set(calls["not_attempted"])
    assert "TRADINGVIEW" not in result["providers_answered"]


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
                query=query, provider=provider, method="none",
                note="TradingView is unresolved in this batch fixture",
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
