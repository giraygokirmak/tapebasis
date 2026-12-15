"""Regression tests for server wiring.

The important one: FastMCP's streamable-HTTP app hardcodes its own Starlette
lifespan, so the ``lifespan=`` passed to ``FastMCP()`` is never run on that
transport. If the health monitor only started from the lifespan, the Docker
deployment would silently never probe its upstreams and every response would
claim ``UNKNOWN`` health. These tests pin the self-starting behaviour.
"""
from __future__ import annotations

import asyncio

import pytest

from tapebasis import server


def test_all_tools_are_registered():
    tools = asyncio.run(server.mcp.list_tools())
    names = {tool.name for tool in tools}
    expected = {
        "stock_quote",
        "stock_prices",
        "stock_screener",
        "market_indices",
        "stock_news",
        "stock_options_chain",
        "stock_earnings",
        "stock_extended_hours",
        "technical_analysis",
        "stock_filings",
        "stock_ownership",
        "stock_peers",
        "stock_why_moving",
        "stock_chart",
        "stock_dilution",
        "stock_screener_filters",
        "crypto_top_movers",
        "crypto_bollinger_scan",
        "crypto_volume_breakout",
        "crypto_multi_timeframe",
        "crypto_multi_agent",
        "futures_market_overview",
        "futures_top_movers",
        "futures_watchlist",
        "stock_backtest",
        "stock_backtest_compare",
        "market_snapshot",
        "bitcoin_market_pulse",
        "market_sentiment",
        "egx_market_overview",
        "combined_analysis",
        "bloomberg_quote",
        "bloomberg_markets",
        "investing_quote",
        "stock_fundamentals",
        "stock_analyst_estimates",
        "stock_ownership_flows",
        "stock_short_positioning",
        "stock_options_analytics",
        "stock_price_history",
        "tapebasis_health",
        "tapebasis_tool_map",
        "equibles_company", "equibles_filings", "equibles_investor_events",
        "equibles_ownership", "equibles_institutions", "equibles_positioning",
        "equibles_options", "equibles_market_data", "equibles_funds",
        "equibles_macro", "equibles_market_context", "equibles_public_policy",
        "equibles_international", "equibles_crypto",
    }
    assert names == expected
    assert len(names) == 56


def test_every_tool_has_a_description():
    tools = asyncio.run(server.mcp.list_tools())
    undocumented = [tool.name for tool in tools if not (tool.description or "").strip()]
    assert not undocumented, f"tools without a description: {undocumented}"


def test_server_instructions_document_the_provider_contract():
    instructions = server.INSTRUCTIONS
    for value in ("ALL", "TRADINGVIEW", "FINVIZ", "YAHOO", "BLOOMBERG", "NONE"):
        assert value in instructions
    assert "single-source" in instructions.lower()
    # ``ALL`` must be described as coverage, not as agreement.
    assert "coverage" in instructions.lower()


@pytest.mark.asyncio
async def test_monitor_self_starts_without_the_lifespan(monkeypatch, _isolate_health_state):
    """The HTTP transport never runs our lifespan; reading the monitor must start it."""

    monitor = _isolate_health_state
    monitor._task = None
    # conftest disables the monitor for the suite by default; this test is
    # specifically about the enabled case.
    monitor.enabled = True

    async def no_network(*, force: bool = False):
        return {}

    monkeypatch.setattr(monitor, "run_once", no_network)

    monitor.summary()  # what a tool call / /health route does
    await asyncio.sleep(0)  # let the created task begin

    assert monitor._task is not None, "monitor was not started by summary()"
    assert not monitor._task.done()
    monitor._task.cancel()


@pytest.mark.asyncio
async def test_monitor_respects_the_disable_switch(monkeypatch, _isolate_health_state):
    monitor = _isolate_health_state
    monitor._task = None
    monitor.enabled = False

    monitor.warnings_for(("TRADINGVIEW",))
    await asyncio.sleep(0)

    assert monitor._task is None, "disabled monitor must not start a background task"


def test_ensure_started_is_safe_without_a_running_loop(_isolate_health_state):
    monitor = _isolate_health_state
    monitor._task = None
    monitor.ensure_started()  # sync context: must be a silent no-op, not a crash
    assert monitor._task is None


def test_tool_map_enumerates_every_registered_tool():
    from tapebasis.catalog import TOOL_CATALOG

    catalogued = {row["name"] for row in TOOL_CATALOG}
    registered = {tool.name for tool in asyncio.run(server.mcp.list_tools())}
    missing = registered - catalogued
    assert not missing, f"tools missing from the catalog: {sorted(missing)}"
    stale = catalogued - registered
    assert not stale, f"catalog lists tools that do not exist: {sorted(stale)}"


@pytest.mark.asyncio
async def test_tool_map_separates_provider_sets_from_disabled_status(monkeypatch):
    """Tool metadata stays local while enum fields record response provenance."""
    import socket

    def refuse_network(*_args, **_kwargs):
        raise AssertionError("local tool map attempted network I/O")

    monkeypatch.setattr(socket, "create_connection", refuse_network)
    monkeypatch.setattr(socket.socket, "connect", refuse_network)
    from tapebasis.catalog import (
        TOOL_CATALOG,
        TRADINGVIEW_NOT_ATTEMPTED,
        TRADINGVIEW_RETIREMENT,
        TRADINGVIEW_STATUS,
    )
    from tapebasis.tools_health import tapebasis_tool_map

    response = await tapebasis_tool_map()
    rows = {row["name"]: row for row in response["data"]["tools"]}
    assert response["data"]["count"] == len(TOOL_CATALOG)
    assert len(rows) == len(TOOL_CATALOG)
    fields = response["fields"]

    for name in ("stock_quote", "combined_analysis"):
        assert rows[name]["providers"] == "ALL"
        assert fields[name] == {
            "source": "ALL", "supplied": ["ALL"],
            "compared": [], "agreement": None,
        }
    for name, provider in (
        ("stock_screener", "FINVIZ"),
        ("stock_backtest", "YAHOO"),
        ("technical_analysis", "FINVIZ, YAHOO"),
        ("investing_quote", "INVESTING"),
        ("bloomberg_quote", "BLOOMBERG"),
        ("bloomberg_markets", "BLOOMBERG"),
    ):
        assert rows[name]["providers"] == provider
        if "," not in provider:
            assert fields[name] == {
                "source": provider, "supplied": [provider],
                "compared": [], "agreement": None,
            }
        else:
            assert name not in fields

    disabled_provider = (
        f"NONE (local compatibility; {TRADINGVIEW_STATUS} / "
        f"{TRADINGVIEW_NOT_ATTEMPTED})"
    )
    disabled = {
        name: row for name, row in rows.items()
        if row["providers"] == disabled_provider
    }
    assert disabled
    for name, row in disabled.items():
        assert row["comparison"] == "none: no upstream request is attempted"
        assert row["notes"].startswith(TRADINGVIEW_RETIREMENT)
        assert "data_provider=NONE, errors=[]" in row["notes"]
        assert "provider_calls.not_attempted=['TRADINGVIEW']" in row["notes"]
        assert "outside requested provider scope" in row["notes"]
        assert name not in fields

    assert response["data_provider"] == "ALL"
    assert TRADINGVIEW_STATUS not in response["providers_answered"]
    assert "BLOOMBERG" in response["providers_answered"]
    assert "INVESTING" in response["providers_answered"]
    assert response["sources"] == {"catalog": "local tool metadata"}
    assert any("no upstream call" in warning for warning in response["warnings"])
