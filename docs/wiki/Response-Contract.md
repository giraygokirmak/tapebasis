# Response Contract

Every tool returns the same envelope. Learn it once and every tool is readable.

## Provider coverage states

| `data_provider` | `verification` | Meaning | What an agent should do |
| --- | --- | --- | --- |
| `ALL` | `MULTI_SOURCE` | Every active provider that was asked answered | Quote the numbers; `fields` names which provider each value came from, `providers_answered` the legs that answered |
| `PARTIAL` | `MULTI_SOURCE` | More than one answered, but at least one active requested provider produced nothing | Quote the numbers, name the missing coverage and read `errors` for why. Disabled capabilities do not create this state |
| Legacy diagnostics | No live coverage value; disabled compatibility calls use `NONE` | `errors: []`, `availability: DISABLED`, `attempted: false`, explicit `tradingview.provider: TRADINGVIEW`, `code: NOT_ATTEMPTED`, and `provider_calls.not_attempted` | Treat this as auditable local disabled state, not an attempted provider or network failure |
| `MARKETAUX` | `SINGLE_SOURCE` | Direct Marketaux entity sentiment answered | State the direct origin. Merged news has separate coverage |
| `COINGECKO` | `SINGLE_SOURCE` | Direct CoinGecko bitcoin market context answered | State that it is direct, single-source and not corroborated |
| `FINVIZ` | `SINGLE_SOURCE` | Only Finviz answered | Same, from the Finviz side |
| `YAHOO` | `SINGLE_SOURCE` | Only Yahoo Finance answered | Same, from the Yahoo side |
| `SA` | `SINGLE_SOURCE` | Only StockAnalysis answered | Same; note it covers US equities and ETFs only |
| `INVESTING` | `SINGLE_SOURCE` | Only Investing.com answered | Same; native verified equities and ETFs only, with ambiguity and identity mismatches refused |
| `BLOOMBERG` | `SINGLE_SOURCE` | Only Bloomberg answered | Same, but state `exchange_delay` / `print_time` before calling a price live |
| `EQUIBLES` | `SINGLE_SOURCE` | One or more named Equibles datasets answered | Keep each dataset separate and single-source. Preserve `Data by Equibles`, `as_of`, `reporting_delay` and `access`. This label remains even when another requested dataset failed |
| `NONE` | `UNAVAILABLE` | No provider supplied the primary value | Say the primary value is unavailable. Do not invent one; an independently labelled `news` block may still be present |

`verification` is derived, never independent: `ALL` and `PARTIAL` → `MULTI_SOURCE`, a single provider
including `EQUIBLES` → `SINGLE_SOURCE`, `NONE → UNAVAILABLE`.

**Equibles is a separate single-provider contract, not a general reconciliation leg.** The 20 Equibles-only
tools and 14 grouped family tools return raw upstream objects in named datasets with empty `comparisons`. `fields.<dataset>` says
`source: EQUIBLES`, `supplied: [EQUIBLES]` and has no compared population. If one dataset fails but
another answers, the response stays `EQUIBLES`, never `PARTIAL`: `PARTIAL` would incorrectly claim
multi-source coverage. `errors` names the failed dataset and `providers_answered` remains only
`[EQUIBLES]`. If every dataset fails, the state is `NONE` with `data: null`.

The Equibles-only fields below are present at the top level of each returned tool envelope, on
success, configuration/plan denial and transport failure. Invalid caller arguments, such as a malformed date,
snapshot UUID, unsupported statement, period, interval or non-US ticker, are rejected before this
envelope is built. Their validation errors therefore do not masquerade as an Equibles provider
response:

| Field | Contract |
| --- | --- |
| `attribution` | Exact string `Data by Equibles`; it must stay attached when the data is redistributed |
| `as_of` | Newest provider observation timestamp found across returned datasets, or null. It is not the fetch or cache time |
| `freshness` | Object with `basis`, `datasets`, delay statement and observation note. Per dataset it keeps earliest/latest dates and date-only precision; failed datasets retain null dates |
| `reporting_delay` | Source and reporting schedule for every requested dataset, even unavailable ones. Filing observation dates are not publication times. Live transcripts are not cached; options follow the actual paid-plan response |
| `access` | `status` is `configured`, `not_configured`, `auth_rejected`, `plan_required` or `partially_available`; `configured` reflects usable key presence, not a verified plan. Includes the actual-response plan rule, requirement and terms URL. Plan denials add `plan_required_datasets`; failures add an explicit no-substitution statement |
| `params_applied` | Intended query per dataset, sent unchanged when transport occurs. Legacy bounded tools report clamps; grouped tools reject out-of-range values. A keyless denial retains intended queries even though none was sent; a parameterless dataset has `{}` |
| `comparison_policy` | Exact statement that no Equibles value is merged with another provider |

The only credential setting is `TAPEBASIS_EQUIBLES_API_KEY`. There is no local plan or redistribution
assertion and no pre-request paid-plan denial. A real upstream `403` maps to `PLAN_REQUIRED`. Partial
dataset denials produce `access.status: partially_available` and `plan_required_datasets`, rather than
silently dropping denied datasets. A missing key reports `NOT_CONFIGURED` with `not_configured`;
an actual `401` reports `NOT_CONFIGURED` with `auth_rejected` and marks the key unusable.

The API key is only ever sent as the Bearer `Authorization` header to the documented official API
origin. Redirects are refused, upstream error prose is sanitized, and no raw credential appears in
responses, errors, URLs, provenance or cache identity. A daily-quota `429` makes no retry and retains
public reset/quota metadata; further requests are held until that reset.

Equibles `freshness` deliberately has a different shape from the reconciled market `freshness`
documented below, because there is no provider arbitration. An option `expiration` is excluded from
observation extraction: it schedules a future contract, it does not date the supplied calculation.

