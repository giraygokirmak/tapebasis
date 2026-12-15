"""tapebasis, one MCP server that cross-checks independent market-data providers.

Run over stdio (default) or streamable HTTP::

    tapebasis                       # stdio
    tapebasis streamable-http --host 0.0.0.0 --port 8000

Every response names its provider coverage and field provenance. Native
TradingView, Finviz, Yahoo, StockAnalysis, Investing.com and Bloomberg retain
independent access paths. Direct Marketaux news and CoinGecko market context use
their own labels. Equibles is an isolated authenticated data surface, never
merged with another provider. Bloomberg delays and StockAnalysis scope remain
explicit, and health warnings accompany the response contract.
"""
from __future__ import annotations

import argparse
import logging
import os
from contextlib import asynccontextmanager

from mcp.server.fastmcp import FastMCP

from . import __version__
from . import bb_access, blocking_pool, investing_access
from .health import MONITOR
from .http_pool import aclose_all, warm_origins
from .providers_state import PROVIDER_MEANING

logger = logging.getLogger("tapebasis")

INSTRUCTIONS = (
    "Market data from multiple independent providers: native TradingView, Finviz, "
    "Yahoo Finance, StockAnalysis, Investing.com and Bloomberg. Each is fetched "
    "natively and asked independently where definitions permit comparison. Equibles "
    "supplies separate authenticated fundamental and licensed-data tools; its fields "
    "are never merged with another provider. Direct Marketaux news and CoinGecko "
    "market context retain their own provider labels. Every result includes explicit "
    "provider coverage, one of ALL, PARTIAL, TRADINGVIEW, FINVIZ, YAHOO, SA, "
    "INVESTING, BLOOMBERG, MARKETAUX, COINGECKO, EQUIBLES or NONE.\n\n"
    "HOW TO READ IT:\n"
    "- ALL: every provider that was asked answered. This is COVERAGE, not agreement. "
    "PARTIAL means several providers answered but at least one asked provider did not; "
    "its data is served and `errors` states why the missing leg has no data. Check "
    "`comparisons`, `providers_answered` and `provider_calls` for exact coverage.\n"
    "- TRADINGVIEW, FINVIZ, YAHOO, SA, INVESTING, BLOOMBERG, EQUIBLES, MARKETAUX or "
    "COINGECKO: only that provider had the data. You MUST tell the user this figure "
    "is single-source and not cross-verified. Direct Marketaux errors keep their "
    "MARKETAUX attribution; they never become a TradingView error or observation.\n"
    "- EQUIBLES: retain the exact 'Data by Equibles' attribution, `as_of`, freshness "
    "and `reporting_delay` fields with the observation. Historically reported values "
    "are not live. TAPEBASIS_EQUIBLES_API_KEY is the only local configuration; a "
    "401 means `auth_rejected` and a 403 means `PLAN_REQUIRED`, never an invented "
    "empty result. `access` can be configured, not_configured, auth_rejected, "
    "plan_required or partially_available. Provider ratings, squeeze scores and AI "
    "briefs are source claims, not Tapebasis analysis.\n"
    "- BLOOMBERG readings can be structurally older: its equity and index quotes are "
    "exchange-delayed (typically 15 minutes). Check `exchange_delay` and `print_time` "
    "before calling such a price live, and relay a `not_comparable` reason instead of "
    "calling it a provider disagreement.\n"
    "- SA is StockAnalysis. It covers US equities and ETFs only (no indices, FX, crypto, commodities "
    "or foreign listings), and its quote surface is the same consolidated tape Yahoo "
    "serves, so SA/YAHOO agreement is weak corroboration, not two independent witnesses.\n"
    "- NONE: no primary value; do not invent one. A separate `news` block may still "
    "have its own coverage.\n\n"
    "Symbol news comes only from direct Marketaux, Finviz and "
    "Yahoo Finance; StockAnalysis, Bloomberg and Equibles have no symbol-news adapter here. "
    "News-bearing calls return the newest 10 real unique stories by default. Each "
    "story's `consensus` requires multiple providers and means provider corroboration, "
    "not independent editorial verification. Read `news.data_provider`, "
    "`news.providers_answered` and `news.errors` for news coverage. In sentiment and "
    "editorial calls the top-level label describes only the primary leg.\n\n"
    "Only one value is ever returned per compared field (the newest market print). Every "
    "provider's raw reading stays in `comparisons`, and disagreements are named in "
    "`notice`, never silently resolved. Fields that could not be judged are reported as "
    "`not_comparable` with the reason instead of being called a disagreement: the prints "
    "describe different sessions, one is past the staleness ceiling, or the field has no "
    "shared definition at all (an FX day change, since spot FX has no single official "
    "previous close). Independent symbol searches map `XAUUSD` to OANDA:XAUUSD on "
    "TradingView and report that it is unavailable on inapplicable providers; "
    "`resolutions` records every derived identity. Full qualified identities such as "
    "NYSE:WTI, NYSE:GOLD and COMEX:GC1! cannot be replaced by a bare-ticker alias.\n\n"
    "Per-field provenance is in `fields`: `source` names the one provider for a "
    "compared value. For merged `news`, `source` is null and `coverage` plus `supplied` "
    "names the independent news coverage. `compared` holds providers actually judged, "
    "`agreement` the cross-check result. Raw side-by-side values live in `comparisons`, and "
    "provider failures in `errors`. If "
    "`degraded` is true or `warnings` names an upstream "
    "change, relay that warning: the provider health monitor detected an API/schema "
    "change or outage. Call `tapebasis_health` for details and for per-provider rate-limit "
    "state.\n\n"
    "TOOLS: stock_quote, stock_prices, stock_screener, market_indices, stock_news, "
    "stock_options_chain, stock_earnings, stock_extended_hours, technical_analysis, "
    "stock_fundamentals, stock_analyst_estimates, stock_ownership_flows, "
    "stock_short_positioning, stock_options_analytics, stock_price_history "
    "(Equibles; options require Plus or Pro, access is decided by the actual "
    "API response), stock_filings, stock_ownership, stock_peers, stock_why_moving, stock_chart, "
    "stock_dilution, stock_screener_filters, crypto_*, futures_*, stock_backtest*, "
    "equibles_company, equibles_filings, equibles_investor_events, equibles_ownership, "
    "equibles_institutions, equibles_positioning, equibles_options, equibles_market_data, "
    "equibles_funds, equibles_macro, equibles_market_context, equibles_public_policy, "
    "equibles_international and equibles_crypto. Each grouped Equibles tool accepts "
    "an exact `dataset` and documented `filters` from `tapebasis_tool_map`, makes one "
    "GET, never auto-paginates and never falls back to another provider. Raw option "
    "contracts use equibles_options(dataset='chain'). Account-owned portfolios, "
    "custom-data/tracker routes and binary files are excluded; institution-copy "
    "backtests and direct two-institution portfolio comparison remain MCP-only.\n\n"
    "market_snapshot, market_sentiment, egx_market_overview, combined_analysis, "
    "bloomberg_quote, bloomberg_markets, tapebasis_health, tapebasis_tool_map."
)


