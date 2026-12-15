# Tools Reference

56 tools. `providers` is the tool's **possible** provider set, not a promise about any single call:
an individual response can degrade to fewer providers if some fail. The per-call truth is always that
response's `data_provider` plus its `providers_answered`.

Ask the server for this list at runtime: `tapebasis_tool_map()` returns it without any upstream
call.

## Multi-source (13)

Every provider that can serve the field is asked, in parallel and natively; overlapping fields are
compared. These can return `ALL`.

### `stock_quote`

Quote plus fundamentals snapshot for any instrument class, equity, index, FX, commodity or crypto.

| | |
| --- | --- |
| Providers | TradingView scanner · Finviz quote page · Yahoo chart API · StockAnalysis quote API · Investing.com native search + verified quote page · Bloomberg quote page |
| Compared | price, change %, previous close, volume, session open/high/low, 52-week high/low, market cap, P/E, RSI(14), average analyst price target |
| Tolerances | price/prev-close/52-week/session range 0.5 % · change % 2 % · market cap/P/E 2 % · RSI 5 % · volume 1 % · average target 0.1 % to accommodate Finviz's rounding |
| Observation guards | price, change %, previous close, volume, session high/low/open: `max_skew_seconds = 900` and same US/Eastern session date; change %, volume and the session range also carry an 8 h age ceiling |
| Declared delay | Bloomberg's 15-minute equity/index delay is itself a comparability boundary: a pair that far apart is `not_comparable`, with the delay named |
| Never compared | change % on FX, where no shared previous close exists (reported from every provider); market cap with multiple readings, because share-count bases and as-of dates can differ |

Each compared field resolves to one value, the newest print, while every reading stays in
`comparisons`. Finviz-only material rides along, labelled per field in `fields` (these listed
extras each have `source: FINVIZ`): the 84-field
fundamentals snapshot, company profile, peers, the after-hours print, the classification chips
(`sector`, `industry`, `country`, `market_cap_class`, `exchange`, `etf_type`) and the
`income_breakdown` island. `resolutions` records the ticker each provider was asked for.

`day_open` comes from TradingView, Yahoo, StockAnalysis and Investing.com: Finviz has no Open row and Bloomberg's
page carries one only sometimes, so the field is compared where both sides publish it rather than
against a provider that never had it. `feed_mode` (`streaming`, `delayed_streaming_900`) states the
scanner's own delay, the same fact Bloomberg's `exchange_delay` reports for its leg. `pe_ratio` has no
StockAnalysis getter: its quote API carries price, range, volume and the 52-week range, and P/E lives
on a separate stock page this tool does not fetch. Investing supplies its own TTM `pe_ratio` through the
verified page. `market_cap` has an Investing getter too, but multiple market-cap readings are structurally
`not_comparable` because providers can use different share-count bases and as-of dates. Their raw values
remain provider-labelled rather than being declared in conflict.

Symbol resolution only decides who can be asked. Once a provider verifies the symbol, an empty
provider response remains a visible `NO_DATA` error; it is not reclassified as `NOT_ATTEMPTED` merely
because the symbol is absent from that provider's payload. If no resolver supplies verified identity,
the call returns `INVALID_TICKER` before constructing a Bloomberg URL. A syntactic normalization is
not identity proof, and a failed or rate-limited search remains its typed provider error rather than
becoming a false invalid-ticker verdict.

Finviz SMA fields are percentage distances from the respective moving average, not moving-average
prices: `sma20_pct_from`, `sma50_pct_from` and `sma200_pct_from` are explicit numeric percentages, with
numeric `sma20`/`sma50`/`sma200` aliases retained for compatibility. `dividend_yield` is a numeric
percent, and `dividend_ttm` separately retains the cash distribution.

#### `analyst_targets` (provider-labelled metadata of `stock_quote`)

The average analyst target is compared as `price_target_average` at 0.1 % tolerance, which accommodates
Finviz's rounding. For AAPL on 17 November 2026, TradingView returned `348.519916` and Finviz returned
`348.52`, the same displayed average at different precision. Agreement between those web properties is
not evidence of independent editorial or analyst coverage.

The detailed `analyst_targets` block is outside `data`, with a TradingView block when its scanner
answers and a Finviz block when its quote page answers. An Investing block is added only when that
provider supplies its forecast population. Other primary quote providers have no supplied analyst block.
Provider-prefixed summaries documented below sit in `data` directly. No block or
summary replaces one provider's count with another's:

* TradingView's scanner supplies its average target, `price_target_low`, `price_target_high`, rating
  mean and rating count. Its five-key `rating_distribution` follows the forecast page's actual field
  mapping: Strong Buy = `recommendation_buy`, Buy = `recommendation_over`, Hold = `recommendation_hold`,
  Sell = `recommendation_under`, Strong Sell = `recommendation_sell`. The forecast page separately
  supplies `price_target_estimate_count`, the analysts offering one-year price forecasts.
  `rating_analyst_count`, those giving stock ratings in the past three months, is a different
  population. The scanner returns null for the estimate-count field, so the page's
  `price_target_estimates_num` is read explicitly; it is not inferred from recommendation buckets.
  Currency and ordinary analyst values come from the scanner. `source` names that scanner and
  `forecast_source` records the auxiliary page when it answered.
* Finviz's snapshot contains only `Target Price` and `Recom`, respectively the mean target and mean
  recommendation. The visible `AnalystRatings` island on the same already-fetched page supplies the
  target, recommendation and rating list. `rating_firm_count` collapses repeated non-empty firm names;
  firm and analyst identities are not required for a row's counts. A source row with a missing firm
  name still contributes to the rating-row total and distributions but invents no firm. The separate
  `rating_distribution` classifies final labels from visible rows into `buy`,
  `hold`, `sell`, `no_rating` and `unclassified`; unlike Finviz's broad UI fallback, an unknown label is
  not silently called Hold. `rating_category_match` identifies `known_phrase` and audited
  `known_qualifier` matches, or `unclassified`, so a novel label such as `Speculative Buy` does not
  inherit Buy merely from its last word. This derived visible-row distribution can differ from
  Finviz's displayed summary, which uses its first valid rating per distinct firm. The row distribution
  is neither a distinct-firm nor a total analyst population.
  `rating_action_count`, `includes_previous_ratings`, `as_of` and source rows expose their
  derivation. `rating_label_counts` preserves exact last-label counts, for example Overweight,
  In-line and Mkt Perform, without institution or analyst names; `unlabeled_row_count` counts
  missing final labels. `rating_distribution` keeps the broader category mapping. Their counts
  reconcile to the same visible rows. This shorter visible list is neither the number of analysts
  behind its average target nor proof that TradingView's larger populations contradict it.

Every Finviz source row preserves the original `rating` and `priceTarget` strings and adds parsed
`rating_from`, `rating_to`, `rating_category`, `rating_category_match`, `price_target_from` and
`price_target_to`. Rating transitions accept arrows and the older `to` syntax, so `Buy to Hold`
resolves to Hold while target strings split only on numeric arrow separators. For
`High Conviction Outperform → Outperform` and `$425 → $255`, the parsed values are respectively
`High Conviction Outperform` / `Outperform` and `425` / `255`; the original strings remain available.
The row's `implied_upside` is `(price_target_to / lastClose) - 1`, expressed as a decimal ratio. Its
reference is exposed as `implied_upside_reference_price`, with unit `decimal_ratio`. It is null when
the newest target or same-SSR `lastClose` is absent, invalid, nonpositive or non-finite, or the result
cannot be represented as a finite number. It never uses another provider's price. For a 255 target and
100 reference, the value is approximately 1.55, meaning 155 % upside, without rounding the raw ratio.

A failed TradingView forecast page is an `analyst_forecasts` capability error, not a primary quote
failure. Scanner data, including its range and distribution, and any successful Finviz analyst block
remain available. The absent forecast count and `forecast_source` stay null. Analyst counts and rating
distributions do not join a consensus or an agreement verdict.

