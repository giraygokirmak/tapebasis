"""Token-free sentiment path: Marketaux preferred, local scoring as fallback.

These tests pin the promise the user actually asked for: ``market_sentiment``
works with no API key at all. They also pin the honesty requirement, a local
lexicon score must never be presented as vendor output, and "no material to
score" must never become a fabricated neutral-looking 0.0.
"""
from __future__ import annotations

import pytest

from tapebasis import marketaux_service, news, tools_tradingview
from tapebasis.services import bitcoin_market_service


@pytest.fixture(autouse=True)
def fake_aggregated_news(monkeypatch):
    """Return one hermetic, multi-provider story for every news-bearing test."""
    async def fake_fetch(symbol, **kwargs):
        item = {
            "title": "Apple raises quarterly revenue guidance",
            "published": "2026-11-17T12:00:00Z",
            "published_at": "2026-11-17T12:00:00+00:00",
            "url": "https://news.test/apple",
            "providers": ["MARKETAUX", "FINVIZ"],
            "provider_count": 2,
            "consensus": True,
        }
        return {"block": {
            "items": [item], "count": 1, "limit": 10, "unique_stories": 1,
            "data_provider": "PARTIAL", "providers_answered": ["MARKETAUX", "FINVIZ"],
            "endpoints": {"MARKETAUX": "Marketaux news", "YAHOO": "Yahoo news"},
            "errors": [{"provider": "YAHOO", "code": "NO_DATA", "message": "fixture"}],
            "shortfall_reason": "available feeds supplied 1 unique valid story; no filler",
        }}

    monkeypatch.setattr(news, "fetch_news", fake_fetch)


@pytest.fixture
def no_token(monkeypatch):
    monkeypatch.delenv("MARKETAUX_API_TOKEN", raising=False)


@pytest.fixture
def fake_finviz_news(monkeypatch):
    from tapebasis import fv_access

    async def fake_news(symbol, limit=30, include_reactions=True):
        return {
            "ticker": symbol,
            "news": [
                {"datetime": "Today 09:00AM", "headline": "Apple beats estimates and raises guidance",
                 "source": "Reuters", "url": "https://example.com/1"},
                {"datetime": "Today 08:00AM", "headline": "Apple stock plunges on weak margins",
                 "source": "CNBC", "url": "https://example.com/2"},
                {"datetime": "Yesterday", "headline": "Apple: 3 Key Takeaways for Investors",
                 "source": "Barron's", "url": "https://example.com/3"},
            ],
            "count": 3,
            "as_of": "2026-11-04T07:00:00Z",
        }

    monkeypatch.setattr(fv_access, "news", fake_news)


@pytest.mark.asyncio
async def test_sentiment_works_with_no_api_token(no_token, fake_finviz_news):
    result = await tools_tradingview.market_sentiment("AAPL")
    assert result["data"]["sentiment_score"] is not None
    assert result["data"]["posts_analyzed"] == 3
    assert result["data"]["provider"] == "local-vader"


@pytest.mark.asyncio
async def test_local_path_is_labelled_as_local_not_vendor(no_token, fake_finviz_news):
    result = await tools_tradingview.market_sentiment("AAPL")
    assert "local" in result["sources"]["FINVIZ"].lower()
    assert "Marketaux" not in result["sources"]["FINVIZ"]
    assert result["data"]["scoring"]["runs"].startswith("locally")


@pytest.mark.asyncio
async def test_local_path_is_attributed_to_finviz_not_tradingview(no_token, fake_finviz_news):
    """The headlines are Finviz's; only the lexicon scoring is ours.

    Labelling the envelope TRADINGVIEW would attribute the data to a provider
    that did not supply it, the exact mislabelling this server exists to avoid.
    """
    result = await tools_tradingview.market_sentiment("AAPL")
    assert result["data_provider"] == "FINVIZ"
    assert result["verification"] == "SINGLE_SOURCE"
    assert result["fields"]["sentiment_score"]["source"] == "FINVIZ"
    assert result["fields"]["news"]["source"] is None
    assert result["fields"]["news"]["coverage"] == "PARTIAL"
    assert result["fields"]["news"]["supplied"] == ["MARKETAUX", "FINVIZ"]
    assert result["data"]["news"]["providers_answered"] == ["MARKETAUX", "FINVIZ"]
    assert result["data"]["news"]["items"][0]["consensus"] is True