@asynccontextmanager
async def lifespan(_server: FastMCP):
    """Start the health monitor and warm the HTTP pools, then shut both down.

    The warm-up is what keeps the first tool call cheap: on a host whose
    resolver tries mDNS before DNS, the first ``getaddrinfo`` of a process costs
    about 5 s. Paying it here rather than on the first request is the whole
    point, and the task runs in the background so a slow resolver never delays
    readiness.
    """
    warm_origins()
    if os.environ.get("TAPEBASIS_HEALTH_ENABLED", "true").lower() != "false":
        await MONITOR.start()
        logger.info(
            "health monitor started (interval=%ss, ttl=%ss)",
            MONITOR.interval,
            MONITOR.ttl,
        )
    try:
        yield {}
    finally:
        await MONITOR.stop()
        await bb_access.aclose()
        await investing_access.aclose()
        await aclose_all()
        blocking_pool.shutdown()


mcp = FastMCP(
    name="Tapebasis, multiple market-data providers plus Equibles",
    instructions=INSTRUCTIONS,
    lifespan=lifespan,
)


def _register_all() -> dict[str, int]:
    """Attach every tool family to the server."""
    from . import (
        tools_bloomberg,
        tools_equibles,
        tools_equibles_families,
        tools_finviz,
        tools_health,
        tools_investing,
        tools_market,
        tools_tradingview,
    )

    counts = {
        "market": tools_market.register(mcp),
        "finviz": tools_finviz.register(mcp),
        "tradingview": tools_tradingview.register(mcp),
        "bloomberg": tools_bloomberg.register(mcp),
        "investing": tools_investing.register(mcp),
        "equibles": tools_equibles.register(mcp),
        "equibles_families": tools_equibles_families.register(mcp),
        "health": tools_health.register(mcp),
    }
    return counts