`data` repeats the counts so a payload-only reader need not walk the envelope:
`tradingview_price_target_estimate_count`, `tradingview_rating_analyst_count`,
`tradingview_rating_buy_count`, `tradingview_rating_hold_count`,
`tradingview_rating_sell_count`, `finviz_rating_firm_count`,
`finviz_rating_action_count`, `finviz_rating_buy_count`, `finviz_rating_hold_count` and
`finviz_rating_sell_count`. `tradingview_rating_summary.total` is the three-month rating-analyst
count and its `distribution` carries Strong Buy, Buy, Hold, Sell and Strong Sell counts.
`finviz_rating_summary.total` is the visible rating-action-row count and its `distribution` carries
Buy, Hold, Sell, No Rating and Unclassified counts. `label_counts` preserves exact last labels, for
example Overweight, In-line and Mkt Perform; its sum plus `unlabeled_row_count` equals the total.
These summaries require no institution or analyst names. TradingView uses its actual five scanner
keys for `label_counts`, and `unlabeled_row_count` is null because its scanner supplies ratings rather
than Finviz-style label rows. The TradingView Sell scalar adds only the scanner's own underperform and
sell categories.
Finviz retains each repeated or previous visible action row; its total is not a firm count, an
all-analyst count or a target-estimate population. Summary `population`, period, previous-rating
marker and method retain those definitions.

Each supplied scalar or summary has its own single-source `fields` entry. An unavailable scalar
stays null without a `fields` entry, an unavailable summary is null, and an entirely unanswered quote
still returns an empty `data`. A TradingView block whose rating total and all rating buckets are null
has no rating observation, so its summary is null and has no `fields` entry. An observed empty Finviz
rating list has zeroed counts, while an absent rating list has a null summary without provenance.
Providers never contribute to a cross-provider recommendation total.

The `session` key in `data` and at the envelope level names the window `data.price` is a print from:
`pre_market`, `regular`, `post_market` or `overnight`, and `data.price_field` names the provider field it
was read from. Each provider's live print is resolved before comparison, because the obvious price field
goes stale the moment the regular session ends:
TradingView's `close` is the regular feed's last trade while its `premarket_close` keeps streaming,
Yahoo's `regularMarketPrice` freezes while `fulldayPrice` does not, and StockAnalysis keeps the regular
close in `price` and the current extended print in `extended_hours`. Reading the obvious field is what
let a quote sit hours behind the market and still be labelled current. The day change and the previous
close move with the price, so a row's three numbers describe one session rather than mixing a live
price with a baseline from two sessions back.

The session is taken from the winning provider's own print, never from another leg's label. A delayed
feed states the session it is in, and while it lags that statement describes a print the row is not
serving: measured at 09:42 ET, the scanner still said `pre_market` because its feed is 15 minutes
delayed, while the winning print was a regular-session one. Labelling from the scanner made
`stock_quote` and `stock_prices` name different sessions for the same symbol at the same moment.

#### `income_breakdown` (a field of `stock_quote`)

The Finviz "Revenue & Expenses Breakdown" table and the product / region / segment revenue split ship
as a JSON island on the quote page `stock_quote` already fetched, so reading it costs no extra
request. It is not a separate tool: it is served inside `stock_quote`'s payload as
`income_breakdown`, labelled `FINVIZ` per field.

`statement` holds up to two fiscal years of revenue, gross profit, operating income, net income and
the expense lines between them. Its amounts are published in millions and are scaled to absolute
currency units here; `statement.scale_applied` states the factor, and `statement.currency` the unit.
Bank filers swap the row set (interest income, loan loss provision, non-interest expense) and have no
`Total Revenue` row, which is served as it arrives.

