"""Prove native TradingView scans work without the retired screener package."""
from __future__ import annotations

import builtins

import httpx

from tapebasis.providers.tradingview.core.services import (
    futures_service,
    screener_provider,
    stock_screener_service,
)
from tapebasis.providers.tradingview.core.services.scanner_http import ScannerQuery, ScannerResult, col


def test_scanner_query_builds_native_json_without_optional_import():
    """Screen filters, columns, sorting and ranges remain real scanner JSON."""
    query = (
        ScannerQuery()
        .set_markets("futures")
        .select("name", "close", "volume")
        .set_tickers("CME:ES1!")
        .where(col("volume") > 0)
        .order_by("volume", ascending=False)
        .limit(25)
    )
    assert query.query["columns"] == ["name", "close", "volume"]
    assert query.query["symbols"] == {"query": {"types": []}, "tickers": ["CME:ES1!"]}
    assert query.query["filter"] == [{"left": "volume", "operation": "greater", "right": 0}]
    assert query.query["sort"] == {"sortBy": "volume", "sortOrder": "desc"}
    assert query.query["range"] == [0, 25]
    assert "tradingview_screener" not in ScannerQuery.get_scanner_data_raw.__code__.co_names


def test_scanner_http_shapes_rows_with_stable_ticker_and_columns(monkeypatch):
    """The old dataframe consumers receive the exact native JSON rows."""
    requests = []

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"totalCount": 1, "data": [{"s": "NASDAQ:AAPL", "d": ["AAPL", 200.0]}]}

    def post(url, **kwargs):
        requests.append((url, kwargs))
        return Response()

    monkeypatch.setattr("tapebasis.providers.tradingview.core.services.scanner_http.httpx.post", post)
    query = ScannerQuery(market="america", columns=("name", "close"))
    total, rows = query.get_scanner_data(timeout=4.0)
    assert total == 1
    assert rows.to_dict("records") == [{"name": "AAPL", "close": 200.0, "ticker": "NASDAQ:AAPL"}]
    assert requests[0][0] == "https://scanner.tradingview.com/america/scan"
    assert requests[0][1]["json"] == query.query
    assert requests[0][1]["timeout"] == 4.0


def test_services_import_with_screener_distributions_blocked(monkeypatch):
    """Import every scanner consumer while both retired distributions raise."""
    original_import = builtins.__import__

    def reject_screener_package(name, *args, **kwargs):
        if name.startswith(("tradingview_screener", "tradingview-screener")):
            raise AssertionError("the retired screener distribution was imported")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", reject_screener_package)
    modules = (
        "tapebasis.providers.tradingview.native",
        "tapebasis.providers.tradingview.quote_socket",
        "tapebasis.providers.tradingview.core.services.egx_service",
        "tapebasis.providers.tradingview.core.services.futures_service",
        "tapebasis.providers.tradingview.core.services.scanner_http",
        "tapebasis.providers.tradingview.core.services.scanner_service",
        "tapebasis.providers.tradingview.core.services.screener_provider",
        "tapebasis.providers.tradingview.core.services.screener_service",
        "tapebasis.providers.tradingview.core.services.stock_screener_service",
        "tapebasis.tools_market",
        "tapebasis.tools_tradingview",
        "tapebasis.tv_access",
    )
    for name in modules:
        module = __import__(name, fromlist=["*"])
        assert module is not None


def test_stock_screen_preserves_native_filters_and_mapping(monkeypatch):
    """Country, share type, OTC exclusion and sort are not weakened by the port."""
    requests = []

    def scan(query, **kwargs):
        requests.append(query)
        return 42, ScannerResult([{
            "ticker": "NASDAQ:AAPL", "name": "AAPL", "description": "Apple",
            "exchange": "NASDAQ", "open": 190.0, "high": 191.0, "low": 189.0,
            "close": 192.0, "currency": "USD", "change": 1.5,
            "dividends_yield_current": 0.5, "market_cap_basic": 3000000000.0,
        }])

    monkeypatch.setattr(stock_screener_service, "_scan_with_retry", scan)
    result = stock_screener_service.screen_stocks(
        country="america", stock_type="common", exclude_otc=True, limit=1,
    )
    query = requests[0]
    assert query.market == "america"
    assert query.query["filter"] == [
        {"left": "type", "operation": "equal", "right": "stock"},
        {"left": "typespecs", "operation": "has", "right": ["common"]},
        {"left": "exchange", "operation": "nequal", "right": "OTC"},
    ]
    assert result["total_matches"] == 42
    assert result["rows"][0]["ticker"] == "NASDAQ:AAPL"
    assert result["rows"][0]["symbol"] == "AAPL"
    assert result["rows"][0]["price"] == 192.0