**`ALL` means every provider that was asked answered, and `PARTIAL` is the honest label when one did
not.** A provider that was asked and failed is still part of the ask set, so a response carrying its
error cannot claim `ALL`: that would state complete coverage while the same payload lists the
failure. `PARTIAL` says the values are served but a leg was asked and produced nothing, and
`errors` names it. A provider that was never asked (no endpoint for this request) is recorded as
`NOT_ATTEMPTED` and does not affect the label at all.

**`ALL` does not mean "the values agree".** It means every provider *asked* answered. Agreement is a
separate axis, reported per field in `comparisons[].match` and summarised in `notice`/`warnings`.
Providers answering but diverging is still `ALL`, with the conflict named.

**`ALL` never applies to a single compared value.** `data_provider` describes the call's coverage;
each compared value in `data` came from exactly one provider, and `fields.<field>.source` says which.
Multiple providers answering means the price was cross-checked across those providers, not that
`data.price` is a number they produced together.

**Composite news has its own coverage.** `stock_news` resolves symbols and asks Finviz, Yahoo and
the direct Marketaux API. Without a token, `errors` attributes `NOT_CONFIGURED` to `MARKETAUX`, not
to a provider that supplied another feed. This direct API is not a retired provider's licensed feed,
and sponsor or widget output is never market data. The other feeds still supply
their real headlines, and this leg's failure is not a health-monitor verdict. An unidentifiable symbol
adds `INVALID_TICKER`, separate from an identified symbol with no current headlines. StockAnalysis and
Bloomberg have no symbol-news adapter and
are not credited. For `market_sentiment`, `combined_analysis` and
`stock_why_moving`, the top-level `data_provider` describes the primary sentiment, analysis or
editorial leg, not the merged news. `data.news` also appears as top-level `news`; both carry their
own `data_provider`, `providers_answered`, `errors` and technical `provider_calls` audit. A primary
failure can therefore return `NONE` while real news remains available. If the Finviz editorial leg
fails, `stock_why_moving` keeps `data: null` and exposes its independent news only at top level.

**Provider-specific analyst details stay separate, with name-free summaries in `data`.**
Finviz and Investing each retain their own targets, ratings and population counts. These are
independent observations, never a combined count, shared recommendation denominator or cross-provider
consensus. No retired provider target, forecast or rating request supplies an analyst block.
Provider-prefixed scalar counts and rating summaries in `data` mirror only their named provider.
The summaries need no institution or analyst names.

Finviz's `rating_firm_count` counts distinct non-empty firm names in its shorter visible ratings table,
not contributors to its average target. A row needs no firm or analyst identity for its rating counts;
a missing firm invents no name and does not remove the row. `rating_action_count` counts those source
rows, and
`rating_distribution` classifies each row's final rating label as `buy`, `hold`, `sell` or
`no_rating`, with unrecognized final labels in `unclassified`; it is not a distinct-firm or total
analyst population. These derived row counts can differ from Finviz's displayed summary, which uses
its first valid rating per distinct firm. Each source `ratings` row retains `rating` and `priceTarget`,
and adds normalized `rating_from`, `rating_to`, `rating_category`, `rating_category_match`, numeric
`price_target_from`, `price_target_to` and `implied_upside`. The match metadata is `known_phrase`,
`known_qualifier` for an audited modifier such as High Conviction, `unclassified` for unfamiliar text,
or null without rating text. The upside is an unrounded decimal ratio, for example 0.25 for 25 %,
calculated from the newest target and only the same response's SSR `lastClose`.
`implied_upside_reference_price` and
`implied_upside_unit` make that explicit. Missing, nonpositive or non-finite target or reference values
remain null, as does an upside that cannot be represented as a finite number. Another provider's price
is never substituted. `includes_previous_ratings`, `as_of` and the
source list expose the derivation. Finviz's `rating_label_counts` separately preserves the exact
last-label counts rather than erasing Overweight, In-line or Mkt Perform into their broad classes;
missing last labels are recorded in `unlabeled_row_count` and remain in the total.

Counts and provider blocks do not form agreement, consensus or independent editorial verification.
Investing's forecast target, Buy/Hold/Sell distribution and count-derived summary remain its own
population. They are not added to Finviz counts, and Investing's daily technical verdict is not
Tapebasis `technical_analysis`.

For payload-only readers, `stock_quote.data` also repeats the counts as provider-prefixed fields with
their own single-source provenance. Retired provider-prefixed analyst fields and
`tradingview_rating_summary` remain null. No retired request, error or summary provenance is created.
`finviz_rating_summary` has the visible-rating-row total and Buy, Hold, Sell, No Rating and
Unclassified counts; direct Finviz Buy/Hold/Sell counts are also supplied. Finviz `label_counts`
preserves the exact last labels without collapsing their names into the broad class map, and
`unlabeled_row_count` reconciles blank labels to the same total. No summary requires institution or
analyst names, merges provider populations or claims a common recommendation denominator.
`combined_analysis.data.analysis` is null, its `analyst_targets` object is empty, and
`unavailable_features` states both retired absences without adding requested scope or an error.
A real zero bucket differs from a null missing observation, and a `NONE` quote has no analyst keys
in its empty `data`. A supplied Finviz empty-row count is zero, while a wholly absent rating
observation leaves its summary null. An observed empty Finviz list retains zeroed counts.

**An analyst count is only ever its declared population.** Price-target estimators, rating analysts,
visible rating firms, EPS-estimate contributors and rating action rows are five different scopes.
`stock_earnings` may additionally carry single-source
`eps_estimate_analyst_counts[eps_estimate_<period>]` from Equibles, keyed by its own period. Only a
numeric `dimAnalystCount` supplies the count: the human-readable `analyst` string is retained but not
parsed. A missing count is null, a supplied zero remains zero, and EPS contributors never enter a
rating or price-target denominator.