@pytest.mark.asyncio
async def test_sentiment_still_reports_a_direction(no_token, fake_finviz_news):
    """Two bullish-ish items vs one bearish must not collapse to 0.0."""
    result = await tools_tradingview.market_sentiment("AAPL")
    assert result["data"]["sentiment_label"] in {
        "Bullish", "Strongly Bullish", "Neutral", "Bearish", "Strongly Bearish"
    }
    assert result["data"]["bullish_count"] >= 1
    assert result["data"]["bearish_count"] >= 1


@pytest.mark.asyncio
async def test_no_fabricated_score_when_nothing_can_be_scored(no_token, monkeypatch):
    """Neither Marketaux nor Finviz available -> explicit gap, not 0.0/Neutral."""
    from tapebasis import fv_access

    async def broken(*args, **kwargs):
        raise RuntimeError("finviz down")

    monkeypatch.setattr(fv_access, "news", broken)
    result = await tools_tradingview.market_sentiment("AAPL")
    assert result["data"]["sentiment_score"] is None
    assert result["data"]["sentiment_label"] == "Unavailable"
    assert result["data"]["provider"] == "unavailable"
    assert result["warnings"]


@pytest.mark.asyncio
async def test_marketaux_is_preferred_when_a_token_exists(monkeypatch):
    """A token flips the backend to the licensed path, not the local one."""
    monkeypatch.setenv("MARKETAUX_API_TOKEN", "test-token")

    def fake_analyze(symbol, category="all", limit=20):
        return {
            "symbol": symbol.upper(), "sentiment_score": 0.42,
            "sentiment_label": "Strongly Bullish", "posts_analyzed": 3,
            "bullish_count": 2, "bearish_count": 1, "neutral_count": 0,
            "top_posts": [], "sources": ["Marketaux news"], "provider": "marketaux",
        }

    monkeypatch.setattr(marketaux_service, "analyze_sentiment", fake_analyze)
    result = await tools_tradingview.market_sentiment("AAPL")
    assert result["data"]["provider"] == "marketaux"
    assert result["data"]["sentiment_score"] == pytest.approx(0.42)
    assert result["data_provider"] == "MARKETAUX"
    assert result["providers_answered"] == ["MARKETAUX"]
    assert result["verification"] == "SINGLE_SOURCE"
    assert result["fields"]["sentiment_score"]["source"] == "MARKETAUX"
    assert "direct API" in result["sources"]["MARKETAUX"]
    assert "TRADINGVIEW" not in result["sources"]


@pytest.mark.asyncio
async def test_rejected_token_falls_back_locally_instead_of_reporting_zero(
    monkeypatch, fake_finviz_news
):
    """An invalid/expired token must not surface as a neutral 0.0 score.

    0.0 is a legitimate reading ("the news is balanced"). Using it for "we
    could not fetch anything" makes a data gap look like a finding, so the
    invalid-token path must fall back and say why.
    """
    monkeypatch.setenv("MARKETAUX_API_TOKEN", "invalid-token")

    def rejected(symbol, category="all", limit=20):
        return {
            "symbol": symbol.upper(), "sentiment_score": None,
            "sentiment_label": "Unavailable", "posts_analyzed": 0,
            "bullish_count": 0, "bearish_count": 0, "neutral_count": 0,
            "top_posts": [], "sources": ["Marketaux news"], "provider": "marketaux",
            "error": "Marketaux returned no articles (unavailable)",
        }

    monkeypatch.setattr(marketaux_service, "analyze_sentiment", rejected)
    result = await tools_tradingview.market_sentiment("AAPL")
    assert result["data"]["provider"] == "local-vader"
    assert result["data"]["sentiment_score"] is not None
    assert "Marketaux returned no articles" in result["data"]["licensed_path_unavailable"]