`revenue.axes` holds up to three annual series: `products_and_services`, `regions` and `segment`. Which
exist varies by company, and their meaning is company-specific (Apple's `segment` is geographic,
NVIDIA's is operating segments), so the keys stay as Finviz sends them. Each axis carries `unit` and
`converted`; `converted: true` means Finviz FX-converted the amounts into the filing currency. An ETF
has no island at all, so the field is `null` and the quote is unaffected.

Because symbols are resolved per provider, `XAUUSD` reaches `OANDA:XAUUSD` on TradingView and
`XAUUSD:CUR` on Bloomberg, is correctly reported as not carried by Yahoo, Finviz and StockAnalysis,
and the response is `ALL` over the two that answered rather than `NONE`. Indices and commodities
(gold, silver, WTI, Brent, copper, natural gas, spot and front-month futures) are addressed through
the instrument registry in `symbols.py`, so `WTI` reaches TradingView as `FX:USOIL`, never as
`NYSE:WTI` (an equity whose ticker happens to match), and `CL1!` reaches Yahoo as `CL=F` and
Bloomberg as `CL1:COM`.

Bloomberg and StockAnalysis are asked in parallel like the others, and Investing joins only exact
verified equity and ETF pages, so `providers_answered` can hold every label and
`comparisons[].values` every reading. Investing sits after StockAnalysis and before Bloomberg in both
provider display and freshness tie order. Its `lastClose` never becomes `previous_close`, and its
regular and extended epoch-ms timestamps stay separate. Ambiguity, unsupported classes and any
symbol/id/exchange/currency/class/page-path mismatch are refused. Its analyst and daily technical
blocks stay `INVESTING` single-source, outside average-target and Tapebasis technical comparisons.

Bloomberg's delayed print is bounded two ways:
it is last in the freshness tie-break, and a pair a delay length apart is reported as
`not_comparable` instead of as a disagreement. `exchange_delay` / `print_time` ride along in `data`,
so the delay is visible without reading the comparison detail. StockAnalysis covers US equities and
ETFs only, so it is `NOT_ATTEMPTED` for indices, FX, crypto, commodities and foreign listings; its
price surface is the same consolidated tape Yahoo serves, so that pair is weak corroboration. Its
extended-hours block rides along as `stockanalysis_extended_hours`.

### `stock_prices`

Bulk quotes for a ticker list. `tickers` accepts either a comma-separated string or an array of
symbol strings.

Each row carries its own `data_provider`, `providers_answered` and an `agrees` verdict, one ticker can
be `ALL` while another is single-source or `NONE` in the same response. `agrees` is `true` only when
at least one compared field agreed and none disagreed, `false` on a real conflict, and `null` when
both price and change percent reached no verdict. Multi-source rows also carry `price_source` (whose
print the single `price` came from), a `fields` map and their own `comparisons` and `freshness`
blocks.

Every row exposes `misses` and `errors` for its failed or uncarried providers, not just rows where
every provider came up empty. Error entries include `provider`, `symbol`, the original `code` and the
`message`; an omitted batch row is `NO_DATA`. A provider-wide empty response is also `NO_DATA`, never
`NOT_ATTEMPTED`. A returned payload without a usable price is also `NO_DATA`, never coverage.
The envelope aggregates the symbol-tagged failures, and its coverage and comparison notice are
derived from the actual provider-symbol outcomes. A complete `ALL` row does not mask an attempted
miss for another ticker: the envelope is `PARTIAL` while every provider supplying a row still
appears in `providers_answered`. The FX day change is reported but never compared, exactly as in
`stock_quote`.

Each row also names its `session`, the window its `price` is a print from, and the `price_field` it was
read from. The price itself is the live print rather than the obvious field: TradingView's scanner
`close` stops moving when the regular feed's last trade falls behind the market while `premarket_close`
keeps streaming, Yahoo's `regularMarketPrice` freezes while `fulldayPrice` does not, and StockAnalysis
keeps the current extended print in its own block. Investing selects a verified regular or extended
print and keeps that print's own epoch-ms timestamp. The row's `change_percent` and `previous_close` are
measured against the same session's baseline, so the row's own three numbers are consistent. Before
this, a pre-market price could be paired with a close two sessions old, implying a day change that
neither the `change_percent` beside it nor any provider reported.

`fields` states provenance per value, because `data_provider` describes the row rather than each
number in it:

```jsonc
{
  "price": { "source": "YAHOO", "compared": ["TRADINGVIEW", "FINVIZ", "YAHOO"], "agreement": true },
  "change_percent": { "source": "YAHOO", "compared": ["TRADINGVIEW", "FINVIZ", "YAHOO"], "agreement": true },
  "previous_close": { "source": "YAHOO", "compared": ["YAHOO"], "agreement": null },
  "volume": { "source": "TRADINGVIEW", "compared": ["TRADINGVIEW"], "agreement": null }
}
```

A row can read `ALL` while `previous_close` was shaped by one provider. Only `price` and
`change_percent` are compared, so only those carry an agreement verdict and a `compared` list of every
provider that supplied a reading. The rest name the one provider whose value was used, chosen
freshest-print-first: an uncontested field comes from whichever provider has it and can date its
print, with the documented order breaking a tie on the same instant. A provider with no usable print
time cannot outrank one that has it. `price_source` remains as the row-level shorthand for the
provider the compared values were taken from. `field_comparison_notes` maps each affected
price/change field to `not_compared`, its suppliers left outside comparison, and `reason`, the
relevant timestamp or field-scope reason. A supplier not appearing in `compared` therefore has a
local explanation.

Bloomberg is asked about at most four tickers per call (`TAPEBASIS_BLOOMBERG_BATCH_MAX`), because its
page path is paced at 10 s per request. Its total `TAPEBASIS_BLOOMBERG_BATCH_BUDGET` defaults to 12
seconds; an attempted ticker whose remaining budget or per-ticker deadline expires records `TIMEOUT`.
The rest are listed in `warnings` and are not counted as
Bloomberg-answered for those rows: coverage stays truthful per row. StockAnalysis is asked about every
ticker: its pacing absorbs a short list, so it needs no cap, and a symbol it does not carry is
recorded as `NOT_ATTEMPTED` for that row. Investing is asked for every exact native equity or ETF
identity resolved for the requested tickers, with shared pacing across search and page reads and no
provider-specific batch cap. Its `lastClose` is never `previous_close`; regular and extended prints
retain separate epoch-ms timestamps. Ambiguity, unsupported classes and identity mismatches are not
resolved by substituting a same-symbol listing.

### `stock_screener`

US equity screener, cross-checked on the same instruments.

For US equities, Finviz owns filtering, descending ordering and consecutive page fetching. It supports
`market_cap`, `dividend_yield`, `change`, `price`, `volume` and `ticker`; ticker sorts ascending.
A zero-match first page stays Finviz `NO_DATA`. A later zero-match page ends pagination without
removing already selected rows or substituting a native TradingView result. `has_more` remains true
when the last fetched page reports more results or surplus rows exceeded the requested limit.
TradingView then enriches only the selected Finviz rows with native quote fields. Finviz's bare ticker
is matched to an actual qualified `EXCHANGE:SYMBOL`, using native venue candidates followed by native
search when needed; no other provider supplies that identity. TradingView never replaces Finviz's
universe, ordering or pagination. Outside the US, native TradingView performs the country-specific
screen and sorting, and `finviz_filters` is not applied.

Prices compare at 0.5 %. `cross_checked_rows`, `agreeing_rows` and `not_comparable_rows` summarise
the result. A failed TradingView enrichment leaves the selected Finviz rows visible with partial
coverage rather than substituting a different universe. When only some native rows arrive, successful
rows stay enriched while each missing row produces `NO_DATA`, or its typed native-search failure, in
`enrichment_errors` and the envelope's `errors`. `provider_calls` retains the actual providers that
answered, marks TradingView under `did_not_answer` for the missing portion and reports `PARTIAL`
when both providers contributed.

Finviz screener rows carry no print time, so a per-row match cannot be *proven* to describe the same
session. Those rows are reported as `not_comparable` (not as agreement), and the envelope warns that
no row could be confirmed. Yahoo has no screener endpoint, so it is not asked.

### `market_indices`

S&P 500, Dow, Nasdaq Composite, Russell 2000, IWM and VIX levels, keyed by canonical name (`SPX`,
`DJI`, `COMP`, `RUT`, `IWM`, `VIX`).

| | |
| --- | --- |
| Providers | TradingView `SP:SPX`/`DJ:DJI`/`NASDAQ:IXIC`/`TVC:RUT`/`TVC:VIX` · Finviz indices feed · Yahoo `^GSPC`/`^DJI`/`^IXIC`/`^RUT`/`^VIX` |
| Compared | index level, 0.5 % (VIX 3 %, because a volatility gauge moves percent-level within a minute) |
| Not compared | day-change %, reported from every provider, derived from different reference closes |

Each level resolves by the same newest-print rule as a quote, and levels are only compared between
providers whose prints share a session. A provider that has rolled into the next session is *newer*
not wrong; its level is the one shown, and the session-date guard keeps yesterday's close from being
reported as a data conflict.

Finviz quotes indices only through its indices feed, not a per-ticker page, `/stock?t=SPX` is a 404
and `COMP` there is Compass Inc, a real equity. So `resolutions` reports Finviz as not carrying an
index ticker, while `market_indices` still uses Finviz's indices feed for the level.

`RUT` (index) and `IWM` (its tracking ETF) are different instruments at different price levels and
are never cross-compared.

The list is fixed (`INDEX_SNAPSHOT`), and the registry being broader does not extend it: `NDX` is a
registry row addressable through single-instrument tools (`stock_quote NDX`), but it is not part of
the snapshot.

Each index carries its own `fields` map and `data_provider`. The day-quote block (level, previous
close, change, change percent) is filled from providers whose print belongs to the winner's session
date, so a row is always one observation: a provider from another session never lends a number. When
the winning provider's session has no previous close to report, the field is `null` rather than
borrowed from the other session, which is the behaviour that stopped a level and its previous close
contradicting each other on the page. `agree` is the level comparison's `match` value, including null
when no pair can be judged. A single-provider variant's `comparison_note` states that no comparison
pair was available instead of implying agreement.

### `stock_news`

Latest 10 unique stories for a ticker by default, newest first, merged from every news-capable
provider. The optional `limit` is clamped to 1 through 50; it is a cap on real stories, not a target
to fill.

Finviz supplies price reactions around each item; Yahoo supplies its own search feed. Direct
Marketaux is the licensed feed and needs `MARKETAUX_API_TOKEN`; it is not a TradingView adapter. Without it, errors
attribute `NOT_CONFIGURED` to `MARKETAUX`; no other provider absorbs that identity. The other feeds
still contribute when that licensed leg cannot answer. An unidentifiable symbol adds `INVALID_TICKER`
to the top-level `errors` as well as the news block, distinct from an identified symbol with no news. StockAnalysis and Bloomberg have no symbol-news
adapter, so they are not asked and are not credited. Investing.com has no symbol-news adapter either. Top-level news coverage counts feeds with at
least one valid story; `provider_calls` separately audits successful but empty upstream calls.

Items reorder by `published_at`. Unknown publication times sort last. Each item
carries `providers`, `provider_count`, `consensus` (true only when multiple
providers carry the same event), `consensus_kind`, `matching` and the
alternative `headlines` with their original wording.

Matching uses a hierarchy: same normalized URL (tracking-insensitive), same
normalized headline, then similar headlines that share at least four
significant words with Jaccard ≥ 0.55. A single repeated provider item is
collapsed and counted in `duplicates_collapsed`; it never upgrades to consensus.

When fewer than 10 unique stories exist the real `count` and `shortfall_reason`
explain why, and the list is never padded with duplicate filler. Provider
agreement is provider corroboration, not independent editorial verification,
because outlets frequently syndicate one newswire.

Sentiment does **not** need the token, see [`market_sentiment`](#market_sentiment).

### `stock_options_chain`

Options chain for one expiry, from Finviz and Yahoo. Each supplies its own source-labelled underlying
price. TradingView publishes no chain and contributes no underlying-price leg.

Contracts are matched by side, expiry and strike; volume is compared at 5 %, open interest at 1 %
when both report it. Finviz carries full greeks. A missing side, expiry or strike cannot establish a
match and never counts as agreement. A contract-level expiry takes precedence over its chain-level
expiry, which supplies the date only when the contract does not carry one.

With no explicit expiry, each provider chooses its nearest expiry independently. If those dates differ,
`data.expiry` is `null` and `data.overlap` carries `not_comparable: true` with both dates in its reason;
the contracts are not compared. When both chains establish the same date, including an explicitly
requested shared expiry, comparison proceeds normally. `data.expiries` names the providers separately
when their available-expiry lists differ.

Missing activity fields stay `null` and a reported zero stays zero in normalisation and comparison;
neither falls through to another field or becomes a synthetic zero.

Yahoo reports zero open interest for contracts expiring the same day, so a `0 vs N` pair is counted
under `open_interest_unavailable`, not as a mismatch.

### `stock_earnings`

Earnings dates, reported-quarter history, estimate revisions and post-earnings price reactions.

Finviz owns the detailed tables; its `earnings_date` is the **last reported** timestamp, which is why
it is returned as `finviz_earnings_date`, separate from `next_earnings_date` (the upcoming release
from TradingView or Yahoo). Finviz never serves as a fallback for the next date: when both calendars
have no upcoming timestamp, were not attempted, or failed, `next_earnings_date` is `null`. A
historical report cannot be reported as a future event.

When the native scanner supplies `recommendation_total`, including zero, `data.tradingview_ratings`
is published even if both earnings timestamps are null. Its fields are `recommendation_mark`,
`rating_analyst_count`, `rating_buy_count`, `rating_overweight_count`, `rating_hold_count`,
`rating_underweight_count` and `rating_sell_count`. The native buckets are Strong Buy, Buy /
Overweight, Hold, Underweight / Sell and Strong Sell, in that same order. Each supplied member
gets `TRADINGVIEW` per-field provenance and remains a successful provider answer when no date exists.
This three-month rating-analyst population is separate from Finviz visible rating firms and
Equibles EPS-estimate contributors. A row with neither dates nor `recommendation_total` is `NO_DATA`.

With `TAPEBASIS_EQUIBLES_API_KEY` configured, Equibles's analyst estimates become an additional leg.
An `eps_estimate_<period>` value is compared at 0.1 % tolerance only when metric, period, statistic,
unit, basis and dimensions match exactly and one candidate matches. The ordinary Finviz row carries no
unit, basis or dimensions, so it produces a `declined_comparisons` entry explaining the missing proof,
not an agreement or a conflict. `eps_estimate_analyst_counts` keys single-source Equibles EPS
contributor counts by that provider's own period label, with `population:
eps_estimate_contributors`. Only numeric `dimAnalystCount` supplies a count; the `analyst` display
string is never parsed and a missing count is null rather than zero. These are neither rating
analysts nor price-target estimators. Without the key, no Equibles request is made and the earnings
envelope's providers and coverage are unchanged.

The optional `sections`, `page` and `page_size` arguments page selected existing Finviz tables rather
than fetching or substituting another history. With no `sections`, the legacy default is unchanged:
12 quarterly rows and up to 200 revisions are visible, with annual and reaction tables retained;
`page_size` does not silently cut this default to 50. An explicit table selection opens its full source
history for one-based positive `page` and bounded positive `page_size`. `table_pages` records each
selected table's `page`, `page_size`, `source_total`, `returned`, `has_more`,
`default_cap_applied` and `upstream_full_count`; top-level `sections` records the actual selection.
`data.quarterly`, `annual`, `revisions` and `price_reactions` hold the selected slices, while
`latest_quarter` remains the pre-page summary.
`fundamental_series` remains opt-in and is not included merely because a table section was selected.
Bad page arguments or sections return `INVALID_ARGUMENT`. These arguments do not change Equibles's
estimate selection or comparison population.

### `stock_extended_hours`

Pre-/post-market price from every independent source that publishes one: TradingView's
`premarket_*`/`postmarket_*` scanner columns, Finviz's after-hours print, Yahoo's 1-minute
extended-hours candles, and StockAnalysis's extended-hours block. The after-hours price is compared
at 0.5 %. Each provider's `after_hours_readings` entry carries `price`, `session`, `timestamp`, a
normalized UTC `as_of_utc` when parseable, `reference_close`, `change`, `change_percent` and
`change_reference`. A missing baseline or print time
stays null. Only like pre-market or post-market windows can be judged. Differing named sessions are
`not_comparable`, and agreement on a shared window requires a usable `as_of_utc` or `price_timestamp`
from both providers in that pair. An undated TradingView print therefore cannot veto a dated
Yahoo/StockAnalysis pair; it remains visible with `match: null` only in its own pairs. StockAnalysis's
pre/post label is retained even if it supplies no timestamp. Yahoo's `as_of_utc` is seconds-preserving,
timezone-aware ISO from the candle, not a string the freshness parser has to guess.

Each session block carries the session's `volume` when the feed reports one, so a pre-market print
can be told apart from a single lot. Yahoo's pre-market reference comes from `reference_close`, its
post-market print from the regular block alongside it. StockAnalysis reads its extended
`previous_close`, Finviz its snapshot's `Prev Close` before falling back to its own extended
change arithmetic, and TradingView recovers the close from its extended print and reported change.
A missing Finviz session or print clock stays null without suppressing that available baseline;
its pairs remain unjudged. These are provider-owned baselines, not an overnight Yahoo baseline
borrowed for a pre/post print. StockAnalysis's block is also served whole as
`stockanalysis_extended_hours`, next to `stockanalysis_regular_close`.

`stock_quote` does not itself return the independent BOATS `overnight` block. Request
`stock_extended_hours` when that session is needed; adding those separate upstream calls to every
quote remains a distinct contract expansion, not part of this metadata repair.

`data.session` names the window the instrument is in right now (`pre_market`, `regular`,
`post_market`, `overnight`), so a caller asking "pre or post" does not have to infer it from which block
happens to be populated. It comes from TradingView's own `current_session` statement, with the newest
Yahoo block as the fallback.

The `overnight` block is the 20:00-04:00 ET window that Blue Ocean ATS trades. It is read natively
through TradingView's `BOATS:` quote websocket and Yahoo's `/v7/finance/quote` request with
`overnightPrice=true`. TradingView's scanner has no BOATS row, and Yahoo's 1-minute chart stops at
after-hours, so neither is substituted for the venue's print. Yahoo uses its `overnightMarketPrice`,
`overnightMarketChange`, `overnightMarketChangePercent` and `overnightMarketTime` quote fields, with
`regularMarketPrice` as the overnight change reference. Yahoo publishes no overnight volume on that
header, so its volume is null rather than inferred from regular trading.

`overnight_source` names the provider whose newest eligible print is in `overnight`. Each provider block
stays in `overnight_readings`, including `print_time`, seconds-preserving ISO `as_of_utc`, the 20:00 ET
window start in `session_window_start_utc`, `is_current`, and venue identity when reported. On prints
sharing that evidenced occurrence, every block's `change` and `change_percent` are calculated from
Yahoo's `reference_close`; `change_reference` states `YAHOO.reference_close`. TradingView's original
BOATS `ch` and `chp` readings remain separate as `reported_change` and `reported_change_percent`, since
they use a different venue baseline. If Yahoo is absent, the reference is invalid, or the occurrences
cannot be shown to match, the normalized change and reference fields are null rather than borrowed from
another close. The reported TradingView fields are still retained.

`overnight_comparison` compares only prints from that same overnight occurrence with usable,
sufficiently close timestamps. These are two readers of one BOATS venue, not independent market venues.
`overnight_errors` reports a failed secondary
endpoint; those errors are appended to the envelope's `errors`, so a `null` overnight block is not
silently indistinguishable from venue no-data. The primary pre/post comparisons remain independent.

Every overnight block carries `is_current` and the aggregate has `overnight_is_current`. After 04:00 ET
the last BOATS print remains available as the last overnight observation with `is_current: false`,
but is not called the live print and cannot displace a pre-market price. TradingView's `out_of_session`
and `streaming` labels alone do not assert that the venue is still trading.

TradingView quote `qsd` frames are deltas. They are merged into the preceding symbol snapshot rather
than replacing it, so a later frame carrying only `lp_time`, volume or another field cannot delete a
price already received. A quiet empty socket is not cached, and receive or rate-limit failures keep
a typed provider error instead of silently becoming `overnight: null`.

Yahoo's candles are requested over two days, not one: `range=1d` stopped returning a `timestamp`
array, so every call reported `NO_DATA` with "unexpected response shape: 'timestamp'" and the session
timeline silently disappeared. Each candle is classified against the session windows of the day it
falls in, which keeps yesterday's regular prints out of today's pre-market block.

### `technical_analysis`

Full indicator stack from TradingView (RSI, MACD, EMAs, Bollinger, ATR, ADX, structure, trade setup).
The request uses the resolved TradingView symbol and venue, including an `EXCHANGE:TICKER`
resolution; the caller's default exchange cannot route a resolved ticker to the wrong venue. If a
resolved symbol has no venue and no exchange prefix, the `exchange` argument remains the fallback.
The scanner request includes `EMA9`, and a supplied value appears as `analysis.ema9`; an absent
upstream value stays unavailable rather than becoming a derived price. A failed or empty TradingView
analysis cannot be presented as successful analysis merely because a price leg answered. Independent
quote legs may remain in `finviz_snapshot` and `yahoo_quote`, but `analysis` is null and
`analysis_available` is false. Empty analysis is `NO_DATA`, a non-object response is `SCHEMA_DRIFT`,
and an ambiguous chart refusal is `UPSTREAM_RATE_LIMIT`, not a false invalid-ticker claim. Provider
exceptions retain their typed details instead of collapsing into an unexplained empty dictionary.
Finviz's snapshot and Yahoo's chart API contribute to price comparison in `cross_check`, with a
0.5 % tolerance. RSI(14) and ATR(14) compare TradingView to Finviz only, at 12 % and 10 %
tolerances. Yahoo does not supply those comparisons or an equivalent volume pair.

Price readings are guarded by print time: TradingView's scanner `update_time`, Finviz's rendered
print time and Yahoo's `market_time` are compared, so two prints from different sessions are reported
as `not_comparable` rather than as a conflict. RSI and ATR are lookback statistics and are judged
without a timestamp guard.

Volume pairs are never treated as equivalent: Finviz's snapshot counts the current partial session
while the consolidated feeds report the last completed one, so the numbers answer different
questions. That is stated in `cross_check.volume.pairs[].not_comparable` rather than presented as a
disagreement. Yahoo's own volume remains visible in `volume_comparison`; with only one supplier it
carries no agreement verdict.

### `stock_backtest`

A single strategy, run **twice**, once on TradingView's chart-websocket OHLCV, once on Yahoo's chart
OHLCV, then compared. Finviz is not asked: it has no history endpoint. TradingView's chart interval
`1M` remains the monthly candle; interval aliases preserve case where it changes meaning. The `period`
argument accepts `1mo`, `3mo`, `6mo`, `1y` and `2y`, with `1m`, `3m` and `6m` month aliases. Unknown
periods, including `5y`, return `INVALID_ARGUMENT` rather than substituting another window.

Compared: total return (1 %), win rate (2 %), trade count (exact), max drawdown (2 %), Sharpe (5 %),
buy-and-hold return (1 %). Identical candles produce identical metrics; a divergence means the two
feeds disagree about the instrument's history, which is worth knowing before trusting either.

For RSI, Bollinger, MACD, EMA cross, Supertrend, RSI pullback, Keltner breakout and triple EMA, a
signal is evaluated only after its bar closes and the entry or exit fills at the following bar's open.
A signal on the final close cannot open a new position. A final bar with no following execution bar
still force-closes an open position at its close and flags that exit in the raw trade list. The
optional per-trade log carries the same execution prices; per-bar equity marking includes the entry
bar's close and applies net costs at exit.

Donchian retains its separate assumption: an intrabar high/low breakout fills at that bar's close.
This is not a close-confirmed signal model, but final-bar entries are suppressed there too. The
`execution_model` block names the mode, signal-to-fill rule, final-bar rule and forced-exit treatment
instead of requiring callers to infer them. It is present on single backtests, comparisons and
walk-forward results.

### `stock_backtest_compare`

The full strategy leaderboard, also computed on both feeds. Adds `winner_comparison`, the winning
strategy on TradingView, the winner on Yahoo, and whether the two feeds pick the same one.

### `market_snapshot`

Global FX, crypto, index and ETF snapshot from TradingView's scanner and Yahoo's chart API, group by
group. Finviz has no equivalent breadth, so it is not asked.

Rows join by the *requested* ticker, not by the symbol the upstream reports back: Yahoo answers both
`JPY=X` and `USDJPY=X` with `meta.symbol: "JPY=X"`, which used to split one instrument into two rows.
Each row carries both providers' prints and an `agree` flag. `all_groups_agree` summarises the whole
snapshot.

For a cross-checked *index* read, use `market_indices`.

### `combined_analysis`

TradingView technical read + sentiment + news, with the underlying price cross-checked against
Finviz's snapshot and Yahoo's chart API. One request, not one per leg.

The price leg is genuinely multi-source. `data.sentiment.provider`, `data.sentiment.scoring` and the top-level
`sentiment_source` name the news-sentiment backend. `fields` does not currently carry separate
analysis or sentiment descriptors.

`data.analyst_targets` carries the TradingView analyst block, alongside the direct
`tradingview_price_target_estimate_count`, `tradingview_rating_analyst_count`,
`tradingview_rating_buy_count`, `tradingview_rating_hold_count`,
`tradingview_rating_sell_count`, five-key `tradingview_rating_distribution` and
`tradingview_rating_summary`. The summary contains the three-month total and all five categories, needs
no institution or analyst names and has its own TradingView `fields` provenance. The target and rating
populations remain distinct, a missing target count is null, and real zero rating buckets stay zero.

`data.news` uses the same merged latest-10 feed as `stock_news` instead of a
Marketaux-only list. Consensus, matching and `duplicates_collapsed` behave the
same way; the news block carries its own `data_provider` so a failed technical
call cannot suppress it.

---

## Finviz-led (7)

Served and labelled `FINVIZ`, explicitly single-source. No other provider has a comparable dataset, so
those legs are marked `NOT_ATTEMPTED`, which is **not** an error and is excluded from `errors`.

`stock_ownership` has one exception to that single-source statement, and only for short interest:
with an Equibles key and a plan response that supplies the dataset it compares Finviz's latest
`short_interest_shares_k * 1000` with an Equibles `shortPosition` carrying the same FINRA
`settlementDate`, in shares. The result is `data.short_interest_consensus`, with any comparison and
single-field provenance added to `comparisons` and `fields`. A different or ambiguous settlement date
is `not_comparable` and reports both sides' dates. The insider and institutional tables are never
merged with another filing population and the envelope remains `FINVIZ`; no key means no Equibles
request. Options summary analytics are not option contract rows and do not enter
`stock_options_chain`.

| Tool | Capability | Notes |
| --- | --- | --- |
| `stock_filings` | SEC filing history | Finviz's SEC feed |
| `stock_ownership` | Insider + institutional ownership, short interest | Several datasets; a failing one is reported without losing the others |
| `stock_peers` | Peer-group companies | No provider has a curated peer list |
| `stock_why_moving` | Finviz editorial explainer for a price move plus the same merged latest-10 news as `stock_news` in `data.news`. If the editorial feed fails `data` is null and the news moves to top-level `news` beside the error. | Finviz editorial |
| `stock_chart` | Rendered PNG candlestick chart | TradingView produces text analysis, not images |
| `stock_dilution` | Dilution risk model (share count, float, cash runway) | Finviz only models dilution-prone companies; others return `NONE` with that reason |
| `stock_screener_filters` | Finviz screener filter catalogue | Finviz's proprietary filter vocabulary |

### `stock_chart`

The normal MCP JSON envelope contains `data.image_base64`, `data.mime_type: "image/png"`,
`data.bytes` and chart dimensions. Decode `image_base64` to obtain the PNG. A remote client does not
need filesystem access. `data.path` and the convenience field `image_path` carry the same
server-local path when a local copy can be written; that path is not a URL and is secondary to the
inline image. A write failure returns the inline image, a `null` path and a warning.

`fv_access.chart` calls `chart_service.get_chart_base64`, which makes one Finviz request and writes
the resulting bytes to local storage when possible. It does not call `download_chart` for a second
copy. At most 32 service-generated PNGs are retained, ordered by modification time. Unknown files in
the chart directory are never deleted. The existing `download_chart` path-only service remains
available for callers that explicitly do not want base64 in the response.

### `market_sentiment`

Two backends, selected at runtime, same payload shape:

| Condition | Backend | Label |
| --- | --- | --- |
| `MARKETAUX_API_TOKEN` set and usable | Direct Marketaux entity sentiment (licensed) | `MARKETAUX` |
| no token, or Marketaux rejected/quota/outage | Finviz headlines scored locally (VADER) | `FINVIZ` |
| neither available | `sentiment_score: null`, `sentiment_label: Unavailable` | `NONE` for sentiment only; `data.news` retains independent coverage |

Both paths are single-source by nature: there is nothing to cross-check a sentiment score against,
so the label names whichever feed supplied the headlines.

The local path is labelled `FINVIZ` because the **headlines are Finviz's**, only the scoring is
ours. Labelling it `TRADINGVIEW` would claim a provenance the data does not have. The licensed path
is direct `MARKETAUX`, not a TradingView alias.

`sentiment_score: null` (not `0.0`) means "nothing could be scored". `0.0` means "the tone is
balanced". Conflating them would dress a data gap up as a finding. Full detail:
[Sentiment](Sentiment).

---

### `bitcoin_market_pulse`

Direct CoinGecko market context labelled `COINGECKO`, from `api.coingecko.com/api/v3`. Its trend and
volatility observations are single-source; they are not fetched through or relabelled as TradingView.
A failed or empty upstream response returns a typed CoinGecko error rather than a substitute provider.

---

## Native TradingView single-source (9)

Served, labelled `TRADINGVIEW`, explicitly single-source, no other provider has the dataset.

| Tool | Capability | Why nobody else can confirm it |
| --- | --- | --- |
| `crypto_top_movers` | Crypto gainers/losers | Finviz does not cover crypto; Yahoo has no movers endpoint |
| `crypto_bollinger_scan` | Bollinger squeeze scan | Same |
| `crypto_volume_breakout` | Volume + price breakout scan | Same |
| `crypto_multi_timeframe` | Multi-timeframe crypto analysis | Same |
| `crypto_multi_agent` | Multi-agent bull/bear debate | Same |
| `futures_market_overview` | Futures overview by category | Neither other provider has futures |
| `futures_top_movers` | Futures gainers/losers | Same |
| `futures_watchlist` | Curated futures watchlist with levels | Same |
| `egx_market_overview` | Egyptian Exchange overview | No EGX coverage elsewhere |

`crypto_multi_timeframe` takes a traded pair with its quote asset, such as `BTCUSDT` or `ETHUSDT`,
not a bare coin name. Its aliases, exchange bounds and cached upstream requests are unchanged.

Note that crypto and futures *quotes* are multi-source, `stock_quote("BTCUSD")` asks TradingView and
Yahoo. It is the scan/analysis endpoints that are TradingView-only.

---

## Investing-only (1)

`investing_quote(symbol, exchange="")` asks Investing.com and nobody else. Success is
`data_provider: INVESTING`, `verification: SINGLE_SOURCE` and `cross_checked: false`. The direct
contract has no `reconciliation_leg` field. Every supplied data field has `INVESTING` provenance.

| | |
| --- | --- |
| Input | Equity or ETF ticker; an exact `EXCHANGE:TICKER` prefix or optional `exchange` argument disambiguates venues |
| Identity | One exact native search result, then a quote page repeating its instrument id, symbol, exchange, currency, supported class and native page path |
| Refused | Ambiguous primary listings, unsupported asset classes, guessed slugs or foreign same-symbol listings, and every search/page identity mismatch |
| Failure | `NONE` with a typed Investing error; no fallback to another provider |
| Timestamps | Regular `lastUpdateTime` and extended `shown_date_time` are separate epoch-ms timestamps |
| Previous close | Never from `lastClose`; only the separately published ETF `prevClose` has verified baseline meaning |

`investing_last_close_value` and `investing_previous_close_excluded` keep the displayed value and the
exclusion reason visible. `investing_analyst` contains only Investing's forecast population, and
`investing_technical_1d` contains its daily model. Neither is a cross-provider comparison, a combined
analyst count or Tapebasis `technical_analysis`. Use `stock_quote` when reconciliation is wanted.

The same provider is a full leg of `stock_quote` and `stock_prices` for exact native equity and ETF
pages. `stock_quote` includes its `market_cap` and `pe_ratio` getters. Market cap with multiple
readings is structurally `not_comparable` because share-count bases and as-of dates can differ;
P/E uses the ordinary 2 % tolerance. The average analyst target remains a TradingView/Finviz-only
comparison. `stock_prices` reads every resolved Investing identity under shared search/page pacing,
with no provider-specific batch cap.

---

## Bloomberg-only (2)

These tools ask Bloomberg and nobody else, so their responses are single-source by construction:
`data_provider: BLOOMBERG`, `cross_checked: false`, `reconciliation_leg: false`. The provider itself
is a full leg of `stock_quote` / `stock_prices`, where it is asked in parallel and its readings
appear in `comparisons`. What these two tools add is Bloomberg's own quote page and its market board.

| Tool | Capability | Notes |
| --- | --- | --- |
| `bloomberg_quote` | Bloomberg's own quote page for one instrument | `print_time` from the last intraday point, never `lastUpdate`; `exchange_delay` states the delay |
| `bloomberg_markets` | Index levels, government benchmark yields, commodities, FX | The only source here of a government yield curve; the board has no per-instrument print time, so nothing is aged or ordered |

### `bloomberg_quote`

For a corroborated price use `stock_quote`, which asks Bloomberg too and compares it. Use this when
the caller wants Bloomberg's reading specifically, or a figure only Bloomberg publishes.

| | |
| --- | --- |
| Providers | `bloomberg.com/quote/<id>` HTML, `__NEXT_DATA__` payload |
| Compared | nothing: this tool asks one provider |
| Delay | `exchangeDelay` (15 Minutes on equities), echoed as `exchange_delay` / `is_exchange_delayed` |
| Print time | `priceMovements1Day[-1].dateTime`, and only when that point's value matches the quoted price |
| Never used | `lastUpdate`, a session sentinel (`...T01:00:00Z`) that is later than the real print |

`print_time: null` with `print_time_missing_reason` is the honest answer when the intraday series
ends somewhere other than the quoted price: a timestamp describing a different number is not a print
time. Symbols resolve through the instrument registry plus a curated alias table (`SPX` to `SPX:IND`,
`EURUSD` to `EURUSD:CUR`, `BRK.B` to `BRK/B:US`), because Bloomberg answers a bad id with a 403 bot
page rather than a 404.

An instrument the registry states Bloomberg does not carry is refused with that reason instead of
being guessed. `WTI` is a spot series with no Bloomberg quote page, and the mechanical fallback
`WTI:US` is W&T Offshore Inc, a different company; `USOIL` resolved to `USOIL:US`, which answers a
robot page. The response is `NONE` with a `NO_DATA` error naming the boundary, and no request is
made. The same identity function decides what the cross-checked tools report, so the id in
`resolutions` is always the id that was fetched.

### `bloomberg_markets`

The board carries 20 rows on one page: index levels, ten government benchmark yields, crude, gold and
FX. The yield curve is the capability no other provider here publishes. There is no per-instrument
print time on the board, so the response says so and no reading is aged or ordered. Treat every level
as a snapshot, not a live tape.

Both direct calls have a separate overall `TAPEBASIS_BLOOMBERG_DEADLINE_SECONDS`, default 12 seconds.
A caller deadline is `TIMEOUT`, distinct from `UPSTREAM_TIMEOUT` for a connection-wait refusal and
`UPSTREAM_RATE_LIMIT` for a cooling-down limiter. Two real upstream failures in succession open a
60-second process-local Bloomberg circuit instead of repeatedly waiting out every request. Cached
quotes remain usable and the provider is not disabled. Circuit state is `closed`, `open`, or
`half_open` during the controlled post-cooldown attempt; only one recovery transport probe is allowed,
success closes it and another real failure reopens it. Cancellation by the caller is not a second
upstream failure. Direct success and failure envelopes expose `bloomberg_circuit` context and a scoped
`degraded` flag.

---

## Equibles-only (20)

These tools call the documented, versioned `https://api.equibles.com/v1` REST API with a Bearer key.
They do not scrape an Equibles page, proxy through another provider or join general market-price
arbitration. Their raw response objects stay in separately named datasets: no value is merged with
TradingView, Finviz, Yahoo, StockAnalysis, Investing.com or Bloomberg. `comparisons` remains empty and
`verification` is `SINGLE_SOURCE` when at least one dataset answers. Two explicitly configured
shared-field adapters are the only exception, described under `stock_earnings` and `stock_ownership`.

All 20 returned envelopes, including configuration/plan denials and transport failures, carry
top-level `attribution: "Data by Equibles"`, `as_of`, `freshness`, `reporting_delay` and `access`.
An available envelope also repeats those fields inside `data`; when every dataset failed, `data` is
null and the top-level contract remains. Malformed caller arguments are rejected before this envelope
is constructed. `params_applied` retains the intended query for each dataset, including when a keyless
refusal means it was never sent. The six established tools preserve their bounded-parameter behavior;
grouped calls validate exact names and reject out-of-range values. There is one request per selected
dataset and no automatic pagination or provider fallback.

`TAPEBASIS_EQUIBLES_API_KEY` is read only from the environment. The key goes only in the
`Authorization` header to the official origin. It is never returned in a URL, response, error,
provenance or diagnostic, and the cache uses a hashed key fingerprint rather than the raw key. There
is no local plan or redistribution assertion variable. A missing key returns `NOT_CONFIGURED` with
`access.status: not_configured`; an actual `401` returns `NOT_CONFIGURED` with `auth_rejected`.

The actual Free, Plus or Pro response decides access. An actual `403` returns `PLAN_REQUIRED` with
`access.status: plan_required`; mixed successful and denied datasets stay `data_provider: EQUIBLES`,
with `access.status: partially_available` and `plan_required_datasets`. Options require the plan that
Equibles documents for those routes, currently Plus or Pro. No denial becomes empty or substituted
data. Redirect responses are refused rather than followed, so credentials cannot be forwarded
elsewhere. After a daily-quota `429`, public quota/reset metadata is retained, no retry is made and
further requests stop until reset. That remembered quota block is process-local and is lost on restart.
Live transcript datasets bypass the cache.

Provider ratings, squeeze scores, predictions and AI briefs can be returned as raw, source-labelled
datasets. They are not Tapebasis recommendations. Analyst-estimate populations remain separate from
rating and price-target populations, and option calculations remain source calculations rather than
a synthesized squeeze or dealer-sign opinion.

### Grouped REST families (14)

Each family takes an exact `dataset` and an optional JSON `filters` object restricted to that route's
documented path and query names. There is no arbitrary URL parameter, runtime schema download,
automatic pagination or fallback to another provider. `tapebasis_tool_map` includes the frozen map;
[Equibles Datasets](Equibles-Datasets) lists all 188 selected JSON GET routes, exact dataset names,
path/query filters, types, required flags and official parameter descriptions. Unknown or unsafe
values are rejected before transport. Published MCP `inputSchema` uses `oneOf` variants per dataset
to expose supported filters, required filters and bounds. This publication does not remove the normal
`dataset`/`filters` callable arguments: real `tools/call` applies the same frozen validation before a
handler or transport runs, including unknown datasets and missing required filters. Non-US listings
use `MIC:TICKER` only where the route documents
it. Account-owned portfolios, organizations, custom data, web-feed trackers and binary/CSV output
are excluded. Institution-copy backtests and direct two-institution portfolio comparison remain
outside this REST surface.

| Family tool | Selected data families |
| --- | --- |
| `equibles_company` | Profiles, financial reports and facts, analyst estimates, debt, valuation and disclosures |
| `equibles_filings` | Filing directories, passages, document lines and full-text search |
| `equibles_investor_events` | Earnings calls, live transcripts, IR materials, events and IPOs |
| `equibles_ownership` | Insider, institutional, beneficial-owner and supply-chain disclosures |
| `equibles_institutions` | 13F filers, reported portfolios, consensus holdings and market activity |
| `equibles_positioning` | FINRA short positions and volume, FTD, off-exchange data and provider scores |
| `equibles_options` | Raw chains and contracts, expirations, sessions and source calculations; Plus or Pro |
| `equibles_market_data` | Quotes, stored OHLCV, intraday bars, technical indicators and corporate actions |
| `equibles_funds` | Fund and ETF directories, holdings, profiles and annual operations |
| `equibles_macro` | FRED and Canadian series, releases and CFTC positioning |
| `equibles_market_context` | Listings, indexes, advisers, screeners, calendars and market observations |
| `equibles_public_policy` | Congressional disclosures and government contract awards |
| `equibles_international` | International filings, ownership and native-report disclosures |
| `equibles_crypto` | Crypto directory, quotes, stored prices and intraday bars |

Example: `equibles_options(dataset="chain", filters={"ticker": "NVDA",
"expiration": "2026-12-18"})` performs one chain GET and returns the raw response under `data.chain`.
Expiration is optional and must be an ISO `YYYY-MM-DD` date. Use
`equibles_company(dataset="financial_statement", filters={"ticker": "NVDA",
"statement": "income"})` for one raw statement. The wrapper adds `family` and `dataset` beside the
named raw block; it does not reshape the upstream dataset into a cross-provider schema.

### Six established tools

### `stock_fundamentals`

| | |
| --- | --- |
| Authentication | `TAPEBASIS_EQUIBLES_API_KEY`; standard route set |
| Symbol | Mechanical US-listed ticker; share classes accept `BRK.B` or `BRK-B` |
| `statement` | `income` (default), `balance` or `cashflow` |
| `year`, `period` | Optional single fiscal period; `period` is `FY`, `Q1`, `Q2`, `Q3` or `Q4` |
| `include_segments` | Include annual revenue breakdown, default true |
| `include_debt` | Include reported balances, instruments and covenant coverage, default true |
| `include_guidance` | Include management guidance and reported actuals, default true |
| Requests | Profile plus statement, then one for each selected optional block; debt pages cap at 25 instruments and 25 reported totals, guidance at 20 releases |
| Returned blocks | `profile`, `financial_statement`, optional `revenue_breakdown`, `debt_profile`, `guidance` |

The profile supplies identity such as CIK and CUSIP when upstream provides them. Statement lines,
original values and units, fiscal period, restatement metadata, accession and filing evidence remain
in the raw blocks. `filedDate` records when a line became public; `periodEnd` is the accounting
observation, not its publication time. Proposed future guidance remains distinct from the reported
actual and its source verdict; no score is calculated here.

### `stock_analyst_estimates`

| | |
| --- | --- |
| Authentication | `TAPEBASIS_EQUIBLES_API_KEY`; standard route set |
| `metric`, `period`, `dimensions` | Optional **exact upstream labels**, not a fuzzy search; maximum 512, 256 and 1024 characters respectively |
| `snapshot_id` | Optional valid UUID from a previous `snapshots` result |
| `limit`, `offset` | One observation page, clamped to 1..100 and 0..100000; no follow-up page is fetched automatically |
| Returned blocks | Complete `analyst_estimates` response, including its snapshots, observations, units, basis, statistic and publication labels |

Source metric values can remain numeric strings to preserve upstream precision. Revisions and
snapshots are observations rather than a consensus target population. Do not combine their analysts
with Finviz or TradingView rating counts, and do not present this data as an Equibles Rating.

### `stock_ownership_flows`

| | |
| --- | --- |
| Authentication | `TAPEBASIS_EQUIBLES_API_KEY`; standard route set |
| `limit` | Page cap for activity, fund, insider and proposed-sale rows, 1..500 |
| `periods` | Requested 13F periods, 1..500; this is one request, not repeated pagination |
| `include_insiders` | Include Form 4 insider transactions, default true |
| `include_fund_owners` | Include N-PORT fund ownership, default true |
| Requests | Ownership, activity and proposed sales, plus each selected optional block |
| Returned blocks | `institutional_ownership`, `institutional_activity`, `proposed_sales`, optional `insider_transactions`, `fund_owners` |

These populations have different legal meanings and reporting schedules. 13F positions commonly
arrive up to 45 days after quarter end; N-PORT report dates vary by fund; Form 144 proposed sales are
intentions, not completed transactions; Form 4 filings are event-driven and generally due within two
business days. Keep accession, report and transaction dates with each row. There is no proprietary
ownership, insider-sentiment or squeeze score.

### `stock_short_positioning`

| | |
| --- | --- |
| Authentication | API key; actual API plan response decides access, with no local paid-plan gate |
| `limit` | Rows per selected dataset, 1..500; one page per dataset |
| `start_date`, `end_date` | Optional inclusive `YYYY-MM-DD` filters; malformed dates are refused before transport |
| `include_fails_to_deliver` | Include SEC FTD balances, default true |
| `include_off_exchange` | Include weekly FINRA ATS/OTC transparency, default true |
| Requests | Short interest and short volume, plus each selected optional block |
| Returned blocks | `short_interest`, `short_volume`, optional `fails_to_deliver`, `off_exchange_volume` |

Short interest is published twice monthly and uses its settlement date. Short volume covers the
FINRA facility-reported subset, not consolidated tape volume. SEC fails-to-deliver arrives in
half-month batches with approximately two weeks of delay. Off-exchange observations are weekly and
also delayed. None of these series is live and no squeeze score is derived from them.

### `stock_options_analytics`

| | |
| --- | --- |
| Authentication | API key; Equibles documents Plus or Pro for option datasets and the actual response decides |
| `expiration` | Optional `YYYY-MM-DD` expiration for the summary |
| `max_expirations` | Term-structure cap, clamped to 1..12 |
| Requests | One option summary plus one term structure |
| Returned blocks | `options_summary`, `options_term_structure` |

The raw blocks retain open interest, put/call ratios, max pain, implied volatility, expected move,
`underlyingCloseDate`, `openInterestDate` and the provider's `delayed` flag when supplied. Max pain
and expected move are source calculations, not forecasts. `expiration` is a future schedule and is
never used for `as_of`. Quote timing follows the account's actual plan; an absent or false delayed
flag is not evidence of real-time access.

This tool is separate from `stock_options_chain`: the existing Finviz/Yahoo contract, comparison and
volume/OI semantics are unchanged, and neither tool's values are merged into the other.

### `stock_price_history`

| | |
| --- | --- |
| Authentication | API key; actual API plan response decides access |
| `limit` | One page of 1..500 bars; no automatic pagination |
| `start_date`, `end_date` | Optional inclusive `YYYY-MM-DD` session filters |
| `interval` | `daily` (default), `weekly` or `monthly` |
| Returned blocks | Complete `price_history` object |

Open, high, low, close and volume are the source's split-adjusted traded fields. `adjustedClose`
also reflects cash dividends, but the provider does not certify a consistent total-return series.
Currency and original values are preserved. This is stored history, not a live-price feed and never
a reconciliation leg for `stock_quote` or `stock_prices`.

### Freshness and errors

The top-level `as_of` is the newest **observation timestamp actually present** in the returned
datasets. `freshness.datasets` retains earliest and latest dates per block and identifies date-only
values. It does not use local cache or response time to manufacture freshness. A failed or denied
dataset still appears in `reporting_delay` and has a null timestamp in `freshness.datasets`.

`401` maps to `NOT_CONFIGURED` and `auth_rejected`; `403` maps to `PLAN_REQUIRED`. A missing listing or period maps to
`NO_DATA`, quota exhaustion to `UPSTREAM_RATE_LIMIT`, and malformed upstream JSON to `SCHEMA_DRIFT`.
Other status and transport errors are sanitized; upstream prose is not echoed. A result is not
silently downgraded to another provider or to an empty success.

---

## Ops (2)

| Tool | Purpose |
| --- | --- |
| `tapebasis_health` | Read the cached drift/outage verdict and per-provider rate-limit state, `refresh=True` to probe now, or `accept_baseline=True` to accept the shape being served |
| `tapebasis_tool_map` | Return this catalogue, including the frozen Equibles dataset/filter map, with no upstream call |

---

## Choosing a tool

| You want | Use | Multi-source? |
| --- | --- | --- |
| One stock's price and fundamentals | `stock_quote` | Yes, on the quote fields |
| A crypto or FX quote | `stock_quote` | Yes where both carry it (FX day change excepted) |
| Many stocks' prices | `stock_prices` | Per row |
| A market scan | `stock_screener` | On price, per row |
| Index levels | `market_indices` | Yes |
| Headlines | `stock_news` | Merged stories, with per-story provider corroboration |
| How the market feels | `market_sentiment` | Single-source score; merged news has its own label |
| Options chain positioning | `stock_options_chain` | On volume/OI |
| Equibles option analytics | `stock_options_analytics` or `equibles_options` | No, isolated Equibles datasets; actual plan response decides access |
| Equibles SEC fundamentals or guidance | `stock_fundamentals` | No, isolated Equibles blocks |
| Verified analyst observations without a rating | `stock_analyst_estimates` | No |
| 13F, N-PORT, insider or Form 144 flows | `stock_ownership_flows` | No |
| Short, FTD or off-exchange history | `stock_short_positioning` or `equibles_positioning` | No, actual plan response decides access |
| Equibles stored OHLCV | `stock_price_history` or `equibles_market_data` | No, actual plan response decides access |
| Other selected Equibles REST data | `equibles_*` family tools, exact `dataset` and `filters` | No; one JSON GET, no pagination/fallback |
| Filings, ownership, peers | `stock_filings`, `stock_ownership`, `stock_peers` | No, Finviz; only same-date short interest may add Equibles |
| Government bond yields | `bloomberg_markets` | No, Bloomberg-only |
| Investing.com's own equity or ETF quote | `investing_quote` | No: one provider asked; exact native identity, no fallback |
| Bloomberg's own quote reading | `bloomberg_quote` | No: one provider asked, delay-labelled |
| Crypto / futures scans | `crypto_*`, `futures_*` | No |
| Strategy validation | `stock_backtest`, `stock_backtest_compare` | Yes, two OHLCV feeds |
| Everything about one stock | `combined_analysis` | Price leg only |

## Related

- [Response Contract](Response-Contract): how to read any of these
- [Design Decisions](Design-Decisions): why some tools are single-source by nature
