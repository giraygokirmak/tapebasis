"""Tests for symbol normalisation across provider spellings."""
from __future__ import annotations

import pytest

from tapebasis.bb_access import to_bloomberg as bb_to_bloomberg
from tapebasis.symbols import (
    INDEX_ALIASES,
    INSTRUMENTS,
    _ALIASES_LOWER,
    TRADINGVIEW_DISABLED,
    canonical_index,
    canonical_instrument,
    instrument_row,
    is_equity,
    registry_resolution,
    resolve_tradingview,
    strip_exchange,
    to_finviz,
    to_yahoo,
)


@pytest.mark.parametrize(
    "symbol,expected",
    [
        ("NASDAQ:AAPL", "AAPL"),
        ("AAPL", "AAPL"),
        ("NASDAQ:BRK.B", "BRK.B"),
    ],
)
def test_strip_exchange(symbol, expected):
    assert strip_exchange(symbol) == expected


@pytest.mark.parametrize(
    "symbol,expected",
    [
        ("BRK-B", "BRK.B"),
        ("BRK.B", "BRK.B"),
        ("AAPL", "AAPL"),
        ("^GSPC", "SPX"),
        ("SPX", "SPX"),
    ],
)
def test_to_finviz(symbol, expected):
    assert to_finviz(symbol) == expected


@pytest.mark.parametrize(
    "symbol,expected",
    [
        ("BRK.B", "BRK-B"),
        ("BRK-B", "BRK-B"),
        ("AAPL", "AAPL"),
        ("SPX", "^GSPC"),
        ("COMP", "^IXIC"),
        ("DJI", "^DJI"),
    ],
)
def test_to_yahoo(symbol, expected):
    assert to_yahoo(symbol) == expected


@pytest.mark.parametrize(
    "symbol,canonical",
    [
        ("^GSPC", "SPX"),
        ("SPX", "SPX"),
        ("SPX:IND", "SPX"),
        ("^IXIC", "COMP"),
        ("COMP", "COMP"),
        ("^DJI", "DJI"),
        ("^VIX", "VIX"),
    ],
)
def test_canonical_index(symbol, canonical):
    assert canonical_index(symbol) == canonical


def test_russel_index_and_etf_are_not_aliased():
    """^RUT is the index; IWM is the tracking ETF, different price levels."""
    assert canonical_index("^RUT") == "RUT"
    assert canonical_index("IWM") == "IWM"
    assert INDEX_ALIASES["RUT"]["finviz"] is None


@pytest.mark.parametrize(
    "symbol,equity",
    [
        ("AAPL", True),
        ("BRK.B", True),
        ("BTC-USD", False),
        ("EURUSD=X", False),
        ("^GSPC", False),
        ("BTCUSDT", False),
    ],
)
def test_is_equity(symbol, equity):
    assert is_equity(symbol) is equity


@pytest.mark.asyncio
async def test_resolve_tradingview_is_explicitly_disabled_without_network(monkeypatch):
    """The retired resolver returns no symbol and cannot reach discovery helpers."""
    from tapebasis import symbols

    async def forbidden(*_args, **_kwargs):
        """Fail if the retired resolver reaches any provider network helper."""
        raise AssertionError("disabled TradingView resolution attempted network access")

    monkeypatch.setattr(symbols, "shared_client", forbidden)
    monkeypatch.setattr(symbols, "call", forbidden)
    assert not hasattr(symbols, "_tradingview_search")
    assert not hasattr(symbols, "_tradingview_quotes")
    resolution = await resolve_tradingview("AAPL")
    assert resolution.provider == "TRADINGVIEW"
    assert resolution.found is False
    assert resolution.symbol is None
    assert resolution.method == "none"
    assert resolution.note == TRADINGVIEW_DISABLED
    assert resolution.asset_class == "disabled"
    assert resolution.candidates == []


# ── the instrument registry ─────────────────────────────────────────────────