@pytest.mark.asyncio
async def test_combined_analysis_sentiment_leg_needs_no_token(no_token, monkeypatch):
    """The composite's sentiment leg must also survive without a token."""
    from tapebasis import fv_access, tv_access, yh_access

    async def retired_tv_call(*args, **kwargs):
        raise AssertionError("retired TradingView scanner and TA must not be called")

    async def fake_news(symbol, limit=30, include_reactions=True):
        return {"news": [{"headline": "Apple beats estimates"}], "count": 1, "as_of": "x"}

    async def fake_snapshot(symbol):
        return {"numeric": {"Price": 331.9}}

    async def fake_quote(symbol):
        return {"price": 331.9, "change_pct": -1.9}

    async def fake_resolve(query, provider, **kwargs):
        from tapebasis.symbols import Resolution

        return Resolution(
            query=query,
            provider=provider,
            symbol="AAPL",
            method="explicit",
            confidence=1.0,
        )

    monkeypatch.setattr(tv_access, "technical_analysis", retired_tv_call)
    monkeypatch.setattr(tv_access, "quote", retired_tv_call)
    monkeypatch.setattr(tv_access, "analyst_forecasts", retired_tv_call)
    monkeypatch.setattr(fv_access, "news", fake_news)
    monkeypatch.setattr(fv_access, "snapshot", fake_snapshot)
    monkeypatch.setattr(yh_access, "quote", fake_quote)
    monkeypatch.setattr(tools_tradingview, "_yahoo_resolution", lambda s: fake_resolve(s, "YAHOO"))

    result = await tools_tradingview.combined_analysis("AAPL")
    sentiment_leg = result["data"]["sentiment"]
    assert sentiment_leg is not None
    assert sentiment_leg["sentiment_score"] is not None
    assert sentiment_leg["provider"] == "local-vader"
    assert result["data"]["analysis"] is None
    assert result["analyst_targets"] == {}
    assert result["data"]["price_cross_check"]["values"] == {
        "FINVIZ": 331.9, "YAHOO": 331.9,
    }
    assert result["data"]["price_cross_check"]["match"] is True
    assert result["data_provider"] == "ALL"
    assert result["providers_answered"] == ["FINVIZ", "YAHOO"]
    assert "TRADINGVIEW" not in result["sources"]
    assert "tradingview_technical_analysis" in result["unavailable_features"]
    assert result["data"]["news"]["data_provider"] == "PARTIAL"
    assert {error["provider"] for error in result["errors"]} == {"YAHOO"}


@pytest.mark.asyncio
async def test_bitcoin_market_pulse_is_direct_coingecko(monkeypatch):
    """Keep direct CoinGecko provenance and never contact TradingView."""
    from tapebasis import tv_access

    async def retired_tv_call(*args, **kwargs):
        raise AssertionError("retired TradingView market data must not be called")

    def fake_market_pulse():
        return {
            "source": "CoinGecko",
            "bitcoin": {"price_usd": 64000.0},
            "dominance": {"btc_pct": 54.1},
        }

    monkeypatch.setattr(
        tools_tradingview.bitcoin_market_service, "get_bitcoin_market_pulse", fake_market_pulse
    )
    assert tools_tradingview.bitcoin_market_service is bitcoin_market_service
    monkeypatch.setattr(tv_access, "market_snapshot", retired_tv_call)
    monkeypatch.setattr(tv_access, "quote", retired_tv_call)
    result = await tools_tradingview.bitcoin_market_pulse()
    assert result["data_provider"] == "COINGECKO"
    assert result["providers_answered"] == ["COINGECKO"]
    assert result["verification"] == "SINGLE_SOURCE"
    assert result["fields"]["bitcoin"]["source"] == "COINGECKO"
    assert result["sources"] == {"COINGECKO": "api.coingecko.com/api/v3"}
    assert result["data"]["bitcoin"]["price_usd"] == 64000.0
    assert "TRADINGVIEW" not in result["sources"]