### Optional Equibles comparison scope

`PROVIDER_ORDER` names the ordinary market legs. `RECONCILIATION_PROVIDER_ORDER` additionally
contains `EQUIBLES`, but it admits no request on its own: only `stock_earnings` and the optional
short-interest cross-check in `stock_ownership` create an authenticated Equibles attempt, after
key-presence and symbol gates pass. The 20 dedicated Equibles tools remain separate.

Without `TAPEBASIS_EQUIBLES_API_KEY`, no adapter function is called. Consequently `EQUIBLES` does not
appear in `providers_answered`, `sources`, `errors`, `fields` or `comparisons` for those tools, and
other agreeing providers retain their existing `ALL` or `PARTIAL` label. Nothing interprets the
absence as a failed provider. With a key, only a proven-equivalent observation joins a comparison:

* An EPS estimate requires an exact metric/period/statistic/unit/basis/dimensions context. Otherwise
  `declined_comparisons` names the field and reason. Neither `match: true` nor `match: false` is
  asserted on insufficient proof.
* Short positions require exactly one Equibles row with Finviz's same FINRA settlement date after
  converting thousands into shares. Any other period is `not_comparable`; no ownership or filing
  population is merged.

Historical stored prices never enter live-quote arbitration, and option-summary analytics never
become contract rows.

News `providers_answered` means providers that supplied at least one valid headline, not merely a
successful HTTP response. `data.provider_calls` in the news block preserves the lower-level call result;
the outer `provider_calls` follows the served-story coverage. An empty successful payload is asked,
with no answer in that outer coverage and no invented request failure. Stories
are newest first, defaulting to 10 and capped at 50 on request. Unknown publication times sort last
and stably. Same-provider duplicates never create `consensus`; a corroborated story requires at
least two providers. Even that is not independent editorial verification because outlets can carry
one syndicated wire report. Fewer stories than requested are returned at their true `count`, with
`shortfall_reason`, never filler.

**`ALL` does not mean every provider in the catalogue.** A tool asks only the active providers that
could serve the field. If Yahoo and Bloomberg answer while Finviz has no page for the instrument,
that response is `ALL`: every active provider *asked* answered. `providers_answered` lists exactly
which ones contributed. Disabled compatibility statuses never join this scope.

**`ALL` can include Investing.com, Bloomberg and StockAnalysis.** They are entries in `PROVIDER_ORDER`,
so `stock_quote` and `stock_prices` ask every capable one in parallel and count it in `ALL` /
`providers_answered`. Investing is ordered after StockAnalysis and before Bloomberg and admits only
an exact native equity or ETF page.

What Bloomberg never does is win a comparison it cannot make: its equity and index
prints are exchange-delayed, so a pair of prints a delay length apart is reported as
`not_comparable` with the delay named, and it is last in the freshness tie-break so a delayed page
cannot outrank a live print. Agreement with Yahoo on statics is weak corroboration, not two
witnesses, which `notice` does not claim otherwise.

StockAnalysis covers US equities and ETFs only, and its quote surface is the same consolidated tape
Yahoo serves, so that pair is weak corroboration for the same reason. Anything it does not carry
(indices, FX, crypto, commodities, foreign listings) resolves to *not carried* and is recorded as
`NOT_ATTEMPTED`, never as an error.

The `bloomberg_*` tools are the single-source case: they ask that one provider, so they return
`BLOOMBERG` / `SINGLE_SOURCE` plus `cross_checked: false` and `reconciliation_leg: false`.
`investing_quote` likewise asks only Investing.com and returns `INVESTING` / `SINGLE_SOURCE` with
`cross_checked: false`, but its envelope does not add `reconciliation_leg`. Its miss or failure is
`NONE`, with a typed error and no provider fallback.

## Fields

### `data_provider`
`"ALL" | "PARTIAL" | "FINVIZ" | "YAHOO" | "SA" | "INVESTING" | "BLOOMBERG" | "MARKETAUX" |
"COINGECKO" | "EQUIBLES" | "NONE"` are possible coverage values. `TRADINGVIEW` remains a retired
enum/display compatibility label, not live coverage. Disabled calls are `NONE`, with the exact audit
state above. The single most important field in the response.

### `verification`
`"MULTI_SOURCE" | "SINGLE_SOURCE" | "UNAVAILABLE"`. Convenience mirror of the table above.

### `providers_answered`
The provider labels that actually produced data for this response, in display order. Use this, not
`data_provider` alone, to state coverage precisely ("every provider that was asked answered" vs "only
some answered"). Neither `data_provider` nor `verification: MULTI_SOURCE` is agreement evidence:
`MULTI_SOURCE` means several providers answered, including a partial response. Read the relevant
`comparisons[].pairs` and `fields` descriptor for field-level agreement.

### `notice`
One sentence, written to be relayed verbatim to a user. It always names the provider state. When
providers disagree it names the disagreeing fields and says every reading is in `comparisons`. When a
field could not be compared it says why. When the health monitor has seen drift, a `WARNING` is
appended.

### `data`
The primary reconciled payload plus any documented sibling block, such as `data.news`. Its shape is
tool-specific (a dict for `stock_quote`, a list for `stock_prices`, a nested object for
`market_indices`). Read a value with its `fields` descriptor; merged news has the separate coverage
described above. Independently available news can also appear at top-level `news` when a failed
primary leg leaves `data: null`.

**One value per compared field.** `data` holds exactly one price, the reading whose market print is
newest. Every original stays in `comparisons`, and `freshness` records which one won and why. An
agent never has to reconcile several numbers to answer "what is the price", but it can always audit
the choice.

**The price is the live print, and it names its session.** The field that looks like "the price" is
the regular session's value, and it stops moving when that session ends. Before comparison, each
provider's reading is moved to the print that provider would call current: Yahoo's `fulldayPrice`
when it differs from `regularMarketPrice`, StockAnalysis's `extended_hours` block when it names a
session, or Finviz's independently rendered live print. `stock_quote` publishes the result as `data.session` (mirrored at the envelope level), and
`stock_prices` per row. Investing selects its regular or extended print only from a verified page and
uses that print's own epoch-ms timestamp. `pre_market`, `regular`, `post_market` and `overnight` are
the values; a print whose session cannot be determined carries `session: null` rather than a guess.

The same session owns the baseline. `change_percent` and `previous_close` describe the print beside
them, not an older session's close, so the three numbers in a row are internally consistent: computing
`(price - previous_close) / previous_close` reproduces `change_percent`. A row that paired a live
pre-market price with a baseline two sessions old would report a day change no provider published.

The baseline is recovered from the print's own change, as `price / (1 + change/100)`. That is the number
the provider itself divided by, so it is exact rather than approximate, and it keeps the reference
session right: a regular print is measured against the prior session's close and an extended print
against the last regular close. Those are different numbers, so one branch's baseline is never reused
for another's.

The session names the print that was served, not a leg that was merely asked. A delayed feed states the
window it is in, and while it lags, that statement describes a print the row is not serving. The label
therefore follows the winner's own print, so two tools asked about the same symbol at the same instant
cannot disagree about its session. `data.price_field` names the provider field that print was read from,
so the move away from a stale regular value is visible on the payload rather than only in the docs.

### Investing identity and session boundaries

Investing resolves only native equity and ETF identities in `stock_quote`, `stock_prices` and direct
`investing_quote`. A bare query must identify one primary listing; an exact exchange can disambiguate
venues. The fetched page must repeat the search result's numeric instrument id, symbol, exchange,
currency, class and native path. Ambiguity, an unsupported class, or any mismatch is refused rather
than replaced with a guessed page or another same-symbol listing.

Within Investing, `instrument.price.lastUpdateTime` dates the regular quote and the selected extended
block has its own `shown_date_time`; both are epoch milliseconds converted to UTC ISO. One timestamp
never dates the other's print. `lastClose` stays in `investing_last_close_value` and never populates
`previous_close`; an ETF can use only its separately published `keyStatistics.prevClose`. The direct
tool retains the exclusion reason under `investing_previous_close_excluded`.

Investing's analyst and `investing_technical_1d` extras carry `INVESTING` single-source provenance.
They do not combine with Finviz's independently labelled analyst population or become Tapebasis `technical_analysis`,
and analyst counts are never added. `investing_quote` returns `INVESTING` on success or `NONE` with a
typed error on failure, never another provider's fallback number.

### `fields`
Per-field provenance, one descriptor per key in `data`:

```jsonc
{
  "price":  { "source": "FINVIZ",
              "supplied": ["FINVIZ", "YAHOO", "SA"],
              "compared": ["FINVIZ", "SA"],
              "agreement": true },
  "peers":  { "source": "FINVIZ", "supplied": ["FINVIZ"], "compared": [], "agreement": null }
}
```

`data` holds exactly one value per compared field, so that field has exactly one `source`: the
provider whose reading was placed there. **A compared field is never labelled with more than one
provider**, because a value sourced from multiple providers does not exist: their readings were
compared, one was chosen, and `source` names the one that was. The earlier `{"price": "ALL"}`
spelling collapsed that distinction and read as if the number were a joint product of every provider.
Composite `data.news` is the documented exception: it is a merge of stories, not a chosen numeric
reading, so its `source` is `null` and its `coverage` describes the contributing feeds. When a tool
has no observation, such as an unavailable sentiment score, its field descriptor has `source: NONE`
and empty `supplied` and `compared` lists. It does not turn a missing score into a neutral
value or assign the independently fetched `data.news` block to the sentiment backend. The news descriptor
retains its own coverage and providers.

The descriptor separates the facts that used to be fused:

| Key | Meaning |
| --- | --- |
| `source` | The one provider whose compared reading is in `data`. Never `ALL` or `PARTIAL`; `NONE` for no observation, `null` for the composite `news` object |
| `coverage` | Present on composite `news`: its own `ALL`/`PARTIAL`/single-provider/`NONE` coverage |
| `supplied` | Every provider that returned a reading for this field, in display order. This answers "who answered" |
| `compared` | Every provider whose reading was actually judged against another one. Never wider than `supplied` |
| `agreement` | `true` every compared pair agreed, `false` a real disagreement, `null` nothing was judged |

**`supplied` and `compared` are different questions, and the difference is not cosmetic.** A provider
can answer a quote yet omit a field another provider supplies. Usually a provider returns one field
rather than another, and the served scalar still comes from a single provider. When multiple returned
dictionaries carry that field, their comparison decides which reading wins; disagreement is the contrary
case. `supplied` also covers statics such as peers and profile fields on providers that carry no
comparable quote. In that case the descriptor exposes that limitation rather than silently implying
another confirming read. Reading `agreement: true` as
"every provider agreed" was the mistake the split exists to stop. `supplied` says who answered;
`compared` says whose reading actually corroborated the number in `data`; `agreement` describes
exactly that second set. A field a tool serves but does not cross-check (`previous_close` on
`stock_prices`, a peer list) has an empty `compared` and a `null` `agreement`, even when multiple
providers supplied it. A `stock_prices` row's `field_comparison_notes` maps each affected
price/change field to `not_compared`, the suppliers left outside comparison, and `reason`, the
timestamp or field-scope reason. The `supplied`/`compared` difference needs no silent inference.

`providers_answered` names who answered for the response as a whole, which is a third scope again.
The three differ on any tool with uneven coverage: a quote gets its price from several providers but its
peer list from Finviz alone.

To go one step further: `comparisons[].values` holds every provider's raw reading keyed by label, and
`sources[fields.<field>.source]` names the upstream that produced a chosen scalar. For composite
`data.news`, `source` is `null`, `coverage` carries the news call's provider state, `supplied` lists
feeds with valid headlines, `compared` is empty and `agreement` is `null`. These are not claims
about a numeric comparison. Per-story matching lives in `data.news.items[].providers` and
`data.news.items[].consensus`, whose meaning is limited to provider corroboration.

### `provider_calls`

`asked` lists attempted provider calls, `answered` lists providers whose values were served, and
`did_not_answer` contains requested failures included in `errors`. Unresolved instrument identities
are not attempted empty quotes. `finalize` records these labels in display order, with the response
coverage. Its `not_attempted` names only the retired compatibility leg; ordinary out-of-scope legs
stay absent rather than falsely implying an Equibles or market request was withheld. A provider that answers but supplies no compared field remains `asked`
and can have its own error, but is not claimed among providers that supplied the payload. The
special disabled compatibility block remains the local, narrower diagnostic shown below.

### `comparisons`
One row per compared field:

```jsonc
{
  "field": "price",
  "values": { "FINVIZ": 332.33, "YAHOO": 331.9 },  // verbatim
  "match": true,          // null when no pair could be compared
  "diff": 0.43,           // absolute gap between the readings
  "diff_pct": 0.1294,     // gap divided by the larger absolute reading, %
  "tolerance_pct": 0.5,   // threshold this field was judged against
  "chosen": "FINVIZ",     // which reading went into `data`
  "pairs": [              // every pairwise comparison, so no pair is hidden
    { "between": ["FINVIZ", "YAHOO"], "tv": 332.33, "fv": 331.9,
      "match": true, "diff": 0.43, "diff_pct": 0.1294, "tolerance_pct": 0.5 }
  ]
}
```

`match` is the aggregate: `true` when every comparable pair agrees, `false` when any pair disagrees,
and `null` when no pair could reach a verdict, whether because fewer than two providers supplied a
reading or because every pair was unusable. `notice` says `Compared fields agree within tolerance`
only when at least one comparison reached agreement. When comparisons exist but none reached a
verdict, it instead says `No compared fields reached an agreement verdict.`

The legacy `tv`/`fv` keys inside a pair are historical local positional names for the first and
second reading. They are not live provider evidence. The `between` list names the actual providers
unambiguously and is the field to read.

### `comparisons[].not_comparable`
Set on a field whose readings cannot be legitimately compared, with the reason:

```jsonc
{
  "field": "change_percent",
  "values": { "FINVIZ": 0.13, "YAHOO": -1.8976 },
  "match": null,
  "not_comparable": true,
  "pairs": [
    { "between": ["FINVIZ", "YAHOO"], "match": null,
      "not_comparable": "prints belong to different sessions (2026-11-03 and 2026-11-04); this field is measured against a session-relative baseline, so the readings are not comparable" }
  ]
}
```

A day-change percentage or a session volume is measured against the previous close of the session the
print belongs to. Two providers looking at different sessions legitimately differ, so calling that a
"conflict" would be a false alarm. The pair is excluded from the agreement decision, every reading
stays visible, and the field is listed in `warnings` as not cross-checked. The reason in
`pairs[].not_comparable` says which guard fired: different session dates, a print past the age
ceiling, or no print time to prove the observation.

`not_comparable` is also used for a field that has **no shared definition**, where no timestamp check
can help. Spot FX has no single official previous close, so `change_percent` on an FX instrument is
always reported from every provider and never compared, with that reason stated. `stock_quote` treats
`market_cap` similarly when multiple providers supply it: providers can use different share-count
bases and as-of dates. Investing supplies `market_cap` and `pe_ratio`, but P/E keeps its ordinary 2 %
comparison while market-cap readings stay provider-labelled and unjudged. Every guard is
one-way: it can lose a comparison, never invent a conflict.

For a multi-value pair, non-numeric values and blank symbols also stay in `pairs`, with `match:
null` and a `not_comparable` explanation. An unusable pair is therefore never an invisible omission
or a source of agreement. `match: null` **without** `not_comparable` means fewer than two providers
supplied a reading. `match: false` is a real disagreement.

`stock_extended_hours` compares only the active or evidenced pre-market/post-market window, not a
post print from yesterday against a pre print from today. Differing named windows and undated reads
in a shared window are both `not_comparable`. A missing `as_of_utc` or `price_timestamp` invalidates
only the pairs containing that print, not an independent dated pair such as Yahoo/StockAnalysis.
Yahoo candle timestamps
are emitted as parseable, UTC-aware ISO. Every `after_hours_readings` entry retains its session,
print time, baseline and derived change, including null values when those facts are unavailable.

### `freshness`
Present when a comparison actually happened **and** at least one provider reported a usable print
time. Tools that compare non-price fields (index levels, row counts) omit it entirely rather than
announce that no timestamp existed:

```jsonc
{
  "finviz": "2026-11-04T15:42:00+00:00",
  "yahoo": "2026-11-04T15:39:00+00:00",
  "sa": "2026-11-04T15:39:00+00:00",
  "investing": "2026-11-04T15:40:00+00:00",
  "bloomberg": "2026-11-04T15:30:00+00:00",
  "chosen": "FINVIZ",
  "decision": "newest",
  "newest_print": "2026-11-04T15:42:00+00:00",
  "reason": "FINVIZ printed most recently (2026-11-04T15:42:00+00:00)"
}
```

These are **print** times, not fetch times. `decision` is the machine-readable outcome; read it
instead of parsing `reason`:

| `decision` | Meaning | Extra keys |
| --- | --- | --- |
| `newest` | One provider printed strictly later; its values were used | `newest_print` |
| `tie` | Several printed at the same newest instant | `newest_print`, `tied` |
| `no_timestamp` | No provider exposed a parseable print time | - |

Only providers that share the newest instant are tie-break candidates, so a stale provider can never
win a tie against fresher ones. Ties are broken by the documented order (`FINVIZ`, `YAHOO`, `SA`,
`INVESTING`, `BLOOMBERG`); with no usable timestamp at all, the value comes from the first provider
in that order that answered. The order is fixed and stated in `reason`, never implicit.

### `resolutions`
How each provider's ticker was derived for this call:

```jsonc
{
  "FINVIZ":      { "symbol": "AAPL", "method": "normalise", ... },
  "YAHOO":       { "symbol": "AAPL", "method": "alias", ... },
  "SA":          { "symbol": "aapl", "method": "mechanical", ... },
  "INVESTING":   { "symbol": "6408", "method": "search", ... },
  "BLOOMBERG":   { "symbol": "AAPL:US", "method": "mechanical", ... }
}
```

`method` is one of `explicit` (the caller gave `EXCHANGE:SYMBOL`), `alias` (the instrument registry:
indices and commodities carry one row per instrument with one column per provider), `search` (the
provider's own symbol search, verified against its quote endpoint), `normalise`/`mechanical` (a
documented spelling rule, used by providers with no search endpoint), or `none` (not carried). A
`none` resolution carries a `note` explaining why, and becomes `NOT_ATTEMPTED` rather than an error.

This is the field to read when a symbol behaved unexpectedly. `XAUUSD` shows `XAUUSD:CUR` for
Bloomberg from the registry row, no Yahoo ticker (Yahoo has no spot-gold pair), and notes from
Finviz and StockAnalysis saying they carry US equities and ETFs only. `CL1!` addresses the
front-month future as `CL=F` for Yahoo and `CL1:COM` for Bloomberg. `NDX` and `^NDX` both resolve
through the registry row as `^NDX` and `NDX:IND`, with Finviz and StockAnalysis reported as not
carried. Legacy resolver calls for the retired provider return `method: none` with a disabled note,
make no lookup, and supply no live quote resolution.

### `cross_checked` / `reconciliation_leg`
Present on the `bloomberg_*` tools, both `false`: that call asked a single provider, so its payload
was not reconciled. `investing_quote` also returns `cross_checked: false` but does not include
`reconciliation_leg`. These markers describe the call, not the provider: the same provider is a
full leg inside `stock_quote` / `stock_prices`. They are absent from every reconciled response,
because there the answer is implied by `data_provider` and `comparisons`.

### `sources`
Where each provider's data actually came from: upstream URL or dataset name.

```jsonc
{ "FINVIZ": "https://finviz.com/stock?t=AAPL",
  "YAHOO": "query1.finance.yahoo.com chart API",
  "SA": "https://stockanalysis.com/api/quotes/s/aapl",
  "INVESTING": "https://www.investing.com/equities/apple-computer-inc",
  "BLOOMBERG": "https://www.bloomberg.com/quote/AAPL:US" }
```

This is the honesty field. Each label names the upstream that was actually called, no leg proxies
another.

### `errors`
Real failures only:

```jsonc
{ "provider": "FINVIZ", "code": "UPSTREAM_TIMEOUT", "message": "..." }
```

`NOT_ATTEMPTED` is **excluded**. It means "this provider has no such capability", such as Finviz not
carrying a spot gold quote, which is a structural fact, not an error. Once `stock_quote` has resolved
an active provider's symbol, an empty answer is `NO_DATA`, not `NOT_ATTEMPTED`. When no supported
resolver can identify the requested symbol, `stock_quote` fails early with `INVALID_TICKER` and does
not manufacture a Bloomberg URL for it. Its `provider_calls` retains any attempted Yahoo or Investing
search failures instead of hiding them behind that early return. An explicit class-suffixed Bloomberg
id is admitted directly. Bare normalized Finviz and StockAnalysis addresses do not open a guessed
Bloomberg US id by themselves; `stock_prices` uses this same admission rule.

### Disabled compatibility is auditable, not an error

The nine disabled legacy TV-only compatibility handlers and an unsupported `stock_screener.country`
return a local, network-free disabled result. The envelope always has `data_provider: NONE`,
`verification: UNAVAILABLE`, `providers_answered: []`, `data: null`, `errors: []`, and
`availability: DISABLED`. Its ordinary warning carries the retirement reason without asserting a
network failure. The exact local capability status and technical call audit are:

```jsonc
"tradingview": {
  "status": "DISABLED",
  "provider": "TRADINGVIEW",
  "attempted": false,
  "code": "NOT_ATTEMPTED",
  "reason": "..."
},
"provider_calls": {
  "asked": [],
  "answered": [],
  "did_not_answer": [],
  "not_attempted": ["TRADINGVIEW"],
  "coverage": "NONE"
}
```

Read `tradingview.reason` for why the feature is disabled. `TRADINGVIEW` is a compatibility label,
not an attempted or failed provider. `TRADINGVIEW` never appears in these envelopes as
`data_provider`, `verification` or `providers_answered`. The disabled leg contributes no requested scope, ordinary error
accounting, `PARTIAL` coverage, source, comparison, health warning or degraded state. These semantics
also apply to the retired status inside independently supplied Finviz/Yahoo `technical_analysis`:
its absence does not add a provider error or downgrade the independent observations.

`stock_prices` repeats attempted failures in each affected row's `errors` and explains them in its
`misses` map. Every error carries both `provider` and `symbol`; provider exception codes are retained.
The envelope aggregates those symbol-tagged row failures without also repeating each provider-wide
summary. An attempted provider that returns no rows is `NO_DATA`, including when the entire batch is
empty. A returned payload without a usable price is likewise `NO_DATA`, not an answered reading.
Coverage applies to each provider-symbol request: a complete `ALL` row does not mask another
symbol's attempted miss, which makes a multi-provider batch envelope `PARTIAL`.

`stock_extended_hours` also reports its secondary overnight failures in `data.overnight_errors` and
appends those same records to the envelope's `errors`. The records carry
`detail.capability: "overnight"`; they neither replace primary quote-fetch errors nor change the
primary legs' `ALL`/`PARTIAL` coverage classification. `overnight`, `overnight_source`,
`overnight_readings`, `overnight_comparison` and `overnight_errors` stay together so a null selected
print cannot silently conceal an attempted endpoint's failure.

Common codes: `TIMEOUT`, `UPSTREAM_TIMEOUT`, `UPSTREAM_RATE_LIMIT`, `UPSTREAM_BLOCKED`,
`UPSTREAM_ERROR`, `NO_DATA`, `PARSE_ERROR`, `INVALID_ARGUMENT`, `INVALID_TICKER`, `NOT_CONFIGURED`,
`SCHEMA_DRIFT`, `PROVIDER_ERROR`.

Two codes are deliberately distinct rather than merged:

- `TIMEOUT` is **this server's own deadline** expiring on a paced leg (Bloomberg's page path is paced
  at 10 s per request), so the request may well have succeeded a moment later. Retrying is sensible.
- `UPSTREAM_TIMEOUT` is the **upstream connection wait** being refused.
- `UPSTREAM_RATE_LIMIT` reports a paced leg that is cooling down rather than a server `TIMEOUT`.

Collapsing the first two would tell a caller to retry a leg that is not slow. A real provider
failure remains in `errors`; it does not become a synthetic health-monitor issue. `SCHEMA_DRIFT` is this server
reporting that a provider's payload no longer parses, as distinct from a reconciliation disagreement,
which is not an error at all and lives in `comparisons`.

### `warnings`
Human-readable cautions. A disagreement adds `"Providers disagree on: price"`. A field that could not
be compared adds `"Not cross-checked (no shared basis for comparison): change_percent, volume"`. Health drift adds a warning naming the affected upstream.

### Missing, zero and non-finite values

A provider's reported `0` remains zero, including option volume, open interest, IV, last, bid and ask.
An absent or null value stays `null`; neither case falls through to an alias that can substitute an
unrelated reading. A zero open-interest pair has the provider-specific treatment described under
`stock_options_chain`, not a blanket conversion of zeroes to missing data.

Session prices must be finite numbers. `NaN`, positive infinity and negative infinity are unavailable
readings, not usable prices or baselines. Booleans and numeric strings are not accepted as prices either.

`stock_options_chain` uses a contract's side, expiry and strike for comparison. If chains with no
explicit shared expiry return different evidenced dates, `data.expiry` is `null` and
`data.overlap.not_comparable` is true, with the reason and each provider's selected date. An explicit
shared expiry retains normal volume and open-interest comparisons. Backtest results add
`execution_model`; it declares next-open versus Donchian same-close execution, final-bar entry
suppression and forced exit at the final close.

### `degraded`
`true` when the health monitor reports drift or an outage **for a provider this call attempted**.
A response that attempted Bloomberg is also degraded while that provider's circuit is open. Direct
Bloomberg envelopes expose the circuit context as well. Problems on an unattempted provider do not
mark the response degraded, and an empty internal scope never expands to the global `ALL` health
state. The explicit `tapebasis_health` report is the global health view and includes
`bloomberg_circuit`; ordinary response health is not a substitute for it.

### `generated_at`
UTC ISO-8601 timestamp of response construction.

## Tolerance

Comparisons are relative (`diff_pct <= tolerance_pct`), with an optional absolute floor so tiny
readings are not flagged over rounding noise.

| Field | Tolerance | Why |
| --- | --- | --- |
| price | 0.5 % | Same instrument, different print times |
| change % | 2 % (floor 0.05) | Derived from different reference closes; not judged at all on FX |
| previous close | 0.5 % | Should be identical; a gap is meaningful |
| session open/high/low | 0.5 % | Same session, different print moments; open is compared only where both sides publish it |
| P/E | 2 % | Rounding in the Finviz snapshot |
| RSI(14) | 5 % (floor 0.5) | Different lookback windows |
| analyst targets and counts | no cross-provider comparison | Finviz and Investing retain separately labelled observations and populations |
| market cap | 2 % field tolerance, structurally `not_comparable` | Providers can use different share-count bases and as-of dates; Investing readings stay provider-labelled |
| volume | 1 % | Intraday accumulation timing |
| index level | 0.5 % | Same index, different print times |
| VIX level | 3 % | A volatility gauge that moves percent-level within a minute |
| options volume | 5 % ; open interest 1 % | Different snapshot moments |
| backtest metric | no cross-provider comparison | Yahoo OHLCV and local strategy calculations are explicitly single-source |

Tolerances are per-field in `tools_market._quote_specs()` and at the comparison sites, and are echoed
back in each `comparisons` row.

Fields marked session-relative (`change_percent`, `previous_close`, `volume`, `day_high`, `day_low`,
`day_open`) are governed by three
guards, applied per field, because a day change is measured against the previous close *of the
session the print belongs to*:

| Guard | Value | What it catches | What it cannot see |
| --- | --- | --- | --- |
| `max_skew_seconds` | 900 s | two prints far enough apart to be different observations | a session roll between two nearby prints; every provider frozen together |
| `KNOWN_REPORTING_LAG` | the delay the feed declares (Bloomberg: 900 s on equities and indices) | a pair that is far apart *by design*, so the delay is named rather than called a conflict | nothing about other providers, which declare no lag |
| `session_boundary` | US/Eastern date | prints on either side of a session roll, even 30 s apart | a feed that stopped updating inside one session |
| `max_age_seconds` | 8 h, within one session date | a print that stopped advancing while the clock kept moving | anything across a session boundary, where a quote legitimately ages overnight |

The age ceiling is set on `change_percent`, `volume` and the session range, the fields re-derived from
the print. `previous_close` does not get it: an old quote does not falsify a previous close, so only
the skew and session-date guards apply there.

Readings that fail a guard are reported as *not comparable* rather than as a disagreement: both
readings stay in `comparisons`, the field is named in `warnings`, and it is never counted as a
conflict. The guards are one-way by design, they can lose a comparison but never invent one.

One field has no shared definition at all, so no timestamp check can rescue it. **Spot FX has no
single official previous close**: each provider derives its own daily roll, so a day change of 0.09 %
and one of 0.31 % are answers to different questions, one second apart. On an FX resolution the
`change_percent` field is therefore always `not_comparable`, with that reason in the pair, while the
readings stay visible. This is instrument-level, not provider-level: it applies whenever any provider
resolved the symbol to `forex` or `currency`.

The 900 s ceiling is measured, not arbitrary. It accommodates nearby prints on thin contracts
without discarding valid comparisons merely to look strict. `price` gets the same timestamp guards: a
price points at an instant, so two prints 20 minutes apart are two observations and their difference
is the market moving, not a provider conflict.

## A worked multi-provider response

```jsonc
{
  "data_provider": "ALL",
  "verification": "MULTI_SOURCE",
  "providers_answered": ["FINVIZ", "YAHOO", "SA", "INVESTING", "BLOOMBERG"],
  "notice": "Every provider asked answered (Finviz, Yahoo Finance, StockAnalysis, Investing.com and Bloomberg). Coverage is ALL; agreement is a separate axis. Compared fields agree within tolerance. The value shown is FINVIZ's because it printed more recently than the other providers'.",
  "data": { "price": 332.33, "previous_close": 331.9, ... },   // one value per field
  "fields": { "price": { "source": "FINVIZ",
                          "supplied": ["FINVIZ", "YAHOO", "SA", "INVESTING", "BLOOMBERG"],
                          "compared": ["FINVIZ", "YAHOO", "SA", "INVESTING", "BLOOMBERG"],
                          "agreement": true },
              "peers": { "source": "FINVIZ", "supplied": ["FINVIZ"], "compared": [], "agreement": null } },
  "freshness": {
    "finviz": "2026-11-04T15:42:00+00:00",
    "yahoo": "2026-11-04T15:39:00+00:00",
    "sa": "2026-11-04T15:39:00+00:00",
    "investing": "2026-11-04T15:40:00+00:00",
    "bloomberg": "2026-11-04T15:30:00+00:00",
    "chosen": "FINVIZ", "decision": "newest",
    "newest_print": "2026-11-04T15:42:00+00:00",
    "reason": "FINVIZ printed most recently (2026-11-04T15:42:00+00:00)"
  },
  "comparisons": [
    { "field": "price", "match": true,
      "values": { "FINVIZ": 332.33, "YAHOO": 331.9, "SA": 331.9, "INVESTING": 332.32, "BLOOMBERG": 332.1 },
      "diff": 0.43, "diff_pct": 0.1294, "tolerance_pct": 0.5, "chosen": "FINVIZ" }
  ],
  "warnings": [],
  "degraded": false
}
```

Read it as: *every provider asked answered. All displayed prints are in the same session and at
most 12 minutes apart, so every pair is comparable and agrees within 0.13 %. The FINVIZ reading is
newest among these compared prints, so its 332.33 price is shown. The largest gap is 0.43 divided
by the larger of 332.33 and 331.9, or 0.1294 %. Day-change readings from different sessions would
instead retain their values with explicit `not_comparable` reasons, as illustrated earlier.*

## A worked disagreement

```jsonc
{
  "data_provider": "ALL",
  "verification": "MULTI_SOURCE",
  "notice": "Every provider asked answered ... NOTE: the providers disagree on price; every reading appears in `comparisons` and the response holds a single value. The value shown is YAHOO's because it printed more recently. The conflict is reported, not silently resolved.",
  "data": { "price": 331.9, ... },          // one value: the newest print
  "fields": { "price": { "source": "YAHOO",
                          "supplied": ["FINVIZ", "YAHOO"],
                          "compared": ["FINVIZ", "YAHOO"],
                          "agreement": false } },
  "freshness": {
    "finviz": "2026-11-03T20:58:00+00:00",
    "yahoo": "2026-11-03T21:00:01+00:00",
    "chosen": "YAHOO", "decision": "newest",
    "newest_print": "2026-11-03T21:00:01+00:00",
    "reason": "YAHOO printed most recently (2026-11-03T21:00:01+00:00)"
  },
  "comparisons": [
    { "field": "price",
      "values": { "YAHOO": 331.9, "FINVIZ": 300.0 },
      "match": false, "diff": 31.9, "diff_pct": 9.6113, "chosen": "YAHOO" }
  ],
  "warnings": ["Providers disagree on: price"],
  "degraded": false
}
```

Read it as: *every provider asked answered, the two readings differ by 9.6113 %, and nothing was
hidden.*
`data.price` holds **one** value, the newest print. The losing value is one field away in
`comparisons`, and the notice says exactly that.

## Why not just return one number?

It does return one number, but the envelope keeps the other readings visible next to it. Silently
discarding a contradicting reading is how a wrong number becomes authoritative: if an agent cannot
see that another independent source disagreed, it cannot warn its user. One value in `data`, all
values in `comparisons`, and the reason for the choice in `freshness`.

## Related

- [Tools Reference](Tools-Reference): which fields each tool compares
- [Health Monitor](Health-Monitor): how `degraded` is decided
- [Design Decisions](Design-Decisions): why the contract looks like this