def test_every_registry_row_is_complete_without_retired_provider_spellings():
    """Rows address only active providers, not retired TradingView tickers."""
    for canonical, row in INSTRUMENTS.items():
        assert row.get("name"), canonical
        assert row.get("asset_class") in {"index", "etf", "commodity", "futures"}, canonical
        assert "tradingview" not in row, canonical
        for column in ("finviz", "yahoo", "sa", "bloomberg"):
            assert column in row, f"{canonical} is missing the {column} column"
            # A cell is either a non-empty string or None-with-reason.
            if row[column] is None and row.get("asset_class") not in {"index", "etf"}:
                assert row.get(f"{column}_note") or column in {"sa", "finviz"}, (
                    f"{canonical}.{column} is None without a documented boundary"
                )
    assert all("tradingview" not in row for row in INDEX_ALIASES.values())


def test_no_two_rows_claim_the_same_spelling():
    """Two instruments must never answer to the same provider spelling.

    A collision would make the lookup silently prefer one row and send the
    other instrument's quote to the wrong comparison. ``RUT``/``IWM`` and
    ``XAUUSD``/``GC1!`` are the historical near-misses.
    """
    seen: dict[str, str] = {}
    for canonical, row in INSTRUMENTS.items():
        for column in ("finviz", "yahoo", "sa", "bloomberg"):
            spelling = row.get(column)
            if not isinstance(spelling, str) or not spelling:
                continue
            key = f"{column}:{spelling.lower()}"
            assert key not in seen, (
                f"{canonical} and {seen.get(key)} both claim {key}"
            )
            seen[key] = canonical


def test_index_and_commodity_rows_are_never_aliased():
    """Decision 20, extended by the registry: one row is one instrument."""
    assert canonical_instrument("RUT") == "RUT"
    assert canonical_instrument("IWM") == "IWM"
    assert INSTRUMENTS["RUT"]["asset_class"] == "index"
    assert INSTRUMENTS["IWM"]["asset_class"] == "etf"
    # Spot gold and the front-month future are different instruments.
    assert canonical_instrument("XAUUSD") == "XAUUSD"
    assert canonical_instrument("GC1!") == "GC1!"
    assert INSTRUMENTS["XAUUSD"]["yahoo"] is None
    assert INSTRUMENTS["GC1!"]["yahoo"] == "GC=F"


@pytest.mark.parametrize(
    "query,expected",
    [
        ("SPX", "SPX"),
        ("^GSPC", "SPX"),
        ("SP500", "SPX"),
        ("GSPC", "SPX"),
        ("WTI", "USOIL"),
        ("GOLD", "XAUUSD"),
        ("CL=F", "CL1!"),
        ("GC=F", "GC1!"),
        ("COMEX:GC1!", None),
        ("GC1:COM", "GC1!"),
        ("BRENT", "UKOIL"),
        ("COPPER", "HG1!"),
        ("NATGAS", "NG1!"),
        # Nasdaq-100: every spelling folds onto the registry row, so the
        # dynamic path never reaches Finviz's/SA's stock-quote endpoints.
        ("NDX", "NDX"),
        ("^NDX", "NDX"),
        ("NDX:IND", "NDX"),
        # Active futures spellings fold onto their canonical instrument rows.
        ("WTI=F", "CL1!"),
        ("CL=F", "CL1!"),
        ("BZ=F", "BZ1!"),
        ("BRENT=F", "BZ1!"),
        ("AAPL", None),
        ("BRK.B", None),
        ("BTCUSD", None),
        ("", None),
    ],
)
def test_canonical_instrument(query, expected):
    assert canonical_instrument(query) == expected


@pytest.mark.parametrize("query", ["WTI", "NDX", "AAPL", ""])
def test_registry_resolution_disables_tradingview_for_every_query(query):
    """Retired registry lookups never revive historical provider spellings."""
    resolution = registry_resolution(query, "TRADINGVIEW")
    assert resolution is not None
    assert resolution.query == query
    assert resolution.provider == "TRADINGVIEW"
    assert resolution.found is False
    assert resolution.symbol is None
    assert resolution.method == "none"
    assert resolution.asset_class == "disabled"
    assert resolution.note == TRADINGVIEW_DISABLED
    assert resolution.candidates == []