def test_futures_queries_request_the_futures_scanner_without_stock_presets():
    """Futures scanning cannot inherit a package's default stock filters."""
    query = futures_service._build_query(["CME"], volume_min=10, limit=30)
    assert query.market == "futures"
    assert query.query["filter"] == [
        {"left": "exchange", "operation": "in_range", "right": ["CME"]},
        {"left": "volume", "operation": "greater", "right": 10},
    ]
    assert query.query["range"] == [0, 30]
    assert "filter2" not in query.query


def test_multi_timeframe_analysis_uses_one_native_post(monkeypatch):
    """One native scan constructs every timeframe with the existing TA calculator."""
    import tradingview_ta.main as ta

    screener_provider._SCREENER_CACHE.clear()
    seen = []

    def scan(query, **kwargs):
        seen.append(query)
        keys = ta.TradingView.indicators + list(screener_provider.TA_EXTRA_COLUMNS) + ["ATR"]
        return {"data": [{"s": "NASDAQ:AAPL", "d": [None] * len(keys) * 2}]}

    def calculate(**kwargs):
        return (kwargs["interval"], kwargs["symbol"], kwargs["exchange"])

    monkeypatch.setattr(screener_provider, "_scan_with_retry", scan)
    monkeypatch.setattr(ta, "calculate", calculate)
    result = screener_provider.resilient_multi_timeframe_analysis(
        "america", "NASDAQ:AAPL", ["15m", "1D"],
    )
    assert result == {"15m": ("15m", "AAPL", "NASDAQ"), "1D": ("1D", "AAPL", "NASDAQ")}
    assert len(seen) == 1
    assert seen[0].market == "america"
    assert seen[0].query["symbols"]["tickers"] == ["NASDAQ:AAPL"]
    assert "ATR|15" in seen[0].query["columns"]
    screener_provider._SCREENER_CACHE.clear()


def test_multi_timeframe_rejects_another_venues_same_ticker(monkeypatch):
    """An unrelated scanner row cannot become the requested native analysis."""
    import tradingview_ta.main as ta

    screener_provider._SCREENER_CACHE.clear()
    monkeypatch.setattr(
        screener_provider,
        "_scan_with_retry",
        lambda *_args, **_kwargs: {"data": [{"s": "NYSE:MC", "d": [1.0]}]},
    )

    def forbidden_calculate(**_kwargs):
        raise AssertionError("an unmatched venue must not be calculated")

    monkeypatch.setattr(ta, "calculate", forbidden_calculate)
    result = screener_provider.resilient_multi_timeframe_analysis(
        "america", "EPA:MC", ["1D"],
    )
    assert result == {"1D": None}
    screener_provider._SCREENER_CACHE.clear()


def test_atr_batch_uses_one_native_post_and_preserves_missing_rows(monkeypatch):
    """Daily ATR is native scanner data, not a requests or provider fallback."""
    requests = []

    def scan(query, **kwargs):
        """Return native rows with zero, missing and non-finite readings."""
        requests.append(query.query)
        return {
            "data": [
                {"s": "EGX:COMI", "d": [1.25]},
                {"s": "EGX:HRHO", "d": [None]},
                {"s": "EGX:NAN", "d": [float("nan")]},
            ]
        }

    monkeypatch.setattr(ScannerQuery, "get_scanner_data_raw", lambda self, **kwargs: scan(self))
    result = screener_provider.fetch_atr_for_tickers(
        ["EGX:COMI", "EGX:HRHO", "EGX:NAN", "EGX:MISSING"],
        "egypt",
        timeframe="1D",
    )
    assert len(requests) == 1
    assert requests[0]["columns"] == ["ATR"]
    assert requests[0]["symbols"]["tickers"] == [
        "EGX:COMI", "EGX:HRHO", "EGX:NAN", "EGX:MISSING"
    ]
    assert result == {
        "EGX:COMI": 1.25, "EGX:HRHO": None,
        "EGX:NAN": None, "EGX:MISSING": None,
    }


def test_httpx_transport_and_429_errors_are_transient():
    """Retry bounded native transport failures without hiding other HTTP errors."""
    request = httpx.Request("POST", "https://scanner.tradingview.com/america/scan")
    response = httpx.Response(429, request=request)
    assert screener_provider._is_transient_screener_error(
        httpx.ConnectError("temporary connection failure", request=request)
    )
    assert screener_provider._is_transient_screener_error(
        httpx.HTTPStatusError("rate limited", request=request, response=response)
    )
    assert not screener_provider._is_transient_screener_error(
        httpx.HTTPStatusError(
            "not found", request=request,
            response=httpx.Response(404, request=request),
        )
    )