"""Tool catalog metadata: which providers back each tool and how it is checked.

Consumed by ``tapebasis_tool_map`` so an agent can see, before calling
anything, which capabilities are multi-source and which are single-source by
nature, and for the multi-source ones, exactly which fields are compared.

Most rows are plain data; grouped Equibles rows reuse its local frozen route
catalogue without importing a provider client or making an upstream request.

``providers`` is the *possible* provider set for an active tool, not the
outcome of any particular call: an individual response can degrade to fewer
providers if some fail. Disabled compatibility rows declare NONE instead. The
per-call truth is always in the response's ``data_provider``, and
``providers_answered`` names exactly which providers contributed.
"""

# Compatibility results for retired TradingView handlers. These values describe
# the local response, not a request to an upstream provider.
TRADINGVIEW_STATUS = "TRADINGVIEW"
TRADINGVIEW_NOT_ATTEMPTED = "NOT_ATTEMPTED"
TRADINGVIEW_RETIREMENT = (
    "TradingView access is retired. This handler is local-only and does not "
    "attempt a scanner, page, symbol search, websocket or data feed."
)

TOOL_CATALOG: tuple[dict[str, object], ...] = (
    # Grouped family entries are inserted after this tuple is built.
    # ── Multi-source: every capable provider asked, answers compared ─────────
    {
        "name": "stock_quote",
        "capability": "equity / index / FX / commodity / crypto quote + fundamentals",
        "providers": "ALL",
        "comparison": (
            "price, change %, previous close, volume, session open/high/low, "
            "52-week high/low, market cap status, P/E and RSI(14) when independently supplied"
        ),
        "notes": (
            "Finviz, Yahoo Finance, StockAnalysis, Investing.com and Bloomberg "
            "are asked natively in parallel when they carry the instrument. "
            "No TradingView scanner or data feed is attempted. Each compared field "
            "resolves to one value from the newest eligible print, with every "
            "original retained in comparisons and its source named in fields. "
            "Bloomberg delay and incompatible session clocks produce not_comparable "
            "rather than a claimed disagreement. StockAnalysis covers US equities "
            "and ETFs only and shares Yahoo's consolidated tape, so that agreement "
            "is weak corroboration. Investing accepts only exact, verified equity "
            "or ETF identities, keeps its extended timestamps separate and never "
            "treats lastClose as previous_close. Its analyst and technical extras "
            "stay INVESTING single-source and do not enter another population. "
            "Finviz-only snapshots, profile, peers, after-hours, income breakdown "
            "and analyst observations retain their own labels; they are not "
            "presented as a replacement for retired analyst coverage. Every "
            "provider's resolution is recorded and no-symbol boundaries are "
            "NOT_ATTEMPTED, not failures. FX day changes are not compared because "
            "spot FX has no single official previous close."
        ),
    },
    {
        "name": "stock_prices",
        "capability": "bulk quotes for a symbol list",
        "providers": "ALL",
        "comparison": "price and change % per symbol, across every provider that answered",
        "notes": (
            "Each row carries its own data_provider, `providers_answered` and an `agrees` "
            "flag: a symbol can be multi-source, single-source or NONE independently of "
            "the others. Multi-source rows also carry `price_source`, whose print the "
            "single `price` came from, plus their own `comparisons` block. An FX day "
            "change is reported but never compared, for the same reason as in "
            "`stock_quote`. StockAnalysis answers US equities and ETFs only, so it is "
            "recorded as NOT_ATTEMPTED for anything else rather than as a failure. "
            "Investing adds native-search-verified equity and ETF pages; unsupported "
            "classes, ambiguity and identity mismatches are refused. Its lastClose is "
            "not previous_close, and its regular and extended epoch-ms prints retain "
            "their own timestamps. Investing is asked about every resolved identity, "
            "with one shared limiter pacing its search and page reads. Bloomberg is "
            "asked about at most 4 tickers per batch because "
            "its page path is paced at 10 s per request; the rest are named in "
            "`warnings` and are not counted as Bloomberg-answered. StockAnalysis has no "
            "such cap: its pacing absorbs a short list. Every row carries "
            "misses and symbol-tagged errors with their original codes. `agrees` is null when "
            "neither comparison reaches a verdict, and the envelope coverage and notice follow "
            "the row results."
        ),
    },
    {
        "name": "stock_screener",
        "capability": "Finviz-native US equity screener",
        "providers": "FINVIZ",
        "comparison": "single-source Finviz screen; no cross-checked rows",
        "notes": (
            "Finviz alone filters, ranks and paginates the US-native universe. "
            "finviz_filters is a native Finviz expression, not a TradingView query. "
            "sort_by accepts market_cap, change, price, volume, dividend_yield or "
            "ticker, descending except ticker. limit selects 1-200 returned rows "
            "across consecutive native pages. country accepts america, us or usa; "
            "a retired non-US country request returns TRADINGVIEW / NOT_ATTEMPTED "
            "locally and adds no requested provider scope. No ranking is sent to "
            "or fetched from another provider, and no agreement is inferred."
        ),
    },
    {
        "name": "market_indices",
        "capability": "S&P 500, Dow, Nasdaq Composite, Russell 2000, VIX levels",
        "providers": "FINVIZ, YAHOO",
        "comparison": "index level (0.5% tolerance) across Finviz and Yahoo",
        "notes": (
            "Finviz DJI/SPX/COMP and Yahoo ^GSPC/^DJI/^IXIC/^RUT/^VIX are mapped "
            "to one canonical name before comparison. Levels are compared only between prints sharing a "
            "US/Eastern session date, so a provider that has rolled into the next "
            "session is treated as newer, not wrong. Day-change % is reported from every "
            "provider but not compared: each derives it from a different reference close, "
            "so a small gap is a formula difference rather than a data conflict."
        ),
    },
    {
        "name": "stock_news",
        "capability": "latest 10 unique stories, newest first, per-story consensus",
        "providers": "ALL",
        "comparison": (
            "same_url / same_title / similar_title (4 shared tokens, "
            "Jaccard >= 0.55); duplicates_collapsed; pairwise shared"
        ),
        "notes": (
            "Finviz supplies price reactions; Yahoo supplies its search feed. "
            "Direct Marketaux access uses the exact MARKETAUX provider label and "
            "requires MARKETAUX_API_TOKEN; without it that attempted leg is "
            "NOT_CONFIGURED, not a successful answer, while other feeds still contribute. "
            "Sorted by published_at; unknown timestamps last. Each item carries providers, "
            "provider_count, consensus (multi-provider corroboration, not editorial truth), "
            "consensus_kind, matching and headlines. Counts below 10 are real and shortfall_reason "
            "says why; never padded with duplicates."
        ),
    },
    {
        "name": "stock_options_chain",
        "capability": "options chain for one expiry",
        "providers": "ALL",
        "comparison": "side, expiry and strike; volume, with open interest when both report it",
        "notes": (
            "Finviz and Yahoo both publish chains. Yahoo zeroes open interest on same-day "
            "expiries, so a 0-vs-N pair is counted separately, not as a conflict."
        ),
    },
    {
        "name": "stock_earnings",
        "capability": "earnings dates, history and estimate revisions",
        "providers": "ALL",
        "comparison": "upcoming release date from Yahoo plus Finviz reported-quarter history",
        "notes": (
            "Finviz owns the reported-quarter tables; its earnings_date is the last "
            "*reported* timestamp, which is why it is returned separately from "
            "next_earnings_date and is never a fallback for that upcoming date."
        ),
    },
    {
        "name": "stock_extended_hours",
        "capability": "pre-/post-market and overnight prices",
        "providers": "FINVIZ, YAHOO, SA",
        "comparison": "like-session pre/post prices; Yahoo-only overnight observation",
        "notes": (
            "Finviz supplies the after-hours print on its quote page, Yahoo supplies "
            "session windows and its overnight quote header, and StockAnalysis supplies "
            "its extended-hours block. No TradingView scanner or socket is requested. "
            "Every reading retains its session, print time, baseline and derived change. "
            "Comparisons require compatible named sessions and usable timestamps; an "
            "undated read does not invalidate another dated pair. Normalized overnight "
            "changes use Yahoo's reference_close for the same occurrence. Last night's "
            "closed print is explicitly not current."
        ),
    },
    {
        "name": "technical_analysis",
        "capability": "independent Finviz and Yahoo readings with retired technical analysis",
        "providers": "FINVIZ, YAHOO",
        "comparison": "Finviz and Yahoo prices only when timestamps describe one observation",
        "notes": (
            "Finviz snapshot fields and Yahoo quote fields remain available independently. "
            "The derived analysis is null, analysis_available is false, and analysis_status "
            "records TRADINGVIEW / NOT_ATTEMPTED with attempted=false. That retired "
            "capability adds no upstream failure, requested scope or PARTIAL status. "
            "No indicator stack, symbol search or fallback exchange request is attempted."
        ),
    },
    # ── Finviz-only: served, labelled FINVIZ, explicitly single-source ───────
    {
        "name": "stock_filings",
        "capability": "SEC filing history",
        "providers": "FINVIZ",
        "comparison": "single-source (Finviz SEC feed)",
        "notes": "Only Finviz supplies this feed; the response says it is not cross-checked.",
    },
    {
        "name": "stock_ownership",
        "capability": "insider + institutional ownership, short interest",
        "providers": "FINVIZ",
        "comparison": "single-source",
        "notes": (
            "Combines several Finviz datasets; a failing dataset is reported in errors "
            "and warnings without losing the others."
        ),
    },
    {
        "name": "stock_peers",
        "capability": "peer-group companies",
        "providers": "FINVIZ",
        "comparison": "single-source",
        "notes": "Only Finviz supplies a curated peer list in this server.",
    },
    {
        "name": "stock_why_moving",
        "capability": "Finviz editorial explainer with merged latest-10 news beside it",
        "providers": "FINVIZ",
        "comparison": "single-source editorial; news block carries its own provider consensus",
        "notes": (
            "data.headline, summary and sentiment stay FINVIZ-only. data.news aggregates the "
            "same merged feed as stock_news (latest 10, per-story consensus, duplicates_collapsed). "
            "If the editorial feed fails, data stays null and the news block moves to top-level "
            "news beside the error."
        ),
    },
    {
        "name": "stock_chart",
        "capability": "rendered PNG candlestick chart",
        "providers": "FINVIZ",
        "comparison": "single-source",
        "notes": "Finviz supplies the PNG; no other image source is requested.",
    },
    {
        "name": "stock_dilution",
        "capability": "dilution risk model (share count, float, cash runway)",
        "providers": "FINVIZ",
        "comparison": "single-source",
        "notes": (
            "Finviz only builds a dilution model for companies whose share count it "
            "considers dilution-prone; a large cap legitimately returns NONE with that "
            "reason. The same tab also renders an income-statement breakdown, but that is "
            "revenue/expense data, not dilution, so it is not substituted here: it is "
            "served by `stock_quote` under `income_breakdown`."
        ),
    },
    {
        "name": "stock_screener_filters",
        "capability": "Finviz screener filter catalogue",
        "providers": "FINVIZ",
        "comparison": "single-source",
        "notes": "Finviz native filter vocabulary, for local discovery without an upstream request.",
    },
    # ── Equibles-only: isolated official REST data, never a merged quote ────
    {
        "name": "stock_fundamentals",
        "capability": "company identity, SEC statements, segment revenue, debt and guidance",
        "providers": "EQUIBLES",
        "comparison": "single-source, no fields merged with another provider",
        "notes": (
            "Requires TAPEBASIS_EQUIBLES_API_KEY and a plan permitting the intended "
            "redistribution. ``statement`` is income, balance or cashflow; one fiscal "
            "period is requested. Optional annual revenue, debt/covenant and "
            "guidance-vs-actual blocks remain separate. CIK and CUSIP come from the "
            "profile. The raw original units, restatement metadata and filing "
            "provenance are preserved. Every response carries Data by Equibles, "
            "as_of, reporting_delay and actual key/plan access status."
        ),
    },
    {
        "name": "stock_analyst_estimates",
        "capability": "verified analyst estimates and source-labelled snapshot observations",
        "providers": "EQUIBLES",
        "comparison": "single-source, not a rating population or consensus merge",
        "notes": (
            "Exact source metric, period, dimensions and optional snapshot filters "
            "are forwarded. Pages are 1-100 observations with no automatic paging. "
            "Original unit, basis, statistic and analyst fields remain intact; no "
            "Equibles Rating, squeeze score or AI Brief is requested or synthesized."
        ),
    },
    {
        "name": "stock_ownership_flows",
        "capability": "13F ownership and activity, N-PORT funds, insider transactions and Form 144",
        "providers": "EQUIBLES",
        "comparison": "single-source, every filing population stays separate",
        "notes": (
            "One request per selected dataset, no automatic pagination. 13F rows "
            "typically face quarter-end filing lag of up to 45 days; N-PORT report "
            "dates vary per fund. Proposed sales are intentions, not completed "
            "transactions. No proprietary ownership or sentiment score is added. "
            "Attribution, observation dates and reporting delay are mandatory."
        ),
    },
    {
        "name": "stock_short_positioning",
        "capability": "FINRA short interest and facility volume, SEC FTD and weekly off-exchange volume",
        "providers": "EQUIBLES",
        "comparison": "single-source observations, provider scores stay separately labelled",
        "notes": (
            "With an API key, a real 403 becomes PLAN_REQUIRED; no local tier "
            "is asserted and no result is downgraded to partial standard data. "
            "Short interest is twice "
            "monthly, short volume covers FINRA facilities only, FTD arrives in "
            "delayed half-month batches and off-exchange observations are weekly."
        ),
    },
    {
        "name": "stock_options_analytics",
        "capability": "open interest, put/call ratios, max pain, implied volatility and expected move",
        "providers": "EQUIBLES",
        "comparison": "single-source Plus/Pro calculation, not merged with stock_options_chain",
        "notes": (
            "Only a normal API key is configured locally; the plan response "
            "decides access. Preserves "
            "summary and term structure, underlyingCloseDate, openInterestDate "
            "and the delayed flag. Max pain and expected move are provider "
            "calculations, not forecasts. No squeeze score, dealer-sign "
            "inference or AI opinion is added. The existing multi-provider "
            "stock_options_chain is unchanged."
        ),
    },
    {
        "name": "stock_price_history",
        "capability": "stored split-adjusted and provider-adjusted OHLCV history",
        "providers": "EQUIBLES",
        "comparison": "single-source stored history, never a live-price reconciliation leg",
        "notes": (
            "Daily, weekly or monthly bars, maximum 500 rows per call, with no "
            "automatic pagination. Only a normal API key is configured locally; "
            "the actual plan decides access and publication rights. Open, high, "
            "low, close and volume are split-adjusted; "
            "adjustedClose also reflects cash dividends and is not certified as "
            "a consistent total-return series. Values remain in the returned "
            "currency and are never merged with another provider."
        ),
    },
    {
        "name": "bloomberg_quote",
        "capability": "Bloomberg's own quote page for one instrument",
        "providers": "BLOOMBERG",
        "comparison": "single-source: this tool asks only Bloomberg",
        "notes": (
            "A call to this tool queries one provider, so it cannot be cross-checked; "
            "the provider itself is a full leg of `stock_quote` / `stock_prices`. Its "
            "equity quotes are delayed (`exchangeDelay` is 15 Minutes), its static "
            "fields duplicate Yahoo's, and its `lastUpdate` is a session sentinel: "
            "`print_time` therefore comes from the last intraday point, and is null "
            "when that point does not match the quoted price. Use `stock_quote` for a "
            "corroborated price; use this when the caller wants Bloomberg's reading "
            "specifically."
        ),
    },
    {
        "name": "bloomberg_markets",
        "capability": "Bloomberg market board: index levels, government benchmark yields, commodities, FX",
        "providers": "BLOOMBERG",
        "comparison": "single-source: this tool asks only Bloomberg",
        "notes": (
            "The government benchmark yield curve is the capability no other provider "
            "here publishes; index, commodity and FX levels ride along as context. The "
            "board carries no per-instrument print time, so no reading is aged or "
            "ordered and the response says so."
        ),
    },
    # ── Investing-only: verified native equity or ETF, single-source ────────
    {
        "name": "investing_quote",
        "capability": "one exact Investing.com equity or ETF quote with provider-only extras",
        "providers": "INVESTING",
        "comparison": "single-source: this tool asks only Investing.com",
        "notes": (
            "The optional exchange argument disambiguates multiple venues. Native search "
            "must identify one exact primary equity or ETF, and the page must repeat its "
            "instrument id, symbol, exchange, currency, class and native path. Ambiguity, "
            "unsupported classes and every identity mismatch are refused; no slug or "
            "foreign same-symbol listing is guessed. Regular and extended epoch-ms prints "
            "keep their own timestamps, and lastClose is excluded from previous_close. "
            "Analyst and daily technical blocks are INVESTING single-source observations, "
            "never another provider's comparison or Tapebasis technical_analysis; analyst "
            "counts are not summed. Success is INVESTING / SINGLE_SOURCE with "
            "cross_checked=false; a miss or failure is NONE with a typed error, without "
            "fallback to another provider. Use stock_quote for a corroborated quote."
        ),
    },
    # ── Yahoo, direct CoinGecko, and disabled local compatibility ─────────────
    {
        "name": "stock_backtest",
        "capability": "Yahoo-only single-strategy backtest",
        "providers": "YAHOO",
        "comparison": "single-source strategy metrics on Yahoo OHLCV",
        "notes": (
            "The local strategy engine runs on Yahoo bars only. There is no second "
            "history feed or claimed agreement. Every metric is labelled YAHOO."
        ),
    },
    {
        "name": "stock_backtest_compare",
        "capability": "Yahoo-only strategy leaderboard for one symbol",
        "providers": "YAHOO",
        "comparison": "single-source ranking of local strategies on Yahoo OHLCV",
        "notes": (
            "All strategies run against the same Yahoo history. The winner is a "
            "single-source result, not a comparison with a retired history feed."
        ),
    },
    *(
        {
            "name": name,
            "capability": f"Disabled compatibility: former {name} capability",
            "providers": "NONE (local compatibility; TRADINGVIEW / NOT_ATTEMPTED)",
            "comparison": "none: no upstream request is attempted",
            "notes": TRADINGVIEW_RETIREMENT + (
                " The response has data_provider=NONE, errors=[], the explicit "
                "TRADINGVIEW / NOT_ATTEMPTED state under `tradingview`, and "
                "provider_calls.not_attempted=['TRADINGVIEW']. It is outside "
                "requested provider scope and never makes another independent "
                "result PARTIAL."
            ),
        }
        for name in (
            "crypto_top_movers", "crypto_bollinger_scan", "crypto_volume_breakout",
            "crypto_multi_timeframe", "crypto_multi_agent", "futures_market_overview",
            "futures_top_movers", "futures_watchlist", "egx_market_overview",
        )
    ),
    {
        "name": "market_snapshot",
        "capability": "Yahoo-only global FX / crypto / index / ETF snapshot",
        "providers": "YAHOO",
        "comparison": "single-source Yahoo prices; no cross-provider agreement flag",
        "notes": (
            "Yahoo supplies every group independently. The retired scanner is not "
            "requested and no missing second-provider price is fabricated."
        ),
    },
    {
        "name": "bitcoin_market_pulse",
        "capability": "CoinGecko-only bitcoin trend and volatility pulse",
        "providers": "COINGECKO",
        "comparison": "single-source direct CoinGecko market context",
        "notes": (
            "Direct CoinGecko supplies market context. The exact COINGECKO label "
            "identifies the source; no TradingView data feed is used."
        ),
    },
    {
        "name": "market_sentiment",
        "capability": "news-based sentiment score",
        "providers": "MARKETAUX for direct licensed sentiment, FINVIZ for local scoring",
        "comparison": "single-source sentiment; separate news coverage",
        "notes": (
            "Direct Marketaux entity sentiment is labelled MARKETAUX when "
            "MARKETAUX_API_TOKEN is set and usable. Otherwise Finviz headlines "
            "are scored locally with VADER and labelled FINVIZ. Neither path calls "
            "TradingView. A null score with NONE, not a neutral 0.0, reports no "
            "available score. The shared news block retains its own contributors."
        ),
    },
    # ── Composite ───────────────────────────────────────────────────────────
    {
        "name": "combined_analysis",
        "capability": "independent prices, sentiment and news with retired technical analysis",
        "providers": "ALL",
        "comparison": "underlying price across Finviz and Yahoo; independent news and sentiment",
        "notes": (
            "data.analysis is null and analyst_targets is an empty object. "
            "unavailable_features explains both retired TRADINGVIEW / NOT_ATTEMPTED "
            "capabilities without requesting them or counting them as provider scope. "
            "Independent Finviz and Yahoo prices, direct MARKETAUX or FINVIZ sentiment "
            "and merged news retain their own provenance and cannot become PARTIAL "
            "merely because retired features are absent."
        ),
    },
    # ── Ops ─────────────────────────────────────────────────────────────────
    {
        "name": "tapebasis_health",
        "capability": "upstream schema-drift and availability monitor + rate-limit state",
        "providers": "ALL",
        "comparison": "independent probes of every upstream endpoint",
        "notes": (
            "Monitors Finviz, Yahoo, StockAnalysis, Investing and local Equibles "
            "configuration. Bloomberg has no network probe. TradingView is disabled "
            "and has no probe, limiter or requested coverage. Attempted-provider "
            "drift is surfaced without turning disabled compatibility into a failure."
        ),
    },
    {
        "name": "tapebasis_tool_map",
        "capability": "this catalogue",
        "providers": "ALL",
        "comparison": "n/a (local metadata, no upstream call)",
        "notes": (
            "Returns provider and compatibility metadata without spending requests. "
            "Retired rows are local NONE responses with explicit TRADINGVIEW / "
            "NOT_ATTEMPTED status, not possible upstream sources."
        ),
    },
)

from .catalog_families import rows as _equibles_family_rows

# Grouped entries hold the frozen route/filter map, with no separate free URL.
_equibles_family_rows = tuple(_equibles_family_rows)
_COMPLETED_CATALOG = TOOL_CATALOG
TOOL_CATALOG = tuple(
    row
    for entry in _COMPLETED_CATALOG
    for row in (
        (*_equibles_family_rows, entry)
        if entry["name"] == "bloomberg_quote" else (entry,)
    )
)
