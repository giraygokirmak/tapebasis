"""
Futures Service, TradingView futures market data via native scanner HTTP JSON.

Covers CME, COMEX, NYMEX, CBOT, and optionally ICE/EUREX.
"""
from __future__ import annotations

from typing import Any

from .scanner_http import Query
from .screener_provider import _scan_with_retry


def _futures_query():
    """Build a query targeting the TradingView *futures* scanner.

    The native adapter explicitly targets the ``futures`` scanner. It carries
    no stock preset or hidden ``filter2``; only this module's exchange and
    volume filters are sent. The old package's implicit stock filtering is
    therefore excluded rather than compensated for by a version pin.
    """
    return Query().set_markets("futures")


# Exchanges grouped by category for filtering
US_FUTURES_EXCHANGES = ["CME", "COMEX", "NYMEX", "CBOT"]
ALL_FUTURES_EXCHANGES = ["CME", "COMEX", "NYMEX", "CBOT", "ICEEUR", "ICESG", "EUREX"]

# Well-known front-month continuous contract symbols
FUTURES_WATCHLIST: dict[str, list[str]] = {
    "equity_index": [
        "CME_MINI:ES1!", "CME_MINI:NQ1!", "CME_MINI:RTY1!", "CBOT_MINI:YM1!",
        "CME_MINI:EMD1!", "CME:NKD1!",
    ],
    "energy": [
        "NYMEX:CL1!", "NYMEX:NG1!", "NYMEX:HO1!", "NYMEX:RB1!",
        "NYMEX:MCL1!", "ICEEUR:BRN1!",
    ],
    "metals": [
        "COMEX:GC1!", "COMEX:SI1!", "COMEX:HG1!", "NYMEX:PL1!",
        "NYMEX:PA1!", "COMEX:ALI1!", "COMEX:ZNC1!",
    ],
    "agriculture": [
        "CBOT:ZC1!", "CBOT:ZW1!", "CBOT:ZS1!", "CBOT:ZL1!",
        "CBOT:ZM1!", "CME:LE1!", "CME:HE1!",
    ],
    "rates": [
        "CBOT:ZN1!", "CBOT:ZF1!", "CBOT:ZT1!", "CBOT:ZB1!",
        "CBOT:TN1!", "CBOT:UB1!", "CME:SR31!",
    ],
    "forex": [
        "CME:6E1!", "CME:6B1!", "CME:6J1!", "CME:6A1!",
        "CME:6C1!", "CME:6S1!",
    ],
    "crypto_futures": [
        "CME:BTC1!", "CME:MBT1!", "CME:ETH1!", "CME:MET1!",
    ],
}

_SCREENER_COLS = [
    "name", "description", "close", "open", "high", "low",
    "volume", "change", "change_abs", "currency", "exchange",
]

# The native HTTP adapter supplies a bounded timeout on every request.


def _build_query(exchanges: list[str], volume_min: int = 0, limit: int = 50):
    q = _futures_query()
    q = q.select(*_SCREENER_COLS)
    filters = [{"left": "exchange", "operation": "in_range", "right": exchanges}]
    if volume_min > 0:
        filters.append({"left": "volume", "operation": "greater", "right": volume_min})
    q.query["filter"] = filters
    q = q.limit(limit)
    return q


def _tickers_query(symbols: list[str]):
    """Query a fixed set of contracts by ticker (no exchange/volume filter)."""
    q = _futures_query()
    q = q.select(*_SCREENER_COLS)
    q.query["symbols"] = {"tickers": symbols}
    q.query.pop("filter", None)
    q = q.limit(len(symbols))
    return q


