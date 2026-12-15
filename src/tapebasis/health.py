"""Upstream health and schema-drift monitor.

Every market-comparison provider scrapes or calls an undocumented upstream
(finviz.com's HTML and unversioned JSON islands, TradingView's scanner and symbol
search, Yahoo's chart API, stockanalysis.com's quote API). Any of them can change
a path, a JSON key or a status code without notice. When that happens, tools start
failing or silently returning zeros. Equibles instead uses documented,
authenticated REST and has a separate local configuration probe.

This module probes each upstream directly and classifies the result. Most probes
are independent of the provider code paths. Investing reuses only its TLS-aware
search and page access because plain ``httpx`` cannot establish the required
browser fingerprint; that local probe still independently asserts the exact
NVDA identity and quote timestamp contract.

``OK``        HTTP status and payload shape match the recorded baseline.
``DRIFT``     The upstream answered, but the status/shape no longer matches the
              baseline (renamed field, moved route, changed marker). Data may
              still be served, but every response warns about it.
``DOWN``      Timeout, connection error or 5xx. The provider is unavailable.
``UNKNOWN``   Not probed yet (process just started).

The monitor runs in the background at a fixed interval and caches results, so
tool calls only read memory. :func:`tapebasis_health` forces a fresh probe.

Baselines are persisted to a JSON file so drift is detected *across restarts*:
the first successful probe records the shape, later probes compare against it.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

import httpx

from .providers_state import PROVIDER_ORDER, ProviderError
from .ratelimit import call as paced_call
from .utils import BROWSER_UA

TRADINGVIEW = "TRADINGVIEW"
FINVIZ = "FINVIZ"
YAHOO = "YAHOO"
SA = "SA"
EQUIBLES = "EQUIBLES"
INVESTING = "INVESTING"

#: Providers probed with the generic :mod:`httpx` request path below. Bloomberg
#: and Investing are absent because their sites gate on the TLS fingerprint.
#: Equibles instead has a quota-free local configuration check. Keeping this
#: transport-specific set separate from the monitored set avoids treating a
#: browser-fingerprinted local probe as though it used plain HTTP.
PLAIN_HTTP_PROVIDERS: tuple[str, ...] = tuple(
    p for p in PROVIDER_ORDER if p not in {"BLOOMBERG", "INVESTING", "EQUIBLES"}
)

#: Every monitored reconciliation leg. Bloomberg remains excluded because its
#: TLS gate needs a browser probe this monitor does not yet provide. Equibles
#: has its own local configuration result appended to the summary separately.
MONITORED_PROVIDERS: tuple[str, ...] = tuple(
    p for p in PROVIDER_ORDER if p not in {"BLOOMBERG", "EQUIBLES"}
)

#: Backward-compatible plain-HTTP set, excluding the Investing TLS-aware route.
PROVIDERS = PLAIN_HTTP_PROVIDERS

STATUS_OK = "OK"
STATUS_DRIFT = "DRIFT"
STATUS_DOWN = "DOWN"
STATUS_UNKNOWN = "UNKNOWN"
STATUS_NOT_CONFIGURED = "NOT_CONFIGURED"

DEFAULT_INTERVAL = float(os.environ.get("TAPEBASIS_HEALTH_INTERVAL", "300"))
DEFAULT_TTL = float(os.environ.get("TAPEBASIS_HEALTH_TTL", "60"))
PROBE_TIMEOUT = float(os.environ.get("TAPEBASIS_HEALTH_TIMEOUT", "12"))
DEFAULT_STATE_PATH = os.path.join(
    os.path.expanduser("~"), ".tapebasis", "health_state.json"
)


def state_path() -> str:
    """Resolve the baseline file each time.

    Read dynamically (not at import) so a deployment can point
    ``TAPEBASIS_HEALTH_STATE`` at a mounted volume, and so tests never touch
    the real home directory.
    """
    return os.environ.get("TAPEBASIS_HEALTH_STATE") or DEFAULT_STATE_PATH

#: ``BROWSER_UA`` is imported above from :mod:`tapebasis.utils`, so every probe
#: presents the exact identity the real requests present. It lived here first;
#: the import keeps the name on ``tapebasis.health`` for existing callers.

#: The chart payload fields ``yh_access`` builds a quote from. Listed once
#: because the three Yahoo probes assert the same contract on three different
#: tickers.
_YAHOO_CHART_FIELDS: tuple[str, ...] = (
    "meta",
    "symbol",
    "regularMarketPrice",
    "regularMarketTime",
    "regularMarketDayHigh",
    "regularMarketDayLow",
    "regularMarketVolume",
    "regularMarketOpen",
    "previousClose",
    "chartPreviousClose",
    "fiftyTwoWeekHigh",
    "fiftyTwoWeekLow",
    "shortName",
    "currency",
    "marketState",
    "timestamp",
    "quote",
    "close",
)


# ── Schema fingerprints ──────────────────────────────────────────────────────


def key_paths(payload: Any, *, limit: int = 200) -> list[str]:
    """Stable, sorted list of dotted key paths in a JSON payload."""
    found: set[str] = set()

    def walk(node: Any, prefix: str) -> None:
        if len(found) >= limit:
            return
        if isinstance(node, dict):
            for key, value in node.items():
                path = f"{prefix}.{key}" if prefix else str(key)
                found.add(path)
                walk(value, path)
        elif isinstance(node, list):
            if node:
                walk(node[0], f"{prefix}[]")

    walk(payload, "")
    return sorted(found)[:limit]


def fingerprint(paths: Iterable[str]) -> str:
    joined = "\n".join(sorted(paths))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


@dataclass
class Probe:
    """One independent check of one upstream endpoint."""

    id: str
    provider: str
    description: str
    url: str
    method: str = "GET"
    #: Markers that must appear in the response body (HTML probes).
    markers: tuple[str, ...] = ()
    #: Dotted keys that must exist in the decoded JSON (JSON probes).
    required_keys: tuple[str, ...] = ()
    #: Key *prefixes* whose removal is real drift. A probe that compares the
    #: whole payload shape reports a removed key nobody reads as an outage: two
    #: cosmetic upstream removals (``COMP.premarketProxyTicker`` and
    #: ``data.epv``) made every response ``degraded: true`` for as long as the
    #: process lived, which trains a reader to ignore the warning. Only the
    #: fields the server actually reads belong here; an added key is never
    #: drift either way, because a superset cannot break a parser.
    watched_keys: tuple[str, ...] = ()
    json_body: dict[str, Any] | None = None
    headers: dict[str, str] | None = None
    #: Only these HTTP statuses count as healthy.
    expect_status: tuple[int, ...] = (200,)


def _has_key(payload: Any, dotted: str) -> bool:
    """True when a dotted path exists, supporting list indices (``data.0.d``).

    ``[]`` means "first element of the list" and a bare integer is a list
    index, so a probe can assert on ``data.0.d`` for a scanner response whose
    ``data`` member is an array.
    """
    current = payload
    for part in dotted.split("."):
        if isinstance(current, dict):
            if part not in current:
                return False
            current = current[part]
        elif isinstance(current, list):
            if part == "[]":
                if not current:
                    return False
                current = current[0]
            elif part.lstrip("-").isdigit():
                index = int(part)
                if not -len(current) <= index < len(current):
                    return False
                current = current[index]
            else:
                return False
        else:
            return False
    return True


def watched_shape(payload: Any, watched: tuple[str, ...]) -> set[str]:
    """The names in *payload* that this server reads, as a flat set.

    Deliberately coarser than :func:`key_paths`. A watched name is compared at
    any depth, because the same field sits at different depths per endpoint: a
    scanner row is ``data[0].d`` while a quote object is ``data.p``. What the
    check answers is "is the field this parser reads still somewhere in the
    payload", which is the invariant that actually breaks a tool, and it does so
    without recording a depth per provider that would have to be maintained
    separately.

    The matching is exact on the key itself: a watched ``close`` matches
    ``indicators.quote[].close`` and does not match ``closes`` or
    ``chartPreviousClose``.

    Args:
        payload: The decoded JSON body.
        watched: Field names the server reads.

    Returns:
        The subset of *watched* present in the payload.
    """
    if not watched:
        return set()
    wanted = set(watched)
    found: set[str] = set()

    def walk(node: Any) -> None:
        if not wanted - found:
            return
        if isinstance(node, dict):
            for key, value in node.items():
                if key in wanted:
                    found.add(key)
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    return found


def _probes() -> list[Probe]:
    """The upstream contract this server depends on.

    Each probe maps to a concrete place in the provider code:
    ``finviz.core.services.finviz_client`` / ``quote_service`` /
    ``market_service``, ``providers.tradingview.native`` (scanner + chart
    websocket), ``yh_access`` (Yahoo chart API), ``sa_access`` (StockAnalysis
    quote API) and ``bb_access`` (Bloomberg, which has no probe because it gates
    on the TLS fingerprint: an httpx probe there would report a false outage).
    Investing has a local fingerprint-aware probe instead of an httpx row. It
    shares the provider's page cache and does not repeat a real page or search
    fetch made by another probe.

    A probe must exercise the endpoint the provider code actually uses, on the
    provider that uses it. Yahoo used to be probed under TRADINGVIEW because the
    TradingView leg proxied it; that hid a whole provider outage, so it is now
    its own row.
    """
    return [
        # ── Finviz ──────────────────────────────────────────────────────────
        Probe(
            id="finviz.indices_api",
            provider=FINVIZ,
            description="finviz.com /api/indices_data JSON island",
            url="https://finviz.com/api/indices_data",
            headers={"User-Agent": BROWSER_UA, "Accept": "application/json, text/plain, */*"},
            required_keys=("DJI", "SPX", "COMP"),
            # Exactly the members ``market_service.get_market_indices`` reads.
            # The island also carries presentation keys the server never looks
            # at; their removal is not this server's outage.
            watched_keys=(
                "lastClose", "prevClose", "perfDayUsd", "perfDayPct",
                "lastOpen", "lastHigh", "lastLow", "lastDate",
                "afterClose", "afterChange",
                "date", "open", "high", "low", "close", "volume",
            ),
        ),
        Probe(
            id="finviz.quote_html",
            provider=FINVIZ,
            description="finviz.com /stock?t=AAPL rendered snapshot table",
            url="https://finviz.com/stock?t=AAPL&ta=1&p=d",
            headers={"User-Agent": BROWSER_UA, "Accept": "text/html,application/xhtml+xml"},
            # Every marker is a field the server now serves, not just page
            # scaffolding: the snapshot table, the classification chips (sector /
            # industry / country / exchange) and the revenue-breakdown island.
            markers=(
                "js-snapshot-table",
                "quote-header_category",
                "income-breakdown-init-data",
            ),
        ),
        Probe(
            id="finviz.news_api",
            provider=FINVIZ,
            description="finviz.com /api/news/quote/AAPL news island",
            url="https://finviz.com/api/news/quote/AAPL",
            headers={"User-Agent": BROWSER_UA, "Accept": "application/json, text/plain, */*"},
            required_keys=("html",),
            watched_keys=("html",),
        ),
        # ── TradingView (native) ────────────────────────────────────────────
        Probe(
            id="tradingview.scanner_api",
            provider=TRADINGVIEW,
            description="scanner.tradingview.com global scan (quotes/fundamentals)",
            url="https://scanner.tradingview.com/global/scan",
            method="POST",
            headers={"Content-Type": "application/json", "User-Agent": BROWSER_UA},
            json_body={
                "symbols": {"tickers": ["OANDA:XAUUSD", "NASDAQ:AAPL"]},
                "columns": ["name", "close", "change", "update_time"],
            },
            required_keys=("totalCount", "data.0.d"),
            # The scanner is read through a fixed column list, so the row
            # columns are where a rename would break every quote.
            watched_keys=("totalCount", "d", "s"),
        ),
        Probe(
            id="tradingview.symbol_search",
            provider=TRADINGVIEW,
            description="symbol-search.tradingview.com v3 (dynamic symbol resolution)",
            url=(
                "https://symbol-search.tradingview.com/symbol_search/v3/"
                "?text=XAUUSD&hl=1&exchange=&lang=en&search_type=&domain=production&sort_by_country=US"
            ),
            headers={"User-Agent": BROWSER_UA, "Origin": "https://www.tradingview.com"},
            required_keys=("symbols",),
            watched_keys=("symbol", "exchange"),
        ),
        # ── Yahoo Finance ───────────────────────────────────────────────────
        Probe(
            id="yahoo.chart_api",
            provider=YAHOO,
            description="query1.finance.yahoo.com chart API (quotes/OHLCV)",
            url="https://query1.finance.yahoo.com/v8/finance/chart/AAPL?interval=1d&range=5d",
            headers={"User-Agent": BROWSER_UA, "Accept": "application/json"},
            required_keys=("chart.result.0.meta", "chart.result.0.timestamp"),
            watched_keys=_YAHOO_CHART_FIELDS,
        ),
        Probe(
            id="yahoo.chart_fx",
            provider=YAHOO,
            description="Yahoo chart API for an FX pair (the EURUSD=X resolution path)",
            url="https://query1.finance.yahoo.com/v8/finance/chart/EURUSD%3DX?interval=1d&range=5d",
            headers={"User-Agent": BROWSER_UA, "Accept": "application/json"},
            required_keys=("chart.result.0.meta", "chart.result.0.timestamp"),
            watched_keys=_YAHOO_CHART_FIELDS,
        ),
        Probe(
            id="yahoo.chart_crypto",
            provider=YAHOO,
            description="Yahoo chart API for a crypto pair (the BTC-USD resolution path)",
            url="https://query1.finance.yahoo.com/v8/finance/chart/BTC-USD?interval=1d&range=5d",
            headers={"User-Agent": BROWSER_UA, "Accept": "application/json"},
            required_keys=("chart.result.0.meta", "chart.result.0.timestamp"),
            watched_keys=_YAHOO_CHART_FIELDS,
        ),
        # ── Equibles: local configuration only, no quota-bearing request ───
        Probe(
            id="equibles.api_key",
            provider=EQUIBLES,
            description="Equibles API-key presence and last real quota state (local)",
            url="local:equibles-key-and-quota",
        ),
        # ── Investing: TLS-aware search and quote page ─────────────────────
        Probe(
            id="investing.quote_html",
            provider=INVESTING,
            description="investing.com NVDA search and browser-fingerprinted quote page (local)",
            url="local:investing-quote",
        ),
        # ── StockAnalysis ───────────────────────────────────────────────────
        Probe(
            id="sa.quote_api",
            provider=SA,
            description="stockanalysis.com quote API (US equities and ETFs)",
            url="https://stockanalysis.com/api/quotes/s/aapl",
            headers={"User-Agent": BROWSER_UA, "Accept": "application/json"},
            # ``data.p`` is the price field every shaped reading is built from:
            # if the route moves or the envelope is renamed, this fires instead
            # of the leg silently reporting "no price" forever. The sibling
            # ``status`` is an HTTP-style integer, so it is not part of the path.
            required_keys=("data.p",),
            # Exactly what ``sa_access.shape_quote`` reads. The quote object also
            # carries fields this server never looks at (``epv`` among them);
            # losing one of those is not this server's outage.
            watched_keys=(
                "p", "cl", "cp", "c", "o", "h", "l", "v", "h52", "l52",
                "ts", "ms", "ex", "td", "ep", "e", "es", "ec", "ecp", "ets",
            ),
        ),
    ]


# ── Result model ─────────────────────────────────────────────────────────────


@dataclass
class ProbeResult:
    id: str
    provider: str
    description: str
    url: str
    status: str = STATUS_UNKNOWN
    http_status: int | None = None
    latency_ms: float | None = None
    checked_at: float | None = None
    message: str = ""
    missing: list[str] = field(default_factory=list)
    shape_hash: str | None = None
    baseline_hash: str | None = None
    #: Fingerprint of the watched fields only (see
    #: :attr:`Probe.watched_keys`), which is what drift is judged on for a JSON
    #: probe. ``None`` for an HTML probe, which judges markers directly.
    watched_hash: str | None = None
    #: The watched field names found in this payload, so a reader can see what
    #: the verdict was actually judged on.
    watched: list[str] = field(default_factory=list)
    drift: bool = False
    down: bool = False

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        if self.checked_at:
            payload["checked_at"] = time.strftime(
                "%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.checked_at)
            )
        return payload


def _load_state() -> dict[str, Any]:
    try:
        with open(state_path(), "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def _save_state(state: dict[str, Any]) -> None:
    path = state_path()
    try:
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        tmp = f"{path}.tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(state, handle, indent=1, sort_keys=True)
        os.replace(tmp, path)
    except OSError:
        # Health bookkeeping must never take the server down.
        pass


class HealthMonitor:
    """Runs the probes, tracks drift, and exposes a cached summary."""

    def __init__(self, probes: Iterable[Probe] | None = None) -> None:
        self.probes = list(probes if probes is not None else _probes())
        self.results: dict[str, ProbeResult] = {}
        self._state = _load_state()
        self._last_run: float = 0.0
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self.interval = DEFAULT_INTERVAL
        self.ttl = DEFAULT_TTL
        self.enabled = os.environ.get("TAPEBASIS_HEALTH_ENABLED", "true").lower() != "false"

    # ── baseline ────────────────────────────────────────────────────────────
    def _baseline(self, probe_id: str) -> dict[str, Any] | None:
        return self._state.get("baselines", {}).get(probe_id)

    def _record_baseline(
        self,
        probe_id: str,
        shape_hash: str,
        keys: list[str],
        watched: set[str] | None = None,
    ) -> None:
        """Store the shape a probe is compared against, and persist it.

        Both fingerprints are kept: the whole-payload one for the record (it is
        what the state file has always held, and it is useful when diagnosing a
        rename), and the watched-field one, which is what a JSON probe actually
        judges drift on.
        """
        entry: dict[str, Any] = {
            "shape_hash": shape_hash,
            "keys": keys,
            "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        if watched is not None:
            entry["watched"] = sorted(watched)
            entry["watched_hash"] = fingerprint(watched)
        self._state.setdefault("baselines", {})[probe_id] = entry
        _save_state(self._state)

    def accept_baseline(self) -> dict[str, Any]:
        """Re-record every current probe result as the new baseline.

        Drift is only cleared by accepting the shape the upstream serves now.
        Without this the verdict was permanent: an intentional upstream change
        that the parser already handles kept reporting ``DRIFT``, and the only
        way out was deleting the state file by hand.

        Accepting is a decision, not a convenience: it says "the current payload
        is correct and the difference was cosmetic or already adapted to". A
        probe currently ``DOWN`` has no shape to record and keeps its old
        baseline.

        Returns:
            ``{"accepted": [probe ids], "skipped": [probe ids]}`` so the caller
            can report exactly what changed.
        """
        accepted: list[str] = []
        skipped: list[str] = []
        for probe_id, result in self.results.items():
            if result.down or result.status == STATUS_DOWN or not result.checked_at:
                skipped.append(probe_id)
                continue
            stored = (self._state.get("baselines", {}).get(probe_id) or {})
            shape_hash = result.shape_hash or stored.get("shape_hash") or fingerprint([probe_id])
            keys = list(stored.get("keys") or [])
            # The watched set is the *current* payload's, not the old baseline's:
            # accepting a shape means agreeing that the fields present now are the
            # ones that matter. Copying the old set forward would keep reporting
            # the very removal the caller just accepted.
            watched = set(result.watched) if result.watched_hash else None
            self._record_baseline(probe_id, shape_hash, keys, watched)
            result.status = STATUS_OK
            result.drift = False
            result.message = "baseline accepted"
            accepted.append(probe_id)
        self._state["last_run"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        _save_state(self._state)
        return {"accepted": accepted, "skipped": skipped}

    # ── probing ─────────────────────────────────────────────────────────────
    async def _investing_quote_probe(self, result: ProbeResult) -> ProbeResult:
        """Populate and return the result for the exact NVDA Investing quote.

        The provider's cached search and page access avoid duplicate upstream
        calls. A wrong identity, missing timestamp, schema error or absent
        quote is DRIFT; transport and other failures are DOWN.
        """
        from . import investing_access

        expected = {
            "instrument_id": 6497,
            "symbol": "NVDA",
            "exchange": "NASDAQ",
            "currency": "USD",
            "asset_class": "stock",
        }
        started = time.monotonic()
        result.checked_at = time.time()
        try:
            rows = await investing_access.search("NVDA")
            identity = next(
                (
                    row for row in rows
                    if row.get("id") == 6497
                    and row.get("symbol") == "NVDA"
                    and row.get("exchange_short_name") == "NASDAQ"
                    and row.get("currency_code") == "USD"
                    and row.get("client_type") == "stock"
                ),
                None,
            ) if isinstance(rows, list) else None
            if identity is None:
                result.status = STATUS_DRIFT
                result.drift = True
                result.missing = ["instrument_identity"]
                result.message = (
                    "search('NVDA') returned no exact NVDA/NASDAQ/USD/stock "
                    "match with id 6497; instrument resolution drifted"
                )
                return result
            expected = investing_access.instrument_identity(identity)
            if expected is None:
                result.status = STATUS_DRIFT
                result.drift = True
                result.missing = ["native_quote_identity"]
                result.message = (
                    "the exact NVDA search hit has no usable native quote path "
                    "or complete supported identity"
                )
                return result
            html = await investing_access._fetch_html(
                expected["source"], "quote:6497"
            )
            state = investing_access._state(html)
            shaped = investing_access.shape_quote(state, expected)
            result.latency_ms = round((time.monotonic() - started) * 1000, 1)
            result.watched = [
                "instrument_id", "symbol", "exchange", "currency",
                "price_timestamp",
            ]
            mismatches = [
                f"{field}={shaped.get(field)!r}, expected {value!r}"
                for field, value in {
                    "instrument_id": identity["id"],
                    "symbol": identity["symbol"],
                    "exchange": identity["exchange_short_name"],
                    "currency": identity["currency_code"],
                }.items()
                if not str(shaped.get(field) or "").strip()
                or shaped.get(field) != value
            ]
            if mismatches:
                result.status = STATUS_DRIFT
                result.drift = True
                result.missing = [field.split("=", 1)[0] for field in mismatches]
                result.message = "quote identity mismatch: " + "; ".join(mismatches)
                return result
            if not shaped.get("price_timestamp"):
                result.status = STATUS_DRIFT
                result.drift = True
                result.missing = ["price_timestamp"]
                result.message = (
                    "shaped NVDA quote has no price timestamp; "
                    "the quote-time schema may have changed"
                )
                return result
            result.status = STATUS_OK
            result.message = (
                "NVDA/NASDAQ/USD, instrument 6497 and price timestamp verified"
            )
        except Exception as exc:  # noqa: BLE001 - a probe failure is report data
            result.latency_ms = round((time.monotonic() - started) * 1000, 1)
            no_data = type(exc).__name__ in {"NoDataQuote", "NoDataError"}
            if no_data or (
                isinstance(exc, ProviderError) and exc.code == "SCHEMA_DRIFT"
            ):
                result.status = STATUS_DRIFT
                result.drift = True
                result.message = f"{type(exc).__name__}: {exc}"
            else:
                result.status = STATUS_DOWN
                result.down = True
                result.message = f"{type(exc).__name__}: {exc}"
        return result

    async def _probe(self, probe: Probe, client: httpx.AsyncClient) -> ProbeResult:
        """Run one probe, paced and bounded by that provider's limiter.

        The probes used to be gathered all at once on a private client, which
        bypassed every pacing rule this server otherwise enforces: three Yahoo
        probes went out simultaneously against a limiter configured for one
        request per second and one in flight, on the same provider the rest of
        the code paces precisely because it answers 429 to a burst. A probe
        round costs 300 s of wall clock; it has no reason to be fast, and every
        reason to look like a well-behaved client.

        Returns:
            The probe's result. Failures are recorded, never raised, so one
            broken endpoint cannot hide the verdict for the others.
        """
        result = ProbeResult(
            id=probe.id,
            provider=probe.provider,
            description=probe.description,
            url=probe.url,
        )
        if probe.url == "local:investing-quote":
            return await self._investing_quote_probe(result)
        if probe.id == "equibles.api_key":
            # An upstream health request would count against the very daily
            # allowance this report helps preserve. Configuration and the last
            # real request's public quota headers are enough until a tool call.
            from . import eq_access
            from .ratelimit import limiter

            paced = limiter(EQUIBLES)
            quota = getattr(paced, "equibles_quota", {})
            result.checked_at = time.time()
            if not eq_access.api_key():
                result.status = STATUS_NOT_CONFIGURED
                result.message = "TAPEBASIS_EQUIBLES_API_KEY is not set; no upstream request was made"
            else:
                result.status = STATUS_OK
                result.message = (
                    "API key is configured; actual access is verified only by an explicit tool call"
                    if not quota else f"Last real API response quota: {quota}"
                )
            result.watched = ["access=actual plan response", f"quota={quota}"]
            return result
        started = time.monotonic()

        async def _once() -> httpx.Response:
            return await client.request(
                probe.method,
                probe.url,
                headers=probe.headers,
                json=probe.json_body,
                timeout=PROBE_TIMEOUT,
                follow_redirects=True,
            )

        try:
            response = await paced_call(probe.provider, _once)
            result.latency_ms = round((time.monotonic() - started) * 1000, 1)
            result.http_status = response.status_code
            result.checked_at = time.time()
        except Exception as exc:  # noqa: BLE001 - probe failures are data
            result.status = STATUS_DOWN
            result.down = True
            result.message = f"{type(exc).__name__}: {exc}"
            result.checked_at = time.time()
            return result

        if response.status_code not in probe.expect_status:
            result.status = STATUS_DOWN
            result.down = True
            result.message = (
                f"HTTP {response.status_code} (expected {probe.expect_status}); "
                "the endpoint may have moved"
            )
            return result

        body = response.text

        # HTML marker probes
        if probe.markers:
            missing = [m for m in probe.markers if m not in body]
            result.missing = missing
            if missing:
                result.status = STATUS_DRIFT
                result.drift = True
                result.message = (
                    "response no longer contains "
                    + ", ".join(repr(m) for m in missing)
                    + ": finviz likely changed the page markup"
                )
            else:
                result.status = STATUS_OK
            return result

        # JSON shape probes
        try:
            payload = response.json()
        except ValueError:
            result.status = STATUS_DRIFT
            result.drift = True
            result.message = "response is no longer valid JSON; the endpoint may have moved"
            return result

        missing = [key for key in probe.required_keys if not _has_key(payload, key)]
        result.missing = missing
        keys = key_paths(payload)
        watched = watched_shape(payload, probe.watched_keys)
        result.watched = sorted(watched)
        result.shape_hash = fingerprint(keys)
        result.watched_hash = fingerprint(watched) if probe.watched_keys else None

        baseline = self._baseline(probe.id)
        result.baseline_hash = baseline["shape_hash"] if baseline else None

        if missing:
            result.status = STATUS_DRIFT
            result.drift = True
            result.message = (
                "missing expected key(s) "
                + ", ".join(repr(k) for k in missing)
                + ": upstream API/schema changed"
            )
            return result

        if baseline is None:
            self._record_baseline(probe.id, result.shape_hash, keys, watched)
            result.status = STATUS_OK
            result.message = "baseline recorded"
            return result

        if probe.watched_keys:
            # Only a field the server reads can be this server's outage. An
            # upstream that drops a key nobody looks at is still serving every
            # number here, and reporting it as drift made every response
            # ``degraded`` for the life of the process.
            gone = sorted(set(baseline.get("watched") or []) - watched)
            if gone:
                result.status = STATUS_DRIFT
                result.drift = True
                result.message = (
                    "watched field(s) no longer in the payload ("
                    + ", ".join(gone[:6])
                    + "): upstream API/schema changed"
                )
            else:
                result.status = STATUS_OK
            return result

        if baseline["shape_hash"] != result.shape_hash:
            added = sorted(set(keys) - set(baseline.get("keys", [])))
            removed = sorted(set(baseline.get("keys", [])) - set(keys))
            result.status = STATUS_DRIFT
            result.drift = True
            detail = []
            if removed:
                detail.append(f"removed: {', '.join(removed[:6])}")
            if added:
                detail.append(f"added: {', '.join(added[:6])}")
            result.message = (
                "payload shape changed since baseline"
                + (f" ({'; '.join(detail)})" if detail else "")
                + ": upstream schema drifted"
            )
            return result

        result.status = STATUS_OK
        return result

    async def run_once(self, *, force: bool = False) -> dict[str, ProbeResult]:
        """Probe every endpoint once (serialised; concurrent callers share).

        Each probe goes through its provider's limiter, so a round is paced the
        way the rest of the server is: Yahoo's three probes are spread a second
        apart and never overlap. The round is therefore slower than an unpaced
        gather and costs nothing on the request path, which only reads the
        cached verdict.
        """
        async with self._lock:
            if not force and (time.monotonic() - self._last_run) < self.ttl:
                return dict(self.results)
            async with httpx.AsyncClient(http2=False) as client:
                results = await asyncio.gather(
                    *(self._probe(probe, client) for probe in self.probes)
                )
            self.results = {r.id: r for r in results}
            self._last_run = time.monotonic()
            self._state["last_run"] = time.strftime(
                "%Y-%m-%dT%H:%M:%SZ", time.gmtime()
            )
            _save_state(self._state)
            return dict(self.results)

    # ── background loop ─────────────────────────────────────────────────────
    async def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(self._loop(), name="tapebasis-health")

    def ensure_started(self) -> None:
        """Start the background loop if it is not running and a loop exists.

        FastMCP's streamable-HTTP app hardcodes its own Starlette lifespan
        (``lambda app: self.session_manager.run()``), so an ``lifespan=`` passed
        to :class:`FastMCP` is silently ignored on that transport. Without this,
        the monitor would never start in the Docker/HTTP deployment. Tool calls
        and the ``/health`` route are all inside the event loop, so they can
        start it on first use.

        Safe to call repeatedly, and a no-op outside a running loop or when the
        monitor is disabled.
        """
        if self._task is not None or not self.enabled:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._task = loop.create_task(self._loop(), name="tapebasis-health")

    async def _loop(self) -> None:
        # First pass early so the first user request already sees a verdict.
        await asyncio.sleep(2)
        while True:
            try:
                await self.run_once(force=True)
            except Exception:  # noqa: BLE001 - keep the loop alive
                pass
            await asyncio.sleep(self.interval)

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._task = None

    # ── read side ───────────────────────────────────────────────────────────
    def stale(self) -> bool:
        return not self.results or (time.monotonic() - self._last_run) > self.interval

    def provider_status(self, provider: str) -> str:
        rows = [r for r in self.results.values() if r.provider == provider]
        if not rows:
            return STATUS_UNKNOWN
        if any(r.status == STATUS_DOWN for r in rows):
            return STATUS_DOWN
        if any(r.status == STATUS_DRIFT for r in rows):
            return STATUS_DRIFT
        if any(r.status == STATUS_NOT_CONFIGURED for r in rows):
            return STATUS_NOT_CONFIGURED
        return STATUS_OK

    def degraded(self) -> bool:
        return any(r.status in (STATUS_DRIFT, STATUS_DOWN) for r in self.results.values())

    def issues(self) -> list[dict[str, Any]]:
        """Drift/down events, newest upstream change first."""
        rows = [r for r in self.results.values() if r.status in (STATUS_DRIFT, STATUS_DOWN)]
        rows.sort(key=lambda r: (r.status != STATUS_DRIFT, r.id))
        return [
            {
                "provider": r.provider,
                "probe": r.id,
                "status": r.status,
                "url": r.url,
                "message": r.message,
                "missing": r.missing,
                "http_status": r.http_status,
            }
            for r in rows
        ]

    def warnings_for(self, providers: Iterable[str]) -> list[str]:
        """Return drift warnings for explicitly named providers or ``ALL`` only."""
        self.ensure_started()
        wanted = {str(p).upper() for p in providers}
        # ``ALL`` in a scoped call means "every provider this response touched";
        # it must not silently widen to providers that were not asked.
        # An empty scope is deliberately empty; global reports name ``ALL``.
        wildcard = "ALL" in wanted
        return [
            f"{issue['provider']} health {issue['status']} on {issue['probe']}: {issue['message']}"
            for issue in self.issues()
            if wildcard or issue["provider"] in wanted
        ]

    def summary(self) -> dict[str, Any]:
        self.ensure_started()
        from .ratelimit import snapshot as limiter_snapshot

        try:
            limiters = limiter_snapshot()
        except Exception:  # noqa: BLE001 - health must never fail the call
            limiters = {}
        return {
            "providers": {
                provider: self.provider_status(provider)
                for provider in (*MONITORED_PROVIDERS, EQUIBLES)
            },
            "degraded": self.degraded(),
            "issues": self.issues(),
            "probes": [r.to_dict() for r in self.results.values()],
            # Per-provider pacing/cooldown state. A provider that is OK but
            # cooling down is still serving slowly, and an agent needs to know
            # that before it retries.
            "rate_limits": limiters,
            # Bloomberg has no safe HTTP health probe. Its real request circuit
            # supplements, never becomes, global cross-provider degradation.
            "bloomberg_circuit": _provider_circuit("BLOOMBERG"),
            "last_run_epoch": self._last_run or None,
            "state_path": state_path(),
            "interval_seconds": self.interval,
            "monitor_running": self._task is not None and not self._task.done(),
        }


def _provider_circuit(provider: str) -> dict[str, Any] | None:
    """Return a request-observed circuit without importing optional providers globally."""
    if provider == "BLOOMBERG":
        from .bb_access import breaker_state

        return breaker_state()
    return None


#: Process-wide monitor. ``server.py`` starts it; tools read from it.
MONITOR = HealthMonitor()
