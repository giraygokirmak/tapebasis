"""Native TradingView scanner JSON over HTTPX, without a dataframe dependency.

Every query states its own market, columns, filters and bounds. No scanner
package is imported, and no other provider's observations are substituted.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
from typing import Any, Iterator

import httpx

from tapebasis.http_pool import DEFAULT_TIMEOUT
from tapebasis.ratelimit import limiter


class ScannerResult(list[dict[str, Any]]):
    """Expose scanner dictionaries through the legacy result iteration contract."""

    @property
    def empty(self) -> bool:
        """Return whether the scanner yielded no usable rows."""
        return not self

    def to_dict(self, orient: str = "records") -> list[dict[str, Any]]:
        """Return independent row dictionaries for the supported records orientation."""
        if orient != "records":
            raise ValueError("native scanner rows support only orient='records'")
        return [dict(row) for row in self]


class ScannerQuery:
    """Build and retrieve one explicit TradingView scanner JSON request."""

    def __init__(self, *, market: str | None = None, columns: tuple[str, ...] = ()) -> None:
        """Create an unsorted, bounded scanner request with no hidden filters."""
        self.market = market or "global"
        self.query: dict[str, Any] = {
            "filter": [],
            "options": {"lang": "en"},
            "symbols": {"query": {"types": []}, "tickers": []},
            "columns": list(columns),
            "ignore_unknown_fields": False,
            "range": [0, 50],
        }

    def set_markets(self, market: str) -> ScannerQuery:
        """Return a copy scoped to the supplied scanner market."""
        result = self._copy()
        result.market = market
        return result

    def select(self, *columns: str) -> ScannerQuery:
        """Return a copy requesting exactly the named scanner columns."""
        result = self._copy()
        result.query["columns"] = list(columns)
        return result

    def where(self, *filters: dict[str, Any]) -> ScannerQuery:
        """Return a copy with explicit upstream filters appended."""
        result = self._copy()
        result.query["filter"].extend(deepcopy(list(filters)))
        return result

    def set_tickers(self, *tickers: str | list[str]) -> ScannerQuery:
        """Return a copy constrained to qualified TradingView tickers."""
        if len(tickers) == 1 and isinstance(tickers[0], list):
            values = tickers[0]
        else:
            values = list(tickers)
        result = self._copy()
        result.query["symbols"]["tickers"] = list(values)
        return result

    def order_by(self, column: str, *, ascending: bool = True) -> ScannerQuery:
        """Return a copy with upstream column ordering."""
        result = self._copy()
        result.query["sort"] = {
            "sortBy": column,
            "sortOrder": "asc" if ascending else "desc",
        }
        return result

    def limit(self, count: int) -> ScannerQuery:
        """Return a copy with a positive exclusive scanner range endpoint.

        TradingView returns exactly ``second - first`` rows. A request for one
        row therefore uses ``[0, 1]``; the previously assumed inclusive range
        produced the rejected ``[0, 0]`` request.
        """
        result = self._copy()
        result.query["range"] = [0, max(1, int(count))]
        return result

    def _copy(self) -> ScannerQuery:
        """Return a query with independent mutable request objects."""
        result = ScannerQuery(market=self.market)
        result.query = deepcopy(self.query)
        return result

    def get_scanner_data_raw(self, cookies=None, **kwargs) -> dict[str, Any]:
        """Return the scanner's JSON object over one bounded, paced HTTP POST."""
        timeout = kwargs.pop("timeout", DEFAULT_TIMEOUT)
        asyncio.run(limiter("TRADINGVIEW").wait_turn())  # isolated thread event loop
        response = httpx.post(
            f"https://scanner.tradingview.com/{self.market}/scan",
            json=self.query,
            cookies=cookies,
            headers={"User-Agent": "tapebasis/1.0"},
            timeout=timeout,
            **kwargs,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            detail = payload.get("error") if isinstance(payload, dict) else None
            raise ValueError(
                "TradingView scanner returned an unexpected response shape"
                + (f": {detail}" if detail else "")
            )
        return payload

    def get_scanner_data(self, cookies=None, **kwargs) -> tuple[int, ScannerResult]:
        """Return the total count and dictionaries retaining qualified identities."""
        payload = self.get_scanner_data_raw(cookies=cookies, **kwargs)
        columns = self.query["columns"]
        rows = ScannerResult()
        for entry in payload["data"]:
            if not isinstance(entry, dict):
                continue
            values = entry.get("d")
            if not isinstance(values, list) or len(values) != len(columns):
                continue
            row = dict(zip(columns, values))
            row["ticker"] = entry.get("s")
            rows.append(row)
        total = int(payload.get("totalCount") or len(rows))
        return total, rows


Query = ScannerQuery


class ScannerColumn:
    """Build one native scanner filter without a package column helper."""

    def __init__(self, name: str) -> None:
        """Keep the exact upstream field name."""
        self.name = name

    def _condition(self, operation: str, value: Any) -> dict[str, Any]:
        """Return the upstream JSON representation of this comparison."""
        return {"left": self.name, "operation": operation, "right": value}

    def __eq__(self, value: Any) -> dict[str, Any]:  # type: ignore[override]
        """Return an exact-value scanner filter."""
        return self._condition("equal", value)

    def __ne__(self, value: Any) -> dict[str, Any]:  # type: ignore[override]
        """Return a not-equal scanner filter."""
        return self._condition("nequal", value)

    def __gt__(self, value: Any) -> dict[str, Any]:
        """Return a greater-than scanner filter."""
        return self._condition("greater", value)

    def __lt__(self, value: Any) -> dict[str, Any]:
        """Return a less-than scanner filter."""
        return self._condition("less", value)

    def has(self, values: list[Any]) -> dict[str, Any]:
        """Return an array-membership scanner filter."""
        return self._condition("has", values)


def col(name: str) -> ScannerColumn:
    """Return a native filter builder for the supplied scanner field."""
    return ScannerColumn(name)