def get_futures_overview(
    category: str = "all",
    exchanges: str = "us",
    limit: int = 30,
    volume_min: int = 0,
) -> dict[str, Any]:
    """
    Top futures contracts sorted by volume.

    Args:
        category: all | equity_index | energy | metals | agriculture | rates | forex | crypto_futures
        exchanges: us (CME/COMEX/NYMEX/CBOT) | global (adds ICE/EUREX)
        limit: max rows
        volume_min: minimum volume filter
    """
    ex_list = ALL_FUTURES_EXCHANGES if exchanges.lower() == "global" else US_FUTURES_EXCHANGES

    # For a specific known category, query its contracts directly and rank them
    # by volume. A thinly-traded category (e.g. metals) often does NOT appear in
    # the top `limit` rows of an all-futures volume scan, so the old approach of
    # "scan everything, then filter by name" returned nothing, and then
    # silently fell back to the full unfiltered list, mislabeling unrelated
    # contracts under the requested category. Querying the category tickers is
    # both reliable and honest.
    if category != "all" and category in FUTURES_WATCHLIST:
        symbols = FUTURES_WATCHLIST[category]
        q = _tickers_query(symbols)
        q.query["sort"] = {"sortBy": "volume", "sortOrder": "desc"}
        count, df = _scan_with_retry(q)
        rows = df.to_dict("records")
        return {
            "category": category,
            "exchanges": ex_list,
            "total_available": count,
            "returned": len(rows),
            "contracts": rows,
        }

    # category == "all" (or unrecognized): broad volume scan across exchanges.
    q = _build_query(ex_list, volume_min=volume_min, limit=limit)
    q.query["sort"] = {"sortBy": "volume", "sortOrder": "desc"}
    count, df = _scan_with_retry(q)
    rows = df.to_dict("records")
    return {
        "category": category,
        "exchanges": ex_list,
        "total_available": count,
        "returned": len(rows),
        "contracts": rows,
    }


def get_futures_movers(
    direction: str = "gainers",
    exchanges: str = "us",
    limit: int = 20,
    volume_min: int = 10,
) -> dict[str, Any]:
    """Top futures gainers or losers by % change."""
    direction = direction.lower().strip()
    if direction not in ("gainers", "losers"):
        # A typo like "gainer" used to silently return LOSERS (any value
        # other than the literal "gainers" fell into the asc branch).
        return {"error": f"Unknown direction '{direction}'. Valid: gainers, losers"}
    ex_list = ALL_FUTURES_EXCHANGES if exchanges.lower() == "global" else US_FUTURES_EXCHANGES
    q = _build_query(ex_list, volume_min=volume_min, limit=limit)
    sort_order = "desc" if direction == "gainers" else "asc"
    q.query["sort"] = {"sortBy": "change", "sortOrder": sort_order}
    count, df = _scan_with_retry(q)
    return {
        "direction": direction,
        "total_available": count,
        "contracts": df.to_dict("records"),
    }


def get_futures_category_snapshot(category: str) -> dict[str, Any]:
    """
    Get quote for all well-known contracts in a specific category.

    Args:
        category: equity_index | energy | metals | agriculture | rates | forex | crypto_futures
    """
    symbols = FUTURES_WATCHLIST.get(category)
    if not symbols:
        valid = list(FUTURES_WATCHLIST.keys())
        return {"error": f"Unknown category '{category}'. Valid: {valid}"}

    q = _tickers_query(symbols)

    try:
        count, df = _scan_with_retry(q)
    except Exception as exc:
        # Do NOT silently fall back to an unrelated volume scan, that returns
        # contracts the caller never asked for, mislabeled under this category.
        # Surface the failure honestly instead.
        return {
            "category": category,
            "error": f"futures snapshot request failed: {exc}",
            "requested": symbols,
            "contracts": [],
        }

    return {
        "category": category,
        "requested": symbols,
        "returned": len(df),
        "contracts": df.to_dict("records"),
    }


def get_futures_watchlist() -> dict[str, Any]:
    """Return the full categorized futures watchlist with all front-month symbols."""
    return {
        "description": "Well-known continuous front-month futures contracts by category",
        "categories": FUTURES_WATCHLIST,
        "total_symbols": sum(len(v) for v in FUTURES_WATCHLIST.values()),
    }
