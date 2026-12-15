"""Direct CoinGecko behavior keeps its identity separate from other providers."""
from __future__ import annotations

import pytest

from tapebasis import tools_tradingview


@pytest.mark.asyncio
async def test_bitcoin_market_pulse_is_direct_coingecko(monkeypatch):
    """Return direct CoinGecko provenance without asking TradingView or Yahoo."""

    def direct_coingecko():
        return {
            "source": "CoinGecko",
            "bitcoin": {"price_usd": 64000.0},
            "dominance": {"btc_pct": 54.1},
        }

    async def unexpected_provider(*args, **kwargs):
        pytest.fail("bitcoin_market_pulse asked TradingView or Yahoo")

    monkeypatch.setattr(
        tools_tradingview.bitcoin_market_service,
        "get_bitcoin_market_pulse",
        direct_coingecko,
    )
    monkeypatch.setattr(tools_tradingview.tv_access, "market_snapshot", unexpected_provider)
    monkeypatch.setattr(tools_tradingview.yh_access, "market_snapshot", unexpected_provider)

    result = await tools_tradingview.bitcoin_market_pulse()

    assert result["data_provider"] == "COINGECKO"
    assert result["providers_answered"] == ["COINGECKO"]
    assert result["verification"] == "SINGLE_SOURCE"
    assert result["sources"] == {"COINGECKO": "api.coingecko.com/api/v3"}
    assert result["data"]["bitcoin"]["price_usd"] == 64000.0
    assert result["fields"]["bitcoin"]["source"] == "COINGECKO"
    assert result["fields"]["dominance"]["source"] == "COINGECKO"
    assert result["provider_calls"]["asked"] == ["COINGECKO"]
    assert result["provider_calls"]["answered"] == ["COINGECKO"]
    assert "TRADINGVIEW" not in result["sources"]
    assert "YAHOO" not in result["sources"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("outcome", "message"),
    [
        ({"source": "CoinGecko", "error": "upstream unavailable"}, "upstream unavailable"),
        (RuntimeError("upstream unavailable"), "RuntimeError: upstream unavailable"),
    ],
)
async def test_direct_coingecko_failures_are_typed(monkeypatch, outcome, message):
    """Convert upstream error payloads and exceptions into a COINGECKO audit."""

    def direct_coingecko():
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(
        tools_tradingview.bitcoin_market_service,
        "get_bitcoin_market_pulse",
        direct_coingecko,
    )

    result = await tools_tradingview.bitcoin_market_pulse()

    assert result["data_provider"] == "NONE"
    assert result["data"] is None
    assert result["providers_answered"] == []
    assert result["errors"] == [{
        "provider": "COINGECKO",
        "code": "PROVIDER_ERROR",
        "message": message,
    }]
    assert result["provider_calls"] == {
        "asked": ["COINGECKO"],
        "answered": [],
        "did_not_answer": ["COINGECKO"],
        "not_attempted": [],
        "coverage": "NONE",
    }
