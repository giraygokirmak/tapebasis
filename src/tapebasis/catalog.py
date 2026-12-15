"""Tool catalog metadata: which providers back each tool and how it is checked.

Consumed by ``tapebasis_tool_map`` so an agent can see, before calling
anything, which capabilities are multi-source and which are single-source by
nature, and for the multi-source ones, exactly which fields are compared.

Most rows are plain data; grouped Equibles rows reuse its local frozen route
catalogue without importing a provider client or making an upstream request.

``providers`` is the *possible* provider set for the tool, not the outcome of
any particular call: an individual response can degrade to fewer providers if
some fail. The per-call truth is always in the response's ``data_provider``,
and ``providers_answered`` names exactly which providers contributed.
"""

TOOL_CATALOG: tuple[dict[str, object], ...] = (
    # Grouped family entries are inserted after this tuple is built.
    # ── Multi-source: every capable provider asked, answers compared ─────────
    {
        "name": "stock_quote",
        "capability": "equity / index / FX / commodity / crypto quote + fundamentals",
        "providers": "ALL",
        "comparison": (
            "price, change %, previous close, volume, session open/high/low, "
            "52-week high/low, market cap (structurally not_comparable), P/E, RSI(14), "
            "average analyst target (TradingView and Finviz only)"
        ),
        "notes": (
            "TradingView's scanner, Finviz's quote page, Yahoo's chart API, "
            "StockAnalysis's quote API, Investing.com's native search and verified "
            "quote page, and Bloomberg's quote page are each asked natively in "
            "parallel, no provider proxies another. Each compared field "
            "resolves to ONE value: the reading "
            "from whichever provider printed more recently (see `freshness`); every "
            "original stays in `comparisons`. Ties fall back to Finviz, then "
            "TradingView, then Yahoo, then StockAnalysis, then Investing.com, then "
            "Bloomberg. Finviz-only "
            "fields (the 84-field "
            "snapshot, profile, peers, after-hours, and the income/segment breakdown) "
            "ride along labelled per field in `fields` (`fields.<field>.source` names the "
            "provider). The income breakdown is a JSON "
            "island on the same quote page, so it costs no extra request; its statement "
            "amounts are scaled to absolute currency units (`statement.scale_applied` "
            "states the factor) so they share one unit with the segment axes, and "
            "`statement.currency` / `axes.*.unit` plus `axes.*.converted` say whether "
            "finviz converted them. Symbols are resolved per provider, so XAUUSD becomes "
            "OANDA:XAUUSD for TradingView, EURUSD:CUR for Bloomberg, and Finviz and "
            "StockAnalysis are told "
            "they do not carry it; see `resolutions`. A price or day change is only "
            "compared when the prints are within 15 minutes and share a US/Eastern "
            "session date; otherwise the field is reported as not cross-checked. "
            "Bloomberg's equity prints are 15 minutes delayed, so it often lands in "
            "`not_comparable` rather than in the agreement count: that is the delay "
            "being stated, not a provider fault. Invalid pairs keep match=null and a "
            "reason; a resolved empty response is NO_DATA, not NOT_ATTEMPTED. The "
            "positive agreement notice requires an actual agreeing pair. StockAnalysis "
            "covers US equities and ETFs only and its quote surface is the same "
            "consolidated tape Yahoo serves, "
            "so agreement between those two is weak corroboration rather than two "
            "independent witnesses. Investing supports equity and ETF quotes only; "
            "native search and the page must agree on instrument id, symbol, exchange, "
            "currency, class and path, while ambiguity and unsupported classes are "
            "rejected. Its lastClose is never previous_close, and regular and extended "
            "prints keep separate epoch-ms timestamps. Investing market_cap is always "
            "not_comparable because share-count bases and dates can differ; pe_ratio "
            "uses the ordinary comparison. Its analyst and daily technical extras stay "
            "single-source and their counts are never added to another population. The "
            "average analyst target is checked between "
            "TradingView and Finviz at 0.1 % tolerance. Top-level `analyst_targets` "
            "keeps their different populations separate: TradingView one-year "
            "forecast and three-month rating counts, its target range and five "
            "rating buckets, and Finviz distinct firms plus its visible-row "
            "distribution. Finviz rating/target transitions and upside using only "
            "its SSR lastClose stay auditable. These counts are not agreement or "
            "consensus. An auxiliary forecast-page error does not change primary "
            "quote coverage. "
            "On FX the day change is never "
            "compared: spot FX has no single official previous close."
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
        "capability": "US Finviz screen with native TradingView enrichment, or non-US native screen",
        "providers": "TradingView + Finviz for US rows; TradingView alone outside the US",
        "comparison": "per-ticker price on selected Finviz rows with a native TradingView quote",
        "notes": (
            "For US equities, Finviz owns filtering, ordering and consecutive pagination. "
            "TradingView enriches only those selected rows; it cannot replace their universe "
            "or order. Outside the US, TradingView owns the country-specific screen and "
            "finviz_filters is not applied. cross_checked_rows / agreeing_rows / "
            "not_comparable_rows summarise the result. Finviz screener rows carry no print "
            "time, so a row match cannot be proven and is reported as not_comparable. "
            "Yahoo has no screener, so it is not asked."
        ),
    },
    {
        "name": "market_indices",
        "capability": "S&P 500, Dow, Nasdaq Composite, Russell 2000, VIX levels",
        "providers": "ALL",
        "comparison": "index level (0.5% tolerance) across every provider",
        "notes": (
            "TradingView SP:SPX / DJ:DJI / NASDAQ:IXIC / TVC:RUT / TVC:VIX, Finviz "
            "DJI/SPX/COMP and Yahoo ^GSPC/^DJI/^IXIC/^RUT/^VIX are mapped to one canonical "
            "name before comparison. Levels are compared only between prints sharing a "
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
            "Finviz supplies price reactions; Yahoo supplies its search feed; direct Marketaux "
            "requires MARKETAUX_API_TOKEN and is not a TradingView adapter; without it that "
            "attempted leg is NOT_CONFIGURED, not a successful answer, while other feeds still "
            "contribute. "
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
            "Finviz and Yahoo both publish chains and their own source-labelled "
            "underlying prices; TradingView contributes neither. Yahoo zeroes open interest on same-day "
            "expiries, so a 0-vs-N pair is counted separately, not as a conflict."
        ),
    },
    {
        "name": "stock_earnings",
        "capability": "earnings dates, history and estimate revisions",
        "providers": "ALL",
        "comparison": "upcoming release date from TradingView or Yahoo",
        "notes": (
            "Finviz owns the reported-quarter tables; its earnings_date is the last "
            "*reported* timestamp, which is why it is returned separately from "
            "next_earnings_date and is never a fallback for that upcoming date. When the "
            "native scanner supplies recommendation_total, including zero, "
            "tradingview_ratings preserves recommendation_mark and the native three-month "
            "rating-analyst population: rating_buy_count (strong buy), "
            "rating_overweight_count (buy/overweight), rating_hold_count, "
            "rating_underweight_count (underweight/sell) and rating_sell_count (strong "
            "sell), each with TRADINGVIEW field provenance. These observations, Finviz "
            "rating firms and Equibles EPS-estimate contributors remain separate."
        ),
    },
    {
        "name": "stock_extended_hours",
        "capability": "pre-/post-market and overnight prices",
        "providers": "ALL",
        "comparison": "like-session pre/post and overnight price (0.5% tolerance)",
        "notes": (
            "TradingView's scanner exposes premarket_close / postmarket_close (and their "
            "session volumes), Finviz the after-hours print on the quote page, Yahoo "
            "full session windows from 1-minute candles, and StockAnalysis an "
            "extended-hours block next to its regular quote. Every reading stays in "
            "`after_hours_readings` with its session, print time, baseline and derived "
            "change; each pre/post block carries its `volume` when reported. Comparisons "
            "require the same named window and a usable as_of_utc/price_timestamp from "
            "both sides. An undated read affects only its own pairs, not another dated "
            "pair. StockAnalysis's block is also served whole as "
            "`stockanalysis_extended_hours`. TradingView's BOATS socket and Yahoo's "
            "quote header separately supply overnight prints, retained under "
            "overnight_readings. Normalized changes use Yahoo's reference_close for "
            "the same overnight occurrence; TradingView's venue change stays separate "
            "as reported_change and reported_change_percent. The selected block names "
            "its source, compares only compatible prints, and keeps endpoint failures "
            "in overnight_errors. Last night's closed print is not current."
        ),
    },
    {
        "name": "technical_analysis",
        "capability": "multi-indicator TA (RSI, MACD, EMA, Bollinger, ATR, ADX, structure)",
        "providers": "ALL",
        "comparison": "price, RSI(14), ATR(14), volume against Finviz and Yahoo",
        "notes": (
            "TradingView computes the full indicator stack; Finviz's snapshot and Yahoo's "
            "chart API independently confirm the headline readings in `cross_check`. The "
            "TradingView call uses the resolved symbol and venue, then any symbol prefix, "
            "with the caller exchange only as the final fallback."
        ),
    },
    # ── Finviz-only: served, labelled FINVIZ, explicitly single-source ───────
    {
        "name": "stock_filings",
        "capability": "SEC filing history",
        "providers": "FINVIZ",
        "comparison": "single-source (Finviz SEC feed)",
        "notes": "Neither TradingView nor Yahoo has a filing feed; every response says so.",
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
        "notes": "TradingView's scanner has no curated peer list and Yahoo has none either.",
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
        "notes": "TradingView builds charts as text analysis, not images.",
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
        "notes": "Finviz's proprietary filter vocabulary; TradingView uses different column names.",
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
    # ── TradingView-only: served, labelled TRADINGVIEW, single-source ────────
    {
        "name": "stock_backtest",
        "capability": "single-strategy backtest",
        "providers": "ALL",
        "comparison": "return, win rate, trade count, drawdown and Sharpe across feeds",
        "notes": (
            "The strategy runs twice: once on TradingView's chart-websocket OHLCV and once "
            "on Yahoo's chart-API OHLCV. The metric comparison says whether their feeds "
            "support the same conclusion; `chosen_backtest` names whose numbers are shown. "
            "Finviz has no history endpoint and is not asked."
        ),
    },
    {
        "name": "stock_backtest_compare",
        "capability": "strategy leaderboard for one symbol",
        "providers": "ALL",
        "comparison": "winning strategy on TradingView's bars vs Yahoo's bars",
        "notes": (
            "Both feeds are run through all nine strategies; `winner_comparison.agree` says "
            "whether they picked the same winner."
        ),
    },
    {
        "name": "crypto_top_movers",
        "capability": "crypto gainers/losers on an exchange",
        "providers": "TRADINGVIEW",
        "comparison": "single-source",
        "notes": "Finviz does not cover crypto; Yahoo has no ranked exchange screen.",
    },
    {
        "name": "crypto_bollinger_scan",
        "capability": "Bollinger-band squeeze scan",
        "providers": "TRADINGVIEW",
        "comparison": "single-source",
        "notes": "Finviz does not cover crypto.",
    },
    {
        "name": "crypto_volume_breakout",
        "capability": "volume + price breakout scan",
        "providers": "TRADINGVIEW",
        "comparison": "single-source",
        "notes": "Finviz does not cover crypto.",
    },
    {
        "name": "crypto_multi_timeframe",
        "capability": "multi-timeframe crypto analysis",
        "providers": "TRADINGVIEW",
        "comparison": "single-source",
        "notes": "Finviz does not cover crypto.",
    },
    {
        "name": "crypto_multi_agent",
        "capability": "multi-agent bull/bear debate",
        "providers": "TRADINGVIEW",
        "comparison": "single-source",
        "notes": "Finviz does not cover crypto.",
    },
    {
        "name": "futures_market_overview",
        "capability": "futures overview by category",
        "providers": "TRADINGVIEW",
        "comparison": "single-source",
        "notes": "Finviz does not cover futures.",
    },
    {
        "name": "futures_top_movers",
        "capability": "futures gainers/losers",
        "providers": "TRADINGVIEW",
        "comparison": "single-source",
        "notes": "Finviz does not cover futures.",
    },
    {
        "name": "futures_watchlist",
        "capability": "curated futures watchlist with levels",
        "providers": "TRADINGVIEW",
        "comparison": "single-source",
        "notes": "Finviz does not cover futures.",
    },
    {
        "name": "market_snapshot",
        "capability": "global FX / crypto / index / ETF snapshot",
        "providers": "ALL",
        "comparison": "price per instrument across TradingView's scanner and Yahoo's chart API",
        "notes": (
            "Both providers are asked independently for the same groups; each row carries "
            "`tradingview_price`, `yahoo_price` and an `agree` flag. Finviz has no "
            "equivalent breadth and is not asked. Use market_indices for the Finviz-backed "
            "index read."
        ),
    },
    {
        "name": "bitcoin_market_pulse",
        "capability": "bitcoin trend and volatility pulse",
        "providers": "COINGECKO",
        "comparison": "single-source direct CoinGecko market context",
        "notes": "Direct api.coingecko.com access, never a TradingView alias or proxy.",
    },
    {
        "name": "market_sentiment",
        "capability": "news-based sentiment score",
        "providers": (
            "FINVIZ for local sentiment, MARKETAUX for licensed sentiment; "
            "news coverage is separate"
        ),
        "comparison": "single-source sentiment; per-story provider corroboration only inside news",
        "notes": (
            "No API key required. Uses Marketaux entity sentiment when "
            "MARKETAUX_API_TOKEN is set (then labelled MARKETAUX); otherwise "
            "scores Finviz headlines locally with VADER + a finance lexicon and "
            "labels the response FINVIZ, because the headlines are Finviz's. "
            "Returns sentiment_score=null and data_provider=NONE rather than 0.0 "
            "when nothing can be scored. data.news aggregates the latest 10 merged "
            "stories with per-story consensus from every news-capable provider."
        ),
    },
    {
        "name": "egx_market_overview",
        "capability": "Egyptian Exchange overview",
        "providers": "TRADINGVIEW",
        "comparison": "single-source",
        "notes": "Finviz does not cover EGX.",
    },
    # ── Composite ───────────────────────────────────────────────────────────
    {
        "name": "combined_analysis",
        "capability": "technical analysis + sentiment + news, price cross-checked",
        "providers": "ALL",
        "comparison": "underlying price across TradingView, Finviz and Yahoo",
        "notes": (
            "The price leg is multi-source; the analysis and sentiment origin is "
            "described in data and sentiment_source, not separate fields entries. "
            "data.news uses the shared "
            "merged feed (latest 10 unique stories, per-story consensus, "
            "duplicates_collapsed) instead of a Marketaux-only leg."
        ),
    },
    # ── Ops ─────────────────────────────────────────────────────────────────
    {
        "name": "tapebasis_health",
        "capability": "upstream schema-drift and availability monitor + rate-limit state",
        "providers": "ALL",
        "comparison": "independent configured probes of each supported upstream",
        "notes": (
            "Runs in the background; drift is reported in attempted-provider tool responses. "
            "TradingView, Finviz, Yahoo, StockAnalysis and Investing have native probes. "
            "Bloomberg has no network probe, but its real failure circuit remains visible. "
            "Equibles checks local configuration and remembered quota state without spending "
            "an upstream request. `rate_limits` reports pacing and cooldown after a 429."
        ),
    },
    {
        "name": "tapebasis_tool_map",
        "capability": "this catalogue",
        "providers": "ALL",
        "comparison": "n/a (local metadata, no upstream call)",
        "notes": "Returns this table so an agent can plan calls without spending requests.",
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