def test_registry_resolution_preserves_active_spelling_and_boundaries():
    """Yahoo and Bloomberg keep their independently verified active mappings."""
    oil = registry_resolution("CL=F", "YAHOO")
    assert oil is not None and oil.symbol == "CL=F"
    assert oil.method == "alias"
    gold = registry_resolution("GOLD", "YAHOO")
    assert gold is not None and gold.symbol is None
    assert "no spot gold pair" in gold.note
    index = registry_resolution("SPX", "BLOOMBERG")
    assert index is not None and index.symbol == "SPX:IND"
    assert registry_resolution("AAPL", "YAHOO") is None


def test_ndx_row_reports_the_declared_boundaries():
    """NDX resolves through the registry on every capable provider.

    Finviz and StockAnalysis have no index quote endpoint for it, so those
    cells must be stated boundaries, not stock-class guesses that return
    a 404 upstream. Bloomberg carries Nasdaq-100 as ``NDX:IND``, the index
    class id; a caret in the query must not steer it to an equity id.
    """
    assert registry_resolution("NDX", "TRADINGVIEW").symbol is None
    yh = registry_resolution("NDX", "YAHOO")
    assert yh is not None and yh.symbol == "^NDX"
    fv = registry_resolution("NDX", "FINVIZ")
    assert fv is not None and fv.symbol is None
    assert "indices feed" in fv.note
    for query in ("NDX", "^NDX"):
        assert bb_to_bloomberg(query) == "NDX:IND", query


def test_wti_futures_alias_folds_onto_active_front_month_symbols():
    """Yahoo and Bloomberg address the same future without a retired ticker."""
    for query in ("WTI=F", "CL=F"):
        yahoo = registry_resolution(query, "YAHOO")
        assert yahoo is not None and yahoo.symbol == "CL=F", query
        bloomberg = registry_resolution(query, "BLOOMBERG")
        assert bloomberg is not None and bloomberg.symbol == "CL1:COM", query
    brent = registry_resolution("BZ=F", "YAHOO")
    assert brent is not None and brent.symbol == "BZ=F"


def test_index_snapshot_list_excludes_broader_registry_rows():
    """The snapshot list is fixed; registry growth must not extend it.

    ``NDX`` is addressable through single-instrument quotes, but a market
    snapshot is a documented list, so the provider snapshot tables derived
    from the registry stay restricted to it.
    """
    from tapebasis.symbols import INDEX_SNAPSHOT

    assert "NDX" not in INDEX_SNAPSHOT
    assert INDEX_SNAPSHOT == ("SPX", "COMP", "DJI", "RUT", "IWM", "VIX")
    from tapebasis import yh_access

    assert set(yh_access.INDEX_SYMBOLS) <= set(INDEX_SNAPSHOT)


def test_bloomberg_class_suffix_is_not_a_spelling():
    """``IWM:US`` must not teach the lookup that ``US`` means IWM."""
    assert canonical_instrument("BRK/B:US") is None
    assert canonical_instrument("AAPL:US") is None
    # A full Bloomberg id still lands on its row.
    assert canonical_instrument("SPX:IND") == "SPX"
    assert canonical_instrument("GC1:COM") == "GC1!"


def test_instrument_row_returns_a_copy():
    """A caller must not be able to mutate the registry."""
    row = instrument_row("SPX")
    assert row is not None and row["yahoo"] == "^GSPC"
    row["yahoo"] = "mutated"
    assert instrument_row("SPX")["yahoo"] == "^GSPC"


def test_alias_table_never_names_a_missing_row():
    """An alias that points nowhere would send the caller to a dead key."""
    for alias, target in _ALIASES_LOWER.items():
        assert target in INSTRUMENTS, f"alias {alias} points at missing row {target}"
