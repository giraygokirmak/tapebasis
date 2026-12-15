"""Recorded Finviz ratings and combined independent-provider fixtures.

The live AAPL and NVDA readings were reduced to small fixtures. Finviz's firm
count and separate row distribution come from its ratings SSR. Combined analysis
uses independent Finviz and Yahoo prices, direct news, and local sentiment.
TradingView capabilities are explicitly unavailable and are never requested.
"""
from __future__ import annotations

import json

import pytest

from tapebasis import tools_tradingview
from tapebasis.providers.finviz.core.services import quote_service
from tapebasis.providers.finviz.core.services.html_utils import (
    parse_analyst_ratings,
)
from tapebasis.symbols import Resolution


def _finviz_ratings_html() -> str:
    """Return a quote-page fragment with repeated firms in its ratings island."""
    props = {
        "ratings": [
            {
                "date": "2026-11-11",
                "firm": "China Renaissance",
                "rating": "Hold to Buy",
                "priceTarget": "$300 -> $400",
            },
            {
                "date": "2026-10-01",
                "firm": "Morgan Stanley",
                "rating": "Overweight → Mkt Perform",
                "priceTarget": "",
            },
            {
                "date": "2026-09-23",
                "firm": "Morgan Stanley",
                "rating": "Special New Rating",
                "priceTarget": "$0",
            },
        ],
        "lastClose": 352.1199951171875,
        "recom": 2.22,
        "targetPrice": 348.52,
        "today": "2026-11-17",
    }
    return (
        '<table class="js-snapshot-table"><tr>'
        '<td data-boxover-html="Analysts mean target price">Target Price</td>'
        "<td>348.52</td></tr></table>"
        '<script type="application/json" data-ssr-props="ssr-island-analyst-ratings-0">'
        + json.dumps(props)
        + "</script>"
    )


def test_finviz_counts_distinct_visible_firms_not_rating_rows():
    """Twenty visible Finviz rows produce sixteen firms when repeats collapse."""
    props = {
        "ratings": [
            {"date": "2026-11-11", "firm": "China Renaissance"},
            {"date": "2026-11-04", "firm": "DZ Bank"},
            {"date": "2026-10-20", "firm": "Loop Capital"},
            {"date": "2026-10-01", "firm": "Morgan Stanley"},
            {"date": "2026-09-18", "firm": "Evercore ISI"},
            {"date": "2026-09-01", "firm": "Rosenblatt"},
            {"date": "2026-08-17", "firm": "Rothschild & Co Redburn"},
            {"date": "2026-08-10", "firm": "Jefferies"},
            {"date": "2026-08-04", "firm": "DZ Bank"},
            {"date": "2026-08-04", "firm": "China Renaissance"},
            {"date": "2026-07-31", "firm": "Wells Fargo"},
            {"date": "2026-07-31", "firm": "TD Cowen"},
            {"date": "2026-07-31", "firm": "Morgan Stanley"},
            {"date": "2026-07-31", "firm": "JPMorgan"},
            {"date": "2026-07-31", "firm": "Goldman"},
            {"date": "2026-07-31", "firm": "Barclays"},
            {"date": "2026-07-24", "firm": "Robert W. Baird"},
            {"date": "2026-07-23", "firm": "Morgan Stanley"},
            {"date": "2026-07-17", "firm": "HSBC Securities"},
            {"date": "2026-07-14", "firm": "KeyBanc Capital Markets"},
        ],
        "targetPrice": 348.52,
        "recom": 2.22,
        "today": "2026-11-17",
    }
    markup = (
        '<script type="application/json" data-ssr-props="ssr-island-analyst-ratings-0">'
        + json.dumps(props)
        + "</script>"
    )
    shaped = parse_analyst_ratings(markup)
    assert shaped["ratings_included"] == 20
    assert shaped["rating_firms"] == 16
    assert shaped["includes_previous_ratings"] is True
    assert shaped["price_target_average"] == 348.52


def test_finviz_rating_rows_need_no_firm_or_analyst_identity():
    """Missing identities do not reduce row totals or hide their exact labels."""
    shaped = parse_analyst_ratings(_ratings_markup({
        "ratings": [
            {"rating": "Overweight", "analyst": "Visible identity is not required"},
            {"firm": "", "rating": None},
        ],
        "lastClose": 100,
    }))
    assert shaped["rating_firms"] == 0
    assert shaped["ratings_included"] == 2
    assert shaped["rating_distribution"] == {
        "buy": 1,
        "hold": 0,
        "sell": 0,
        "no_rating": 0,
        "unclassified": 1,
    }
    assert shaped["rating_label_counts"] == {"Overweight": 1}
    assert shaped["unlabeled_row_count"] == 1
    assert sum(shaped["rating_label_counts"].values()) + shaped["unlabeled_row_count"] == 2


def test_finviz_observed_rating_collection_can_have_zero_rows():
    """An observed empty list is zero, not the null returned for absent data."""
    shaped = parse_analyst_ratings(_ratings_markup({"ratings": []}))
    assert shaped["rating_firms"] == 0
    assert shaped["ratings_included"] == 0
    assert shaped["rating_distribution"] == {
        "buy": 0, "hold": 0, "sell": 0, "no_rating": 0, "unclassified": 0,
    }
    assert shaped["rating_label_counts"] == {}
    assert shaped["unlabeled_row_count"] == 0
    assert shaped["ratings"] == []


@pytest.mark.asyncio
async def test_finviz_analyst_block_uses_the_same_quote_fetch(monkeypatch):
    """The ratings island costs no extra Finviz page request."""
    calls = []

    async def fetch_html(url, **_kwargs):
        calls.append(url)
        return (
            '<h1 class="js-recent-quote-ticker" data-ticker="AAPL"></h1>'
            + _finviz_ratings_html()
        )

    from tapebasis.providers.finviz.core.services import finviz_client

    monkeypatch.setattr(finviz_client, "fetch_html", fetch_html)
    payload = await quote_service.get_quote("AAPL")
    assert len(calls) == 1
    assert payload["analyst_targets"]["rating_firms"] == 2
    assert payload["analyst_targets"]["ratings_included"] == 3


def test_finviz_normalizes_transitions_and_keeps_auditable_source_text():
    """Final labels drive row buckets and target upside without erasing originals."""
    shaped = parse_analyst_ratings(_finviz_ratings_html())
    assert shaped["rating_distribution"] == {
        "buy": 1,
        "hold": 1,
        "sell": 0,
        "no_rating": 0,
        "unclassified": 1,
    }
    assert shaped["rating_label_counts"] == {
        "Buy": 1, "Mkt Perform": 1, "Special New Rating": 1,
    }
    assert shaped["unlabeled_row_count"] == 0
    first, second, third = shaped["ratings"]
    assert first["rating"] == "Hold to Buy"
    assert first["rating_from"] == "Hold"
    assert first["rating_to"] == "Buy"
    assert first["rating_category"] == "Buy"
    assert first["rating_category_match"] == "known_phrase"
    assert first["priceTarget"] == "$300 -> $400"
    assert first["price_target_from"] == 300.0
    assert first["price_target_to"] == 400.0
    assert first["implied_upside"] == pytest.approx(400 / 352.1199951171875 - 1)
    assert second["rating_from"] == "Overweight"
    assert second["rating_to"] == "Mkt Perform"
    assert second["rating_category"] == "Hold"
    assert second["price_target_from"] is None
    assert second["price_target_to"] is None
    assert second["implied_upside"] is None
    assert third["rating_category"] is None
    assert third["price_target_to"] is None
    assert shaped["implied_upside_reference_price"] == 352.1199951171875
    assert shaped["implied_upside_unit"] == "decimal_ratio"


def test_finviz_classification_uses_final_label_and_audited_qualifiers():
    """Reverse transitions and novel labels cannot inherit a broad Buy fallback."""
    props = {
        "ratings": [
            {"firm": "Bank A", "rating": "Buy to Hold", "priceTarget": "$90 to $100"},
            {"firm": "Bank B", "rating": "Speculative Buy", "priceTarget": None},
            {"firm": "Bank C", "rating": "High Conviction Outperform"},
            {"firm": "Bank D", "rating": None},
        ],
        "lastClose": 100,
    }
    markup = (
        '<script type="application/json" '
        'data-ssr-props="ssr-island-analyst-ratings-0">'
        + json.dumps(props)
        + "</script>"
    )
    rows = parse_analyst_ratings(markup)["ratings"]
    assert rows[0]["rating_from"] == "Buy"
    assert rows[0]["rating_to"] == "Hold"
    assert rows[0]["rating_category"] == "Hold"
    assert rows[0]["price_target_from"] is None
    assert rows[0]["price_target_to"] is None
    assert rows[1]["rating"] == "Speculative Buy"
    assert rows[1]["rating_category"] is None
    assert rows[1]["rating_category_match"] == "unclassified"
    assert rows[1]["price_target_from"] is None
    assert rows[1]["price_target_to"] is None
    assert rows[1]["implied_upside"] is None
    assert rows[2]["rating_category"] == "Buy"
    assert rows[2]["rating_category_match"] == "known_qualifier"
    assert rows[3]["rating_from"] is None
    assert rows[3]["rating_to"] is None
    assert rows[3]["rating_category_match"] is None


@pytest.mark.parametrize(
    ("label", "category"),
    [
        ("High Conviction Strong Buy", "Buy"),
        ("Long Term Market Perform", "Hold"),
        ("High Conviction Underweight", "Sell"),
    ],
)
def test_finviz_known_qualifiers_accept_complete_multiword_cores(label, category):
    """Audited modifiers retain multiword phrases, not just one-word labels."""
    shaped = parse_analyst_ratings(_ratings_markup({
        "ratings": [{"firm": "Bank", "rating": label}],
        "lastClose": 100,
    }))
    assert shaped["ratings"][0]["rating_category"] == category
    assert shaped["ratings"][0]["rating_category_match"] == "known_qualifier"


def _ratings_markup(props: dict) -> str:
    """Return a ratings island for a focused parser input fixture."""
    return (
        '<script type="application/json" '
        'data-ssr-props="ssr-island-analyst-ratings-0">'
        + json.dumps(props)
        + "</script>"
    )


@pytest.mark.parametrize("target", [None, "", "NaN", "Infinity", "-Infinity", 200])
def test_finviz_rejects_missing_and_non_finite_targets(target):
    """Targets cannot become non-finite values or leak through numeric SSR text."""
    markup = _ratings_markup({
        "ratings": [{"firm": "Bank", "rating": "Buy", "priceTarget": target}],
        "lastClose": 100,
    })
    row = parse_analyst_ratings(markup)["ratings"][0]
    assert row["price_target_from"] is None
    assert row["price_target_to"] is None
    assert row["implied_upside"] is None
    assert parse_analyst_ratings(markup)["implied_upside_reference_price"] == 100.0


def test_finviz_upside_uses_only_the_same_ssr_price_and_positive_target():
    """A missing, invalid or non-finite reference cannot invent a target upside."""
    props = {
        "ratings": [{
            "firm": "CLSA",
            "rating": "High Conviction Outperform → Outperform",
            "priceTarget": "$425 → $255",
        }],
        "lastClose": 100.0,
    }
    markup = _ratings_markup(props)
    row = parse_analyst_ratings(markup)["ratings"][0]
    assert row["rating_from"] == "High Conviction Outperform"
    assert row["rating_to"] == "Outperform"
    assert row["rating_category"] == "Buy"
    assert row["price_target_from"] == 425.0
    assert row["price_target_to"] == 255.0
    assert row["implied_upside"] == pytest.approx(1.55)
    for invalid in (None, 0, -100, "100", True, float("nan"), float("inf")):
        shaped = parse_analyst_ratings(_ratings_markup({**props, "lastClose": invalid}))
        row = shaped["ratings"][0]
        assert row["price_target_from"] == 425.0
        assert row["price_target_to"] == 255.0
        assert row["implied_upside"] is None
        assert shaped["implied_upside_reference_price"] is None
    for tiny_close in (5e-324, 1e-323):
        shaped = parse_analyst_ratings(_ratings_markup({**props, "lastClose": tiny_close}))
        assert shaped["ratings"][0]["implied_upside"] is None


@pytest.mark.parametrize(
    "markup",
    [
        "",
        '<script data-ssr-props="ssr-island-analyst-ratings-0">bad json</script>',
        '<script data-ssr-props="another-island">{"ratings": [{"firm": "Bank"}]}</script>',
    ],
)
def test_finviz_missing_or_malformed_analyst_block_returns_none(markup):
    """An unreadable optional analyst island cannot invent a firm count."""
    assert parse_analyst_ratings(markup) is None