TOOL_COUNTS = _register_all()


async def _list_tools() -> list[dict[str, Any]]:
    """Return low-level tools with precise Equibles schemas on copied models only."""
    from mcp.types import Tool as MCPTool
    from . import tools_equibles_families

    published: list[dict[str, Any]] = []
    for tool in mcp._tool_manager.list_tools():  # noqa: SLF001 - installed v1 API
        name = tool.name
        if name in tools_equibles_families.__all__[1:]:
            family = name.removeprefix("equibles_")
            # The protocol validates this inputSchema against the exact public
            # contract before calling FastMCP. Copy only the internal tool model;
            # its registered fn and fn_metadata must retain callable validation.
            tool = tool.model_copy(update={
                "parameters": tools_equibles_families._schema(family),
            })
        published.append(MCPTool(
            name=tool.name,
            title=tool.title,
            description=tool.description,
            inputSchema=tool.parameters,
            outputSchema=tool.output_schema,
            annotations=tool.annotations,
            icons=tool.icons,
            _meta=tool.meta,
        ))
    return published


# Installed FastMCP v1 maps the synchronously returned internal Tool list here.
# Re-register only publication. Invocation still resolves the original callable.
mcp._mcp_server.list_tools()(_list_tools)  # noqa: SLF001


@mcp.resource("tapebasis://providers")
def providers_resource() -> str:
    """Explain what each data_provider value means for a caller."""
    return "\n".join(
        f"{provider.value}: {meaning}"
        for provider, meaning in PROVIDER_MEANING.items()
    )


@mcp.resource("tapebasis://health")
async def health_resource() -> str:
    """Cached provider health verdict (no upstream call)."""
    MONITOR.ensure_started()
    summary = MONITOR.summary()
    lines = [
        f"Providers: {summary['providers']}",
        f"Degraded: {summary['degraded']}",
    ]
    for issue in summary["issues"]:
        lines.append(
            f"- {issue['provider']} {issue['status']} {issue['probe']}: {issue['message']}"
        )
    for name, state in (summary.get("rate_limits") or {}).items():
        if state.get("cooling_down_s", 0) > 0:
            lines.append(
                f"- {name} rate-limit cooldown: {state['cooling_down_s']}s left "
                f"(block streak {state.get('block_streak')})"
            )
    return "\n".join(lines)


@mcp.custom_route("/health", methods=["GET"])
async def _health(_request):
    """Liveness probe for the Docker HEALTHCHECK (cheap, no upstream call)."""
    from starlette.responses import JSONResponse

    # FastMCP's streamable-HTTP app ignores the lifespan passed to FastMCP, so
    # the monitor is started on first request instead of at startup. The HTTP
    # pool warm-up rides along here for the same reason: this route is the only
    # hook those transports run early.
    MONITOR.ensure_started()
    warm_origins()
    return JSONResponse(
        {
            "status": "ok",
            "version": __version__,
            "tools": TOOL_COUNTS,
            "providers": MONITOR.summary()["providers"],
            "rate_limits": MONITOR.summary().get("rate_limits", {}),
            "degraded": MONITOR.degraded(),
        }
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="tapebasis server")
    parser.add_argument(
        "transport",
        choices=["stdio", "streamable-http"],
        default="stdio",
        nargs="?",
        help="Transport (default stdio)",
    )
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = parser.parse_args()

    if os.environ.get("DEBUG_MCP"):
        import sys

        print(
            f"[DEBUG_MCP] pkg cwd={os.getcwd()} argv={sys.argv} file={__file__}",
            file=sys.stderr,
            flush=True,
        )

    if args.transport == "stdio":
        mcp.run()
        return

    from mcp.server.transport_security import TransportSecuritySettings

    mcp.settings.host = args.host
    mcp.settings.port = args.port
    # Binds to 0.0.0.0 inside a container; DNS-rebinding protection would
    # reject the container's own hostname on the first request.
    mcp.settings.transport_security = TransportSecuritySettings(
        enable_dns_rebinding_protection=False,
    )
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()