async def _combined_analysis_fixture(monkeypatch, *, price_failure=None):
    """Return combined analysis from local Finviz, Yahoo, news and sentiment fakes."""
    from tapebasis import fv_access, news, yh_access

    real_ask = tools_tradingview.ask

    async def independent_ask(tv_fn=None, fv_fn=None, yahoo_fn=None, *args, **kwargs):
        """Reject disabled call plans and delegate independent provider attempts."""
        assert tv_fn is None
        return await real_ask(tv_fn, fv_fn, yahoo_fn, *args, **kwargs)

    monkeypatch.setattr(tools_tradingview, "ask", independent_ask)

    local_sentiment_data = {"provider": "local-vader", "sentiment_score": 0.3}
    news_block = {
        "items": [{"headline": "Apple local fixture", "providers": ["FINVIZ", "YAHOO"]}],
        "count": 1,
        "limit": 10,
        "unique_stories": 1,
        "errors": [],
        "data_provider": "ALL",
        "providers_answered": ["FINVIZ", "YAHOO"],
        "endpoints": {"FINVIZ": "local Finviz fixture", "YAHOO": "local Yahoo fixture"},
        "shortfall_reason": "",
    }
    calls = {"finviz": [], "yahoo": [], "sentiment": [], "news": []}

    async def local_sentiment(symbol, limit=20):
        """Return local sentiment and record that scoring stayed independent."""
        calls["sentiment"].append((symbol, limit))
        return local_sentiment_data

    async def snapshot(symbol):
        """Return an independent Finviz snapshot."""
        calls["finviz"].append(symbol)
        return {"numeric": {"Price": 331.9}}

    async def yahoo_quote(symbol):
        """Return a Yahoo quote or its focused local test failure."""
        calls["yahoo"].append(symbol)
        if price_failure is not None:
            raise price_failure
        return {"price": 331.8, "market_time": 1793739601}

    async def resolve_yahoo(symbol):
        """Return an explicit Yahoo resolution without any network lookup."""
        return Resolution(
            query=symbol,
            provider="YAHOO",
            symbol="AAPL",
            method="explicit",
            confidence=1.0,
        )

    async def local_news(symbol, **kwargs):
        """Return merged local news without contacting any news provider."""
        calls["news"].append((symbol, kwargs))
        return {"block": news_block}

    monkeypatch.setattr(tools_tradingview, "_sentiment_payload", local_sentiment)
    monkeypatch.setattr(tools_tradingview, "_yahoo_resolution", resolve_yahoo)
    monkeypatch.setattr(fv_access, "snapshot", snapshot)
    monkeypatch.setattr(yh_access, "quote", yahoo_quote)
    monkeypatch.setattr(news, "fetch_news", local_news)
    result = await tools_tradingview.combined_analysis("AAPL")
    return result, calls


@pytest.mark.asyncio
async def test_combined_analysis_retains_independent_data_and_explicit_absences(monkeypatch):
    """The composite retains useful data and states both disabled capabilities."""
    from tapebasis.health import DISABLED_PROVIDERS

    result, calls = await _combined_analysis_fixture(monkeypatch)
    assert result["data"]["symbol"] == "AAPL"
    assert result["data"]["analysis"] is None
    assert result["analyst_targets"] == {}
    assert result["unavailable_features"] == {
        "tradingview_technical_analysis": DISABLED_PROVIDERS["TRADINGVIEW"],
        "tradingview_analyst_targets": DISABLED_PROVIDERS["TRADINGVIEW"],
    }
    assert result["data"]["sentiment"] == {
        "provider": "local-vader",
        "sentiment_score": 0.3,
    }
    assert result["data"]["news"]["items"][0]["headline"] == "Apple local fixture"
    assert result["news"] == result["data"]["news"]
    assert result["news"]["providers_answered"] == ["FINVIZ", "YAHOO"]
    assert result["data"]["price_cross_check"]["match"] is True
    assert result["data"]["price_cross_check"]["values"] == {
        "FINVIZ": 331.9,
        "YAHOO": 331.8,
    }
    assert result["data_provider"] == "ALL"
    assert result["providers_answered"] == ["FINVIZ", "YAHOO"]
    assert result["errors"] == []
    assert calls == {
        "finviz": ["AAPL"],
        "yahoo": ["AAPL"],
        "sentiment": [("AAPL", 20)],
        "news": [("AAPL", {})],
    }
    assert all(
        error["provider"] != "TRADINGVIEW"
        for error in result["errors"] + result["news"]["errors"]
    )
    assert result["sources"]["FINVIZ"] == "https://finviz.com/stock?t=AAPL"
    assert "query1.finance.yahoo.com" in result["sources"]["YAHOO"]
    assert "TRADINGVIEW" not in result["sources"]
    assert result["sentiment_source"] == "Finviz headlines scored locally (VADER)"


@pytest.mark.asyncio
async def test_combined_analysis_independent_failure_keeps_news_and_sentiment(monkeypatch):
    """A Yahoo price failure does not erase Finviz, news or local sentiment."""
    from tapebasis.providers_state import NoDataError

    result, _ = await _combined_analysis_fixture(
        monkeypatch,
        price_failure=NoDataError("YAHOO", "price unavailable in this fixture"),
    )
    assert result["data"]["analysis"] is None
    assert result["analyst_targets"] == {}
    assert set(result["unavailable_features"]) == {
        "tradingview_technical_analysis",
        "tradingview_analyst_targets",
    }
    assert result["data"]["price_cross_check"]["values"] == {"FINVIZ": 331.9}
    assert result["data"]["price_cross_check"]["match"] is None
    assert result["data"]["sentiment"]["sentiment_score"] == 0.3
    assert result["data"]["news"]["count"] == 1
    assert result["news"]["data_provider"] == "ALL"
    assert result["providers_answered"] == ["FINVIZ"]
    assert [error["provider"] for error in result["errors"]] == ["YAHOO"]
    assert result["errors"][0]["code"] == "NO_DATA"
