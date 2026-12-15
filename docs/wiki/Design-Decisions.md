# Design Decisions

Non-obvious choices, and the reasoning that produced them. Each entry is a rule that is easy to
violate by accident.

---

## TradingView access removal and local compatibility

**Decision:** TradingView scanner, symbol-search, page, websocket and data-feed access is removed,
including its dependency, provider implementations, packaged symbol lists and health probes. No
replacement package, access route or lookalike provider supplies those retired capabilities.
Finviz, Yahoo, StockAnalysis, Investing and Bloomberg retain independent native behavior.
Direct Marketaux is labelled only `MARKETAUX`, direct CoinGecko only `COINGECKO`, and local
sentiment over Finviz headlines `FINVIZ`. Authenticated Equibles stays isolated with its existing
attribution, plan and freshness contract.

**Why:** access retirement is a capability boundary, not a test of whether an alternative client can
reach the same upstream. Substituting another implementation or assigning another provider's
observations to `TRADINGVIEW` would restore the access under a different name and fabricate
provenance. A removed provider cannot create a comparison, health verdict, rate-limit cooldown or
requested-scope failure. Test fixtures using retired column names, sockets or addresses document
only the old behavior and do not request upstream access.

**Current contract:** every legacy `TRADINGVIEW` capability returns locally with
`data_provider: NONE`, `verification: UNAVAILABLE`, `data: null`, `errors: []`,
`availability: DISABLED`, the legacy `arguments` and a `tradingview` block carrying
`status: DISABLED`, `provider: TRADINGVIEW`, `attempted: false`, `code: NOT_ATTEMPTED` and the
retirement reason. `provider_calls` has `asked: []`, `answered: []`, `did_not_answer: []` and
`not_attempted: ["TRADINGVIEW"]`. This is local diagnostics, not an upstream error, requested
provider scope or cause of `PARTIAL`. `TRADINGVIEW` must not appear in live `providers_answered`,
`comparisons`, `sources`, `freshness` or a served resolution. `resolve_tradingview` returns a local
`none` result; `tv_access` raises typed `NotApplicable` without performing I/O. Its pure limiter
state says `enabled: false` and creates no limiter.

This boundary does not disable surviving tools. `stock_screener` uses only Finviz's native US
filters, sorting and pagination. A later page is not requested after a terminal page, so no unused
coroutine or surplus upstream request remains. Artifact tests inspect built wheel and sdist members
and dependency metadata: retired transports and coinlists are absent, while independent services and
network-free compatibility guards remain packaged. Historical records and guard tests may mention the
retired provider in an sdist, so the path assertion applies to Python modules under the retired
provider tree. Active Finviz modules with similar basenames remain both packaged and asserted.
Runtime metadata drops the unused pandas, requests, feedparser and direct python-dateutil requirements.
The provider review found no imports of these packages in retained code; their incidental transitive
installation is not a direct dependency claim. Registry examples distinguish unavailable spot
quotes from active Yahoo `BZ=F` and Bloomberg `BZ1:COM` front-month Brent futures. Backtests and market
snapshots use only Yahoo. Extended pre/post
prices still come from Finviz, Yahoo and StockAnalysis, while Yahoo alone supplies the overnight
header. `technical_analysis` serves independent Finviz/Yahoo observations with null retired
analysis. `combined_analysis` retains independent Finviz/Yahoo prices, merged news and sentiment,
while retired technical and analyst features remain explicitly empty with reasons and add no
failure or scope.

**Retired historical record:** entries below that describe TradingView requests, symbols, timestamps,
rankings, analyst populations, websockets or health states are retired implementation history, not
current behavior or permission. Retained measurements explain the surviving session and comparability
rules, not a reason to restore access. Their old operational paragraphs are explicitly superseded by
this decision, without deleting the history of earlier repairs. Current-rule paragraphs state the
active providers and are not historical instructions.

---

## 1. Provider states, not a boolean

**Decision:** explicit coverage labels include `ALL`, `PARTIAL`, the active provider identities
and `NONE`, never a boolean like `verified: true`. Direct `MARKETAUX` and `COINGECKO` observations
retain their exact origin labels. The enum may retain `TRADINGVIEW` for compatibility, but it is
not served coverage: a legacy disabled handler is always `NONE` with `errors: []` and its separate
`TRADINGVIEW` / `NOT_ATTEMPTED` diagnostic. It never creates requested scope or `PARTIAL`.

**Why:** "verified" collapses two different facts: *how many providers answered* and *whether they
agreed*. A boolean loses the case that matters most: multiple providers answered and disagreed.
With an explicit state per provider plus `comparisons`, that case is visible instead of hidden.
Bloomberg, StockAnalysis and Investing.com were added later as further active legs with their own
properties, see decisions 30 and 35 and the Investing decision below. The retired label remains
only in its local status and `provider_calls.not_attempted`, not in answering or independent sets.

**Consequence:** `ALL` means "every provider that was asked answered", not "they agree". Agreement
lives in `comparisons[].match`. This is documented in several places because it is the single easiest
thing to misread.

---

## 2. `ALL` is coverage, not agreement

**Decision:** `ALL` is set when every provider that was asked produced data. When an attempted leg
produces nothing but other sources answer, the state is `PARTIAL`; `providers_answered` always names
exactly which providers contributed.

**Why:** the alternative is either a lie or a combinatoric explosion of labels. If `ALL` required
every provider in the catalogue to answer, a tool that legitimately asks only some of them (options
chains: Finviz + Yahoo) could never report complete coverage, and an instrument only some providers
carry would look degraded on every call. Naming the answering set separately keeps both facts exact:
`data_provider` says "you got everything asked for", `providers_answered` says what that was.

**Consequence:** an agent that wants to say "several sources agreed" must read `providers_answered`,
not infer it from `ALL`.

---

## 3. Disagreement is never resolved by fiat

**Decision:** when providers disagree, keep every value in `comparisons`, name the field in `notice`
and `warnings`, and leave `data_provider` as `ALL`.

**Why:** silently picking one turns an arbitrary choice into an authoritative-looking number. An
agent that cannot see the conflict cannot warn its user. The cost is a slightly noisier response; the
benefit is that a wrong number never becomes invisible.

---

## 4. A single value per field, chosen by print time

**Decision:** resolve each compared field to a single value in `data`, the reading whose market
print is **newest**, while `comparisons` keeps every raw reading verbatim.

**Why:** an agent should not have to reconcile several numbers to answer "what is the price". But
it must be able to *audit* that choice, which requires the losers to remain one field away.

**Why freshness, not a fixed provider:** preferring one provider unconditionally is arbitrary. During
a session one provider is routinely a minute behind another (Yahoo stamps the close `21:00:01Z`
Finviz renders `3:59 PM ET` = `20:59Z`), so a fixed winner periodically serves the staler price. The
freshest print is the defensible choice, and `freshness.reason` plus the notice state it plainly.
`freshness.decision` makes the rule machine-readable (`newest`, `tie`, `no_timestamp`) so no caller has
to parse the sentence.

Ties, and cases where no provider reports a usable timestamp, fall back to a fixed documented order
(`FINVIZ`, `YAHOO`, `SA`, `INVESTING`, `BLOOMBERG`), not to whichever label happened to be first.
A retained retired entry in the internal display order is inert and never a tie-break candidate.
Only providers that share the newest instant are tie-break candidates, so a stale provider can never
win against fresher ones.

---

## 5. A session-relative field is not compared across observations

**Decision:** `change_percent`, `previous_close` and `volume` carry `max_skew_seconds = 900` and
`session_boundary = True`; the two re-derived fields (`change_percent`, `volume`) also carry
`max_age_seconds = 8h` when a reference clock is supplied. `previous_close` omits the age ceiling
because an old quote does not falsify a previous close.
A pair that fails any guard is reported as `not_comparable` with the reason, and the field is listed
in `warnings` as not cross-checked.

**Why:** those fields are measured against the previous close of the session the print belongs to.
A pre-market Finviz quote and a prior-close Yahoo quote legitimately disagree about the day change:
that is two different questions, not two answers to one. Reporting it as a provider conflict produces
a warning on nearly every call, which trains readers to ignore warnings; widening the tolerance would
report a false agreement. Neither is true, so the pair is excluded from the agreement decision and the
reason is stated. The three guards exist because each sees a hazard the others cannot; the reasoning
and the measured floor for the 900 s value are in decision 28.

**Consequence:** the price itself is still compared across minutes. A price stays comparable across
print times; a session baseline does not. `require_all_times=True` is the same principle for
providers that expose no observation time at all: agreement cannot be *proven*, so `match` stays
`null` rather than being asserted.

---

## 6. Single-source data is served, not withheld

**Decision:** if one provider answers, serve it, labelled and with an explicit "not corroborated"
notice. A valid Bloomberg identity is sufficient to request `stock_quote` when no other provider
resolves the instrument: `XAUUSD` stays spot gold and reaches only `XAUUSD:CUR`. Its resolved failure
must stay a Bloomberg error, never become `INVALID_TICKER`. An unresolved identity is `NOT_ATTEMPTED`
and does not count as an attempted empty quote. Finviz normalization and mechanical US ticker guesses
are fetch addresses, not identity proof. Native search or an explicit/registry identity admits them;
ordinary Bloomberg symbols need that corroboration from native Yahoo or Investing search, or an
existing resolved Finviz/StockAnalysis quote address. A normalization-only address on its own remains
insufficient, while an explicit class-suffixed Bloomberg id is directly admitted. Resolver errors preserve
their typed failure but are not affirmative identity proof. `stock_prices` uses the same admission
predicate as `stock_quote`, so a bare batch ticker cannot become an unverified Bloomberg US slug. A
known non-equity registry instrument such as spot gold keeps its own Bloomberg address.

**Why:** withholding one provider's valid data would be worse than serving it with a caveat. The
failure mode we care about is a *number presented as verified when it is not*, not the existence of
uncorroborated numbers. The label, not the omission, is the safeguard.

---

## 7. `NOT_ATTEMPTED` is not an error

**Decision:** a capability a provider simply does not have (Finviz has no futures feed, Finviz and
Yahoo carry no spot gold) produces `NOT_ATTEMPTED`, excluded from `errors`.

**Why:** conflating "this provider cannot answer" with "this provider failed" makes structural facts
look like outages. A reader would see errors on every crypto or metals call and learn to ignore
errors, destroying the signal for real failures.

---

## 8. Symbols are resolved per provider, and verified

**Decision:** resolve each query independently per provider, then verify a candidate ticker against
the provider's own quote endpoint before returning it.

**Why:** a hardcoded table cannot keep up and, worse, fails as a *wrong-but-plausible* ticker that
breaks later request layers. Active candidates are consequently checked against their provider's
own native identity and quote behavior. Retired symbol search is never consulted and supplies no
candidate verification.

The same rule explains what is *not* returned: Yahoo has no spot-gold pair (`XAUUSD=X` is HTTP 404)
and its nearest series is COMEX gold futures (`GC=F`), a different instrument at a different price.
Substituting it would be a fabricated quote, so the resolution is `none` with a note.

Results are cached per `(provider, query)` for an hour.

---

## 9. Every provider is rate-limited, and the cooldown is shared

**Decision:** every active request to every active provider passes a `ProviderLimiter` with a minimum interval, a
concurrency cap, a process-wide exponential cooldown after a `429`, and a short TTL cache.

**Why:** retrying harder is the wrong reaction to a rate limit; it deepens the block. Pacing and a
shared pause are what actually recover. A process-wide cooldown means one blocked request protects
every later caller instead of each discovering the block separately, and the TTL cache absorbs the
duplicate questions an agent naturally asks in one turn. Bloomberg is the bounded-latency exception:
its limiter rejects promptly with `UPSTREAM_RATE_LIMIT` during shared cooldown rather than holding
another caller until it expires. Its separate failure circuit adds the 60-second `open` interval.

**Consequence:** Yahoo is paced conservatively (one at a time, 1 s apart) because it starts answering
`429` after a short burst. Retired access has no active limiter, socket or error-classification
path. Its compatibility responses cannot be diagnosed as an upstream rate limit.

---

## 10. Multiple independent legs, no proxying

**Decision:** Finviz and Yahoo each hit genuinely different upstreams through their own access
modules. Bloomberg, StockAnalysis and Investing.com follow the same rule. Direct Marketaux and
CoinGecko calls keep their own identities, and a retired label never wraps another provider's data.

**Why:** cross-verification is only meaningful if the sources are independent. An earlier version of
this server derived a second labelled price from Yahoo's chart API: multiple legs, one upstream
wearing multiple labels, a comparison that could only ever agree. That is worse than no comparison,
because it looks like confirmation.

**Consequence:** `sources` names the upstream each leg actually called, so a reader can check the
independence claim rather than trust it.

---

## 11. Health probes bypass the provider code

**Decision:** `health.py` probes active upstreams directly, not through `fv_access`/`yh_access`.
There is no retired-provider probe; `tv_access` is a network-free compatibility guard. Investing is
 the explicit exception: plain `httpx` cannot establish its required TLS browser
fingerprint, so its local probe reuses only the TLS-aware search/page access while independently
verifying exact NVDA identity and quote timestamp behavior.

**Why:** a provider that catches its own exceptions looks healthy from outside. Probing through it
would inherit the same blindness. Independent probes can fail while every tool call succeeds, and
that divergence is the signal.

**Consequence:** a probe must exercise a ticker the provider actually serves. The Yahoo FX and crypto
probes exist because those resolution paths are separate assumptions; a probe using only `AAPL` would
stay green while `EURUSD=X` started 404-ing.

---

## 12. Fingerprints, not just status codes

**Decision:** store a SHA-256 fingerprint of the payload's key paths as a baseline; compare later.

**Why:** a drifted endpoint returns HTTP 200 with a renamed field. Status-only monitoring reports a
broken parser as healthy while it returns `None`. The baseline also prevents the first observation of
an already-drifted shape from being adopted as the new normal.

---

## 13. Health state is persisted to disk

**Decision:** baselines live in `~/.tapebasis/health_state.json`, volume-mounted in Docker.

**Why:** in-memory baselines reset on every restart, so a slow-moving schema change would be adopted
silently at each restart. Persistence is what makes drift detection cumulative.

---

## 14. The monitor starts lazily, not via lifespan

**Decision:** `MONITOR.ensure_started()` is called from tool entry points.

**Why:** FastMCP's streamable-HTTP app builds its own lifespan and ignores `lifespan=`. A
lifespan-only start would work over stdio and silently never run over HTTP: a bug that only appears
in the deployment most people use. Lazy start works on both transports.

---

## 15. Per-field provenance, not a blanket claim

**Decision:** `fields` maps each output field to its provider.

**Why:** most responses legitimately mix sources. `stock_quote` gets price from every provider that
quotes it but the fundamentals snapshot, profile and peers from Finviz alone. A response-level `ALL`
would overclaim for every Finviz-only field riding along.

---

## 16. Sentiment is labelled by data origin, not by code location

**Decision:** local sentiment over Finviz headlines returns `data_provider: FINVIZ`, even though the
tool lives in `tools_tradingview.py`.

**Why:** the numbers are Finviz's; only the scoring is ours. Labelling it `TRADINGVIEW` would assert
a provenance the data does not have: precisely the mislabelling this server exists to prevent. Code
location is an implementation detail; the label must describe the data.

---

## 17. `0.0` and `null` are not interchangeable

**Decision:** `sentiment_score: null` means "nothing could be scored"; `0.0` means "the tone is
balanced". The unavailable path never returns `0.0`.

**Why:** a failed fetch reported as `0.0`/`Neutral` reads as a finding, "the news is balanced",
when the truth is "we could not look". Silent fallbacks to a neutral-looking default are a classic
way for a data gap to become an asserted fact. The same reasoning rejected a fabricated sentiment
score when Marketaux returns an empty article list.

---

## 18. A rejected token falls back rather than failing

**Decision:** an invalid/expired token falls back to local scoring, recording the cause in
`licensed_path_unavailable`.

**Why:** the tool's job is to produce sentiment, not to enforce a billing relationship. A hard
failure would make an expired token look like a broken server. But the fallback must be visible: a
silent switch from licensed to locally-computed numbers would misrepresent the output's quality.

---

## 19. News sources were evaluated for independence, not just availability

**Decision:** merge valid stories directly from Finviz, Yahoo and the optional direct Marketaux
feed, with no primary feed hiding a newer story from another. Score the separate sentiment leg
locally when licensed entity sentiment is unavailable. The original source evaluation follows.

**Why:** candidate feeds were tested live and rejected on concrete grounds:

| Candidate | Rejected because |
| --- | --- |
| Nasdaq RSS (`rssoutbound?symbol=`) | Does not actually filter by symbol, `THYAO.IS` and `BTC-USD` returned identical items |
| Yahoo `/v1/finance/search` as a *primary* news spine | `Disallow: /` in robots.txt and a brittle feed; never a spine, but its valid headlines join the independently requested merged feed |
| Yahoo RSS feeds | User-Agent sensitive, browser UA got `429`, Windows UA got `200`; too brittle to depend on |
| Google News RSS | 100 items and genuinely independent, but article links are unresolvable Google redirects and `/rss/` is not in its robots allow-list |
| Reddit / StockTwits | Blocked (`403`) from this network |
| Finnhub / Polygon / Tiingo / AlphaVantage | All require a token, the opposite of the goal |

Yahoo's *chart* API is used for prices and its `/v1/finance/search` feed for headlines. Each active
price and news provider has its own upstream. The result: no general tool needs a key, and no third
party's terms are strained to achieve it.

---

## 20. Index and ETF are never aliased

**Decision:** `RUT` (Russell 2000 index) and `IWM` (its tracking ETF) are separate canonical
instruments.

**Why:** they are different instruments at different price levels. Aliasing them would produce a
comparison that always "disagrees" and a canonical key that silently mixes two things.

---

## 21. `finviz_earnings_date` and `next_earnings_date` are separate fields

**Decision:** never merge them into one `earnings_date`.

**Why:** Finviz's is the **last reported** quarter's timestamp, the anchor for its results tables.
Yahoo supplies the separate upcoming release when it has one. They answer different questions.
Merging them would produce a date that is right for neither; no retired forecast supplies the next
date or a fallback for Yahoo.

---

## 22. Options open interest: `0 vs N` is not a mismatch

**Decision:** count `0 vs N` under `open_interest_unavailable`, not as a conflict.

**Why:** Yahoo reports zero OI for contracts expiring the same day. Treating a provider convention as
a data conflict would generate false mismatches on exactly the contracts people look at most.

---

## 23. The screener uses Finviz's native universe

**Current decision:** `stock_screener` accepts only `america`, `us` or `usa`, and delegates filtering,
ordering and consecutive pagination to Finviz. It retains only the requested number of returned rows.
Unsupported country values get the local disabled contract documented above, with `errors: []` and no
requested retired-provider scope.

**Why:** comparing independently ranked top rows compares unrelated universes. One provider's native
ranked result is honestly `FINVIZ` single-source, with no simulated row agreement.

**Retired historical record:** the previous two-stage retired-provider ranking and precisely matching
second-provider ticker screen is superseded. It described an earlier implementation and must not be
read as current access.

---

## 24. Day-change % is reported from every provider but not compared (indices)

**Decision:** compare index levels tightly (0.5 %, VIX 3 %), but not day-change percentages.

**Why:** each provider derives the change from its own reference close. A small gap is a formula
difference, not a data conflict. Comparing it would warn on every response and train readers to
ignore warnings: the same failure mode as a too-loose tolerance, from the other direction.

---

## 25. No proxy support

**Decision:** there is no proxy layer; no proxy variables exist.

**Why:** an explicit requirement, and it simplifies the failure surface. Egress control belongs at
the network or container layer, where it can be applied consistently and audited.

---

## 26. Docker fixes CA trust before installing anything

**Decision:** both build stages upgrade `pip` and `certifi` as the first action.

**Why:** base images built before the eMudhra/emSign CA incident (Oct 2026) trust a compromised
chain. An install through that trust store either fails or, worse, succeeds against the wrong host.
Pinning the fix into the build makes the image reproducible regardless of when it is built.

---

## 27. Tolerances are per-field and documented

**Decision:** no global tolerance constant.

**Why:** fields differ in how a legitimate discrepancy arises. Price on a closed market should match
to the cent (0.5 %); RSI computed over different lookbacks can differ by percent (5 %); ATR across
providers can differ more (10 %); VIX moves percent-level within a minute (3 %). A single number
would be simultaneously too tight for one field and too loose for another.

---

## 28. Comparability takes more than one time threshold

**Decision:** a field is compared only when the guards that apply to it pass: a 900 s print-time
ceiling, equality of the US/Eastern session date, a declared feed delay as a boundary of its own
(Bloomberg states 15 minutes, see decision 30), and, for the fields re-derived from the print
(`change_percent`, `volume`, and the session high/low/open), an 8 h absolute age ceiling when a
reference clock is available.
`previous_close` takes the first three only, because an old quote does not falsify a previous close.
`price` takes the first three as well: two prices minutes apart are two observations, and calling
their difference a provider conflict blames the feed for the market moving.

**Why:** each guard sees something the others cannot.

- The seconds ceiling alone is blind to a session roll: two prints 30 s apart across midnight ET
  are a whole session apart in meaning and pass any threshold. Comparing them reports a false
  conflict, which is the one outcome a verification tool cannot afford.
- **Retired historical record:** the original ceiling was calibrated with a former retired-provider
  observation on a thin contract. Those observations are not current quotes or permission to contact
  the retired provider again. The surviving guard still uses the evidenced skew, session and age
  boundaries with active providers.
- Skew compares providers to *each other*, so a feed that froze together with its peers has zero
  skew and passes. Only a comparison against the clock sees that. The ceiling is therefore absolute,
  but applied only within one session date: a quote legitimately ages overnight and across a long
  weekend, so a plain wall-clock test would fire on correct data.
- Every guard is one-way. Failing one produces `not comparable`, never a disagreement, so the guards
  can lose a comparison but can never invent a conflict.

**Consequence:** tests and replays stay deterministic, because the age ceiling is inert unless the
caller passes `now`. Fixtures dated in the past are therefore not silently aged out.

---

## 29. An FX day change is never called a conflict

**Decision:** when an active provider resolves the instrument to FX (Yahoo's `currency` class, for
example), `change_percent` is reported from every provider but marked `not_comparable` with an
explicit reason. `stock_quote` and `stock_prices` both apply the rule.

**Why:** the guards in decision 28 all assume the field has one definition and the providers merely
observe it at different moments. FX breaks that assumption. Spot FX has no single official previous
close, so each provider picks its own daily roll. **Retired historical record:** an earlier EURUSD
measurement found different retired-provider and Yahoo baselines. That retired reading is not
currently requested or served. The surviving rule does not need it: an independently defined
baseline cannot be repaired by widening the tolerance, which would also hide genuine conflicts in
the same field for every other instrument.

**Consequence:** every FX `stock_quote` call would otherwise carry `Providers disagree on:
change_percent` and name the field in `warnings`, which is exactly the alarm fatigue the whole
comparison design exists to avoid. Reporting it as not comparable keeps the readings visible and the
warning meaningful.

---

## 30. Bloomberg is a reconciliation leg, with its delay as a comparability boundary

**Decision:** Bloomberg is a full provider: it is in `PROVIDER_ORDER`, `stock_quote` and
`stock_prices` pass it to `reconcile.ask` in parallel with the others, its readings appear in
`comparisons[].values`, and it contributes to `ALL` / `providers_answered`. Its declared feed delay
is modelled as a boundary of its own rather than as a tolerance, and it sits last in the documented
tie-break order.

**Why it is a leg.** Redundancy is the product. An overlapping figure asked of another provider is
one more chance to catch a broken feed, and refusing to ask a provider because its numbers often
match is a decision made from memory of one afternoon's measurements, not from the data flow. The
"it is delayed" objection turned out to be solvable: the page's real print time is derivable
(`priceMovements1Day[-1].dateTime`, verified against the quoted price), so the leg can be ordered
against the others instead of being excluded.

**Why the delay is a boundary, not a tolerance.** Equity and index pages report
`exchangeDelay: "15 Minutes"` and `isExchangeDelayed: true`. A 15-minute-old print does not describe
the same observation as a live one, and the difference measured between them is the market moving,
not the providers disagreeing. Widening the tolerance to absorb it would either hide real conflicts
or report a false one on every live quote. So a pair that includes Bloomberg stops being comparable
at one declared delay length, and the reason string names the delay. Below that boundary (a closed
market, where every feed shows the same closing print) the pair is compared normally and the
cross-check is genuine.

**What is still weak, and said out loud.** Closing statics come back penny-identical to Yahoo's (same
previous close, same 52-week range), so those two agreeing is one consolidated close read twice.
`pe_ratio` and `eps` are computed independently and do carry a small cross-check value. The docs say
this rather than letting the `ALL` label imply more than it can.

**The sentinel stays guarded.** Equity pages carry `lastUpdate: 2026-11-05T01:00:00.000Z` while the
real print was `2026-11-04T20:58:00Z`. `bb_access` therefore derives `print_time` from the last
intraday point and refuses it when that point's value does not match the quoted price, and the leg is
last in `DEFAULT_ORDER` so a delayed page can never win a tie against a live print.

**Cost control.** Its page path is paced at 10 s per request, so `stock_quote` bounds the leg with
`TAPEBASIS_BLOOMBERG_QUOTE_DEADLINE` (a stated `TIMEOUT` instead of a held response, with the other
readings still going out), direct tools have `TAPEBASIS_BLOOMBERG_DEADLINE_SECONDS`, and
`stock_prices` asks it about at most `TAPEBASIS_BLOOMBERG_BATCH_MAX` tickers per call, naming the rest
in `warnings`.

**Bounded failure circuit, not permanent disablement.** Two consecutive real upstream failures open a
60-second process-local circuit. Existing cached quotes remain usable, but new transport waits do not
pile up behind a known failure. After expiry, `half_open` describes one controlled recovery probe;
only a validated payload counts as success and closes it. Malformed HTTP 200, HTTP 403/429/5xx and
rate-limit exhaustion are real failures. A caller cancelling its own wait is not a second provider
failure. The limiter checks the gate again after queuing, so a circuit opened by another request cannot
be bypassed by already-waiting callers. `TIMEOUT` remains the server's overall deadline,
`UPSTREAM_TIMEOUT` the connection-wait refusal and `UPSTREAM_RATE_LIMIT` a cooling-down limiter.

**Access constraint:** bloomberg.com gates plain HTTP clients on the TLS fingerprint. `httpx` gets a
403 robot page with any headers; `curl_cffi` with a specific impersonation version gets 200. Only the
HTML path is used: the `/bazaar/api/` path burned after about ten rapid requests and stayed 403 for
minutes while the HTML page kept answering from the same session. This is also why the health monitor
has no Bloomberg probe: an `httpx` probe would report a false outage, so the tool response itself is
the availability signal.

**Consequence:** `ALL` can now include Bloomberg, and `comparisons` can carry it, with the delay
visible in `exchange_delay`, `print_time` and any `not_comparable` reason. The `bloomberg_*` tools
remain single-source calls (`cross_checked: false`, `reconciliation_leg: false`), and the board still
reports `print_time: null` because it has none.

---

## 31. Data that arrives with the response is shaped, never dropped

**Decision:** if a provider returns a field on a request the server already makes, that field is
mapped and served, and if it describes the same measurement as another provider's field it joins the
comparison. A field is only absent because the provider does not publish it, never because nobody
wrote the mapping.

**Why:** the cheapest data in the system is the data already in the payload. The audit that produced
this rule found the same failure everywhere: the request was made, the value arrived, the mapping
stopped short.

| Where | What arrived and was dropped in the historical audit |
| --- | --- |
| Retired scanner, historical evidence only | `open`, `high`, `low`, extended-session volumes, update mode and subtype; none is currently requested or served |
| Yahoo chart `meta` | `regularMarketDayHigh`, `regularMarketDayLow`, `regularMarketOpen`, `regularMarketVolume`, `shortName` |
| Finviz quote page | the whole `income-breakdown` JSON island, plus `website`, `logo_url`, `market_cap_class` |
| Bloomberg quote page | `dayRange` (as a pair, never split into high/low), `earningsPerShare` |

The volume case is the one that shows why this matters beyond tidiness: `volume` was being compared
across some providers while another had been asked and had answered. A comparison that leaves out an
answering provider claims more precision than it has. The same applies to the day range, which two
providers published and no tool exposed.

**Consequence:** `stock_quote` compares `day_open` / `day_high` / `day_low`, and Yahoo's volume joins
the cross-check with other active suppliers. Bloomberg's `exchange_delay` preserves a comparable
feed-timing constraint. No retired feed mode, identity field or other dropped scanner value is
reconstructed or added to current envelopes.

**The corollary:** a provider field that is *not* comparable is still served. `beta`, `eps_ttm` and
`dividend_yield` stay out of `comparisons` on purpose: measured live they diverge by construction
(beta 0.67 vs 1.08, dividend yield 0.30% vs 1.06% for the same ticker), so comparing them would
report a conflict where the providers simply define the metric differently. They are served,
labelled per provider, and not counted as a cross-check.

---

## 32. The Finviz breakdown island is served at one scale

**Decision:** the `income-breakdown-init-data-0` island is parsed into `income_breakdown` on
`stock_quote` and on the Finviz snapshot payload every composite tool already fetches, its statement
amounts are multiplied to absolute currency units, and `statement.scale_applied` states the factor.

**Why:** the island holds two blocks that do not share a unit. `statement` publishes millions
(`"478,834.00"` for Apple's $478.834bn); `revenue` publishes absolute units (`198083000000` for the
Americas segment). Serving the strings verbatim would hand an agent two figures for the same company
six orders of magnitude apart with nothing to say which is which. Verified against the page's own
`Sales` field across large caps, banks, foreign filers and sub-million-revenue companies: statement x
1e6 matches every time, and the axis totals match the statement.

Two shapes are preserved rather than normalised into one:

- **Bank filers** swap the row set (interest income, loan loss provision, non-interest expense) and
  have no `Total Revenue` row. The rows are served as they arrive.
- **Axes vary by company** (three for Apple, two for ASML and JPM, none for TD), and their meaning is
  company-specific: Apple's `segment` is geographic, NVIDIA's is operating segments. The keys stay as
  Finviz sends them instead of being relabelled into something wrong for half the market.

`converted: true` means Finviz FX-converted the axis amounts into the filing currency; `unit`,
`currency` and `converted` are reported next to the numbers so nothing has to be assumed.

**Consequence:** `income_breakdown` costs no extra request, since the island is in the HTML the quote
already fetched. An ETF has no island, so the field is `null` and the quote is unaffected.

**Consequence for `stock_dilution`:** that tool used to return this breakdown as a fallback, which
meant a tool named for dilution answered with revenue data for 29 of 30 large caps. It now returns
`NONE` with the reason ("Finviz only builds this model for dilution-prone companies") and the
breakdown is served where it belongs.

---

## 33. A page-markup move is a data outage, not a cosmetic change

**Decision:** parsers accept the markup shapes that mean the same thing, and the health probe pins the
marker the parser needs.

**Why:** Finviz moved its classification chips from `screener?v=111&f=sec_technology` to
`/screener/stocks?v=111&f=sec_technology`. The old regex still matched nothing without erroring, so
`sector`, `industry`, `country`, `market_cap_class` and `exchange` became `null` on every quote and the
`fields` map simply labelled them as absent. Nothing failed; the data just quietly stopped existing.

**Consequence:** the chip parser accepts both spellings and matches the filter key rather than the
path. ETFs are recognised as their own classification (`etf_sectype_*` maps to `etf_type`, not to
`sector`), because calling an ETF's fund type a sector is a wrong answer rather than a missing one.

---

## 34. Uncontested fields are filled freshest-first, same as compared ones

**Decision:** after the compared fields are resolved, any field a provider shaped but the spec list did
not cover is taken from the provider order that starts with the freshest print.

**Why:** `setdefault` means the first writer wins, and the loop iterated the *reverse* of the
freshness order while a comment claimed the opposite. Every uncontested field therefore came from the
stalest provider. A historical live quote served a four-day-old retired-provider sector over a fresh
Finviz one, and it would have quietly overridden Finviz's EPS with Bloomberg's delayed page once Bloomberg's
`eps` joined the shaped payload.

The compared fields were never affected: they have their own selection. This only decides the fields
where there is nothing to compare, which is exactly where nobody looks.

**Consequence:** a field only one provider shapes (a company website, an AI summary) is still labelled
with that provider, and a field several shape but none compare is labelled with the freshest one. Both
behaviours are pinned by tests.

---

## 35. StockAnalysis keeps its narrow coverage boundary

**Decision:** stockanalysis.com is asked in parallel with the other providers on `stock_quote`,
`stock_prices` and `stock_extended_hours`. Its readings enter `comparisons[].values` and it counts
toward `ALL` / `providers_answered`. Investing now gives native verified equity and ETF pages their
own leg on the quote tools: it sits after StockAnalysis and before Bloomberg in both `PROVIDER_ORDER`
and `DEFAULT_ORDER`, which remains Bloomberg last. Investing does not join `stock_extended_hours`.

**Why it is a leg.** The rule this server applies is that every provider which can answer a field is
asked, in parallel. StockAnalysis can answer price, change, previous close, the session open/high/low,
the 52-week range and volume for any US equity or ETF, so treating it as a side channel would have
been the exact asymmetry the rule forbids: a provider with the same data point, fetched anyway,
left out of the comparison for no reason but that it was added later.

**Why the order remains explicit.** Both orders matter only for display and for the documented
tie-break. StockAnalysis is a live feed, so it should outrank a leg whose prints can be structurally
15 minutes old. But its coverage is narrow (US equities and ETFs, no indices, FX, crypto or foreign
listings), so on an exact print-time tie it should not take precedence over a provider that carries
the same instrument more broadly. Investing follows it and still precedes Bloomberg, which remains
last for the reason decision 30 gives.

**Why a not-carried instrument is not an error.** The quote API has no search endpoint and answers
`404` for
every instrument class it does not serve. Sending a guess and treating the `404` as a provider failure
would blame the leg for a boundary it declares, so `symbols.resolve_sa` reports it up front and the
attempt is recorded as `NOT_ATTEMPTED`. A `400`/`404` is `NoDataError`; only `401`/`403` or a `5xx`
is a provider error.

**What is weak, and said out loud.** Its quote surface is the same consolidated tape Yahoo serves:
measured penny-identical on price, previous close, day range, volume and the 52-week range across
8 of 8 instruments. Agreement between those two is one tape read twice, not two independent
witnesses. This follows the Bloomberg precedent and is stated in `providers_state.py`, the server
instructions, the catalogue and these docs rather than being presented as extra corroboration.

**Deliberate getter gap.** `pe_ratio` has no `sa_get` in `_quote_specs`. The quote API carries no
fundamentals; P/E lives on the stock page, a second endpoint this tool does not fetch. A getter that
reads a field nobody asked for would make the comparison look broader than it is, which is worse than
the gap. `day_open` is the other deliberate gap, for Finviz and Bloomberg.

**Two mechanical facts that would otherwise corrupt a comparison.** `ts` and `ets` are epoch
**milliseconds**; they are converted in `sa_access`, because passing one through would date a print to
the year 56828 and let it win every freshness arbitration. And `cl` is the previous close while `pd`
merely repeats the current price, so reading `pd` as the previous close would make every change
percentage wrong by the day's move. This is the same shape of bug as Bloomberg's `lastUpdate`
sentinel in decision 30.

**Consequence:** `stock_quote` can now return every provider label in `providers_answered`, and
`comparisons[].values` every reading. A symbol StockAnalysis does not carry is `NOT_ATTEMPTED` for
that leg, never an error and never a silent absence.

---

## 36. A field is sourced from one provider, never from all of them

**Decision.** `fields` carries one descriptor per key in `data`: `source` (the provider whose
reading was placed in `data`), `supplied` (every provider that returned a reading for the field),
`compared` (every provider whose reading was actually judged against another one) and `agreement`
(the cross-check result). A field is never labelled `ALL`.

**Why.** `data` holds exactly one value per field, chosen as the freshest print. The old
`{"price": "ALL"}` spelling described *coverage* in the slot that names *origin*, so a reader saw
several providers and one number and concluded the number was their joint product. It is one
provider's print, cross-checked against the others; that is a different fact, and the contract now
says both instead of fusing them.

The fused label also lost single-source-ness silently: `agreement` is `null` only when a field was
never judged, so a cross-checked field that failed comparison (`false`) can no longer be mistaken
for one nobody compared (`null`).

**Why `supplied` and `compared` are separate, later.** Filling `compared` from the supplied set was
the same collapse one level down: multiple providers can have a price while only some pairs are
comparable, and then `agreement: true` reads as universal agreement when some providers were never
judged. See [#44](#44-coverage-is-partial-when-a-leg-was-asked-and-produced-nothing).

**What did not change.** `data_provider` and `verification` still describe the call: `ALL` means
every provider asked answered, full stop. `comparisons[].values` still holds every provider's raw
reading. The chosen reading is still the freshest print, and `freshness.chosen` still explains why.
`tapebasis_tool_map` had been overloading `fields` to mean tool-to-provider, a different relation in
the same slot; its descriptors now name the catalogue's declared set through the same
`source`/`supplied`/`compared` shape, so one schema describes both.

**Consequence:** reading a value's origin is one lookup (`fields.<field>.source`), its upstream is
one more (`sources[fields.<field>.source]`), and no response ever presents a number as coming from
several providers at once.

---

## 37. One instrument registry, not per-provider copies

**Decision:** indices and commodities (gold, silver, WTI, Brent, copper, natural gas; spot and
front-month futures) are addressed through one registry in `symbols.py`: one row per instrument,
one column per active provider, and a `None` cell stating the boundary that provider declares.
Former per-provider copies are derived from it or deleted. Retired-provider address constants are
not part of the registry.

**Why:** the same knowledge lived in five tables across four files in three shapes. Adding copper
meant editing every one; a stale spelling drifted silently. Worse, an unconstrained dynamic search
can be wrong exactly here: `WTI`, `GOLD` and `CL` collide with unrelated equity tickers, and the
historical retired search offered symbols its own quote route could not serve. A closed set of
instruments whose names collide with real equities needs a table, and it needs exactly one. Current
resolution has no retired search, scanner or address column.

**The registry is addressing, never scope.** A filled cell says which ticker to ask that provider
for; every provider with a filled cell is still asked in parallel, and the fan-out is unchanged. A
`None` cell records a boundary the provider itself declares ("no spot pair", "indices feed only"),
reported as `NOT_ATTEMPTED` with the reason. One row is one instrument: `RUT`/`IWM` and
`XAUUSD`/`GC1!` stay separate rows, so a spot price is never compared with a futures price.

**A registry row is not snapshot membership.** The registry is broader than the fixed list
`market_indices` reports (`INDEX_SNAPSHOT`: SPX, COMP, DJI, RUT, IWM, VIX). `NDX` was added as a row
so a single-instrument quote folds every spelling (`NDX`, `^NDX`, `NASDAQ:NDX`, `NDX:IND`) onto
one instrument instead of steering Finviz/StockAnalysis to their stock endpoints, and so
Bloomberg's `^NDX` no longer resolves to the equity-class id `^NDX:US` but to `NDX:IND`. The
provider snapshot tables are derived from the registry *restricted to the snapshot list*, so the
row does not silently join the loop. `WTI=F`/`WTIF` are aliases of the front-month future row
(`CL1!`) for the same reason: left to search, Yahoo's futures convention applied to the commodity's
name lands on `XETR:WTIF`, the WisdomTree Japan ETF, a different instrument at a tenth of the
price.

**Consequence:** a registry row is cheap to audit (tests assert every cell is either a spelling or
a documented `None`, and that no two rows claim the same provider spelling), and every spelling in
it was verified against the live upstreams, not copied from another provider's vocabulary.

## 38. One pooled connection per upstream, and one pacing wait per request

**Decision:** each upstream gets one HTTP client per event loop (`http_pool.py`), created on first
use and closed by the lifespan. Bloomberg, whose transport is `curl_cffi`, gets one pooled session
by the same rule. Provider requests wait for their turn in the shared limiter exactly once: the
waiting lives in `call()`, and a request body does not repeat it.

**Why:** every provider built a fresh client per request, so every call paid a new TCP and TLS
handshake. Measured against the live upstreams, that handshake was the largest single term in a warm
response: a Yahoo chart request took 1324-2019 ms with a fresh client and 62-70 ms on a reused
connection, Yahoo's symbol search 5508 ms versus 56-61 ms, and Bloomberg's page 325-725 ms versus
176 ms. The equivalent mistake on the pacing side
was a second `wait_turn` inside the request body after `call` had already taken its turn, which cost
a whole extra `min_interval` per request (measured: an extra 1000 ms on a Yahoo quote).

**Pacing is not the thing to optimise.** A slower knock rate protects an undocumented upstream, and
dropping a connection does nothing for it, so pooling changes no `min_interval`, no `max_inflight`
and no cooldown. What the change removes is the cost the server added on top of the pace.

**A slow first call is a resolver problem, not a request problem.** On a host whose
`/etc/nsswitch.conf` tries mDNS before DNS, the first `getaddrinfo` of a process costs about 5 s
while every later one costs ~20 ms. The lifespan and `/health` therefore start a background
`warm_origins()` that resolves every httpx upstream once, so that second is not on the first user
request's critical path.

**What was deliberately not done.** Yahoo's multi-symbol endpoints would answer the six index quotes
in one request, but they report different numbers: `/v7/finance/quote` gives
`regularMarketPreviousClose` equal to the current price for `^VIX` (a 0.0 % day change where the chart
path reports -2.31 %), and `/v8/finance/spark` reported 281.88 for `IWM` where the chart path reports
280.58. One request is not worth a wrong day change, so the snapshot asks the six quotes
concurrently and keeps the chart path.

**Consequence:** a warm `stock_quote` fell from 1.3-2.0 s to tens of milliseconds once caches are
warm, and the parallel provider legs from 1328 ms to 986 ms with the same providers answering.

---

## 39. An `asyncio` primitive belongs to the loop that created it

**Decision:** the semaphore and interval lock behind `min_interval` / `max_inflight` are created per
event loop on first use, in a weak table keyed by the loop, exactly as `http_pool` keys its clients
and `singleflight` keys its in-flight table.

**Why:** an `asyncio.Semaphore` or `asyncio.Lock` built at import time belongs to no loop. It binds to
the first loop that *contends* it, and the second loop to contend raises
`RuntimeError: <asyncio.locks.Lock ...> is bound to a different event loop`. That is invisible in a
single-loop server and breaks the moment anything starts a second loop: a test runner, a script, a
re-entrant start. The limiter is process-wide and shared, so it was the one place where "one per
loop" had not been applied.

**Consequence:** a limiter's pacing state (`_last_call`, cooldown, cache) stays process-wide on
purpose, because it describes the upstream's patience rather than any one loop. Only the primitives
that a loop must own are per loop.

---

## 40. Identical concurrent work is merged, and never cached by that merge

**Decision:** `singleflight.py` runs `factory()` once per equal key per loop. The first caller
performs the work, everyone else awaits the same task, and the entry disappears when it finishes.

**Why:** a cache answers "have I done this already" and cannot answer "am I doing this right now", so
two identical questions in the same instant both miss it and both go to the network. Measured before
the module existed, repeated concurrent symbol searches duplicated upstream work, and
5 concurrent identical `stock_quote` calls made 5 Yahoo requests, serialised behind
`max_inflight=1`, so cost grew linearly with the caller count. An agent asking for one quote and then
for a batch in the same turn does exactly that.

**A cancelled waiter is detached, not propagated.** Waiters use `asyncio.shield`, so one caller
giving up does not cancel a request the others are still waiting on. A task whose every waiter is
gone still finishes; it is one request the process was already making.

**Single-flight is not a cache.** Nothing is stored, so a request made a moment later is a real
request. Caching stays each provider's short TTL cache, where the staleness ceiling is stated.

---

## 41. Drift is judged on the fields the parser reads, not on the whole shape

**Decision:** every JSON probe declares `watched_keys`, the field names its parser reads, and drift
is reported only when one of those disappears. An added key is never drift. The whole-payload
fingerprint is still recorded, for diagnosis.

**Why:** a whole-shape comparison reports a removed key nobody reads as an outage. Two cosmetic
upstream removals (`COMP.premarketProxyTicker` and `data.epv`) made every response carry
`degraded: true` and three warnings for as long as the process lived, which trains a reader to ignore
the warning that matters.

**Matching is exact on the key, at any depth.** The same field can sit at different depths in Finviz
and StockAnalysis JSON payloads, so a depth-specific path per provider would be another thing to
maintain and get wrong. The question the check answers is "is the field this parser reads still
somewhere in the payload".

**Accepting a new baseline is a decision surface.** `tapebasis_health(accept_baseline=True)`
re-records the current shape and clears drift, because the alternative was a verdict that could only
be cleared by deleting the state file. It reports which probes it re-recorded and which it skipped,
and a probe that is `DOWN` keeps its old baseline because it has no shape to record. Making this an
explicit parameter rather than a side effect keeps "the upstream changed" separate from "I have
decided the change is fine".

---

## 42. Blocking provider work gets its own bounded pool

**Decision:** synchronous provider calls run in a dedicated `ThreadPoolExecutor`
(`blocking_pool.py`, `TAPEBASIS_BLOCKING_THREADS`, default 4) created per event loop, not in the
loop's default executor via `asyncio.to_thread`.

**Why:** Finviz's native screen and several active page, options and local backtest paths are
blocking. The default executor is shared with everything else that pool serves, so a slow screen can
occupy workers for seconds while a fast path queues behind it. The slow work is not more urgent for
being slower; it is less urgent. Retired socket and scanner paths do not consume this pool.

**The limiter, not this number, controls the request rate.** The ceiling only bounds how many slow
calls sit in flight at once, and it is deliberately smaller than the default executor's so a fan-out
cannot flood upstreams the limiters are pacing anyway.

---

## 43. One identity function per instrument, per provider

**Decision:** Bloomberg identity is decided in exactly one place,
`bb_access.resolve_bloomberg()`. Every path that asks Bloomberg goes through it, including the
cross-checked tools. Investing applies the same rule independently: `resolve_investing()` is the only
native identity entry point and every quote path consumes its verified `Resolution.native` identity.

**Why:** `tools_market` resolved through the instrument registry, which states `WTI` has no Bloomberg
spot series, while `bb_access.to_bloomberg()` guessed `WTI:US` from the mechanical rule. The same
symbol was therefore "not carried" to one tool and "W&T Offshore Inc at 2.89" to the other. `USOIL`
became `USOIL:US`, which answers a robot page.

**A boundary the instrument declares is not a resolution failure.** A registry row with an empty
provider cell and a note is a stated limitation of the provider, so it resolves to `symbol=None` with
that note. `to_bloomberg()` refuses the same case rather than guessing, so no caller can invent an id
that belongs to something else. The id a response reports is always the id it fetched.

---

## 44. Coverage is PARTIAL when a leg was asked and produced nothing

**Decision:** `DataProvider` gains `PARTIAL`. `ALL` means every provider that was *asked* answered;
`PARTIAL` means more than one answered while at least one provider that was asked produced nothing.
`verification_for` maps both onto `MULTI_SOURCE`. The ask set is explicit: `Pair.asked` derives it
from the attempts (`error.code != "NOT_ATTEMPTED"`), and `provider_from_answered(answered, asked)`
takes it as an argument.

**Why:** a live `stock_quote` response reported `data_provider: ALL` beside `errors: [{YAHOO, ...}]`
and three answers. Coverage is a claim about the providers a call asked, so listing a failure in the
same payload and then claiming complete coverage is a false statement, not a rounding of one. The
measured case was not a one-off: any provider outage during a fan-out produced it.

**`NOT_ATTEMPTED` is not a failure.** A provider with no endpoint for the request, or one that does
not carry the instrument, was never asked; counting its silence as missing coverage would make every
`XAUUSD` or `WTI` response `PARTIAL` for a boundary that is declared in the registry. Only an
attempt that was made and produced nothing changes the label.

**Consequence:** a caller can now trust `ALL` literally. `PARTIAL` says the values are served but a
leg is missing, and `errors` names it. `providers_answered` remains the precise list either way.

---

## 45. `supplied` and `compared` are different questions about a field

**Decision:** `field_source()` returns `{source, supplied, compared, agreement}`, and
`compared_providers(comparison)` extracts the providers on a side of any pair that reached a verdict
(`match is not None`). `compared` is never wider than `supplied`.

**Why:** filling `compared` from the supplied set reintroduced the original collapse one level down.
Multiple providers can supply a price while only some of the pairs are comparable; the rest were excluded
for a reason (different session, declared feed delay, no print time, no shared definition). Reporting
`agreement: true` against the supplied set therefore claimed agreement for providers that were never
judged. The measured `technical_analysis` price row had several suppliers but few comparable pairs.

**A field a tool does not compare has an empty `compared`.** `stock_prices` compares `price` and
`change_percent` only; `previous_close` and `volume` are served from the freshest provider that has
them and carry `supplied` for who answered with `compared: []`. Listing suppliers there would claim a
check that never ran.

**Back-compat:** `compared` is still the third positional argument, so old call sites keep working;
`supplied=` is the keyword that makes the split explicit.

---

## 46. A provider that prints a time is a provider that can be dated

**Decision:** Finviz's compact `YYYYMMDD` index date is pinned at US/Eastern midnight, not UTC
midnight. `technical_analysis` uses timestamps supplied by active Finviz and Yahoo observations; no
retired scanner `update_time` or analysis `Analysis.time` is requested or presented as current.

**Why:** an earlier technical-analysis implementation lacked print-time guards because its retired
payload supplied no usable observation time. That missing timestamp prevented reliable session
comparison. Removing the route does not relax the surviving comparability rule: active observations
must still establish compatible sessions and print times.

The compact-date bug was the mirror image: Finviz renders `20261111`, and parsing that as UTC
midnight lands on the previous ET date, so a current session was read as the prior one and its
numbers were mixed with genuinely-current ones. A date without a zone is a market-calendar date, and
the market is US/Eastern.

**Consequence:** `technical_analysis` reports an incompatible price pair as `not_comparable` with the
correct reason (different sessions, or 240 minutes past the window) instead of a false conflict, and
`market_indices` rows are internally consistent.

---

## 47. An index row is one session, not one provider per field

**Decision:** `market_indices` resolves the day-quote block (level, previous close, change, change
percent) from providers whose print belongs to the winner's session date. A provider from another
session is excluded, not merely ranked last. Per-index `fields` name each value's source.

**Why:** the measured row reported SPX at a level 0.74 % above its previous close beside a day change
of -0.38 %. The level and previous close came from the provider that had rolled into today, the
change percent from a row still on yesterday. Four numbers describing one observation contradicted
each other.

**A provider with no print time is still consulted last.** It cannot be shown to disagree with the
winner's session. The current `market_indices` calls are limited to Finviz and Yahoo; there is no
retired index row or previous-close value to recover.

**Consequence:** a row can read `previous_close: null` when the winning provider's session has no
previous close to report, which is honest: borrowing the other session's number is the bug.

---

## 48. `range=1d` is not a trading day, and a multi-day window has multi-day sessions

**Decision:** the Yahoo extended-hours request asks for `range=2d`, and the shaper classifies every
candle against its *own* day's session windows from `meta.tradingPeriods`, falling back to
`currentTradingPeriod` when only one day is present.

**Why:** Yahoo stopped returning a `timestamp` array for `range=1d&interval=1m&includePrePost=true`.
It answers with `meta` and `indicators` only, so every call degraded to `errors: [{YAHOO, NO_DATA,
"unexpected response shape: 'timestamp'"}]` and the session timeline vanished from the response
without a test noticing. `range=2d` is the narrowest window that still carries candles.

A wider window brings a second hazard: walking two days of candles against today's single
`currentTradingPeriod` block files yesterday's regular prints as today's pre-market. Each candle is
therefore classified by the windows of the day it falls in. The post window ends after midnight UTC,
so a candle at 00:30 UTC belongs to the previous session's after-hours and must not be filed as the
next day's pre-market.

**Consequence:** the extended-hours response carries real session blocks again, and the classification
is correct across the midnight roll that the wider window introduced.

---

## 49. The price is the session's live print, not the obvious field

**Decision:** `tapebasis.sessions.live_print()` resolves, per active provider, which number that
provider calls the current price and which session printed it. `stock_quote` and `stock_prices` serve
that number and publish its `session`. The row's `change_percent` and `previous_close` describe the
same session.

**Why:** an obvious regular-price field can go stale when the regular session ends. Historical
pre-market measurements showed a frozen regular print beside Finviz's live price, motivating selection
from each provider's evidenced live field rather than field position. The retired readings in that
experiment are evidence for the generic rule, not a currently accessible feed.

Each active provider states the live print somewhere, just not always in the regular field:

| Provider | Stale field | Live field | Own label |
| --- | --- | --- | --- |
| Yahoo chart `meta` | `regularMarketPrice` | `fulldayPrice` | none, inferred from the clock |
| StockAnalysis | `price` | `extended_hours.price` | `fms` (`pre` / `post`) |
| Finviz quote page | none: `last_close` is already the live print | same | timestamp beside it |

**A provider without a session field keeps its old value.** The swap happens only when the provider
itself names a session other than `regular` and carries a number for it. A provider is never credited
with a print it did not send. Retired session labels and update clocks are not requested, and no
substitute field is inferred for them.

**The session is read off the served print, not off a nominated leg.** A feed can state a session
that lags behind another provider's winning print. Both quote tools therefore label the print they
serve, and `price_field` names the provider field that supplied it. Different sessions remain
`not_comparable` instead of being presented as provider disagreement.

**Consequence:** `stock_prices` and `stock_quote` return a current evidenced print where an active
provider supplies one, label its session, and keep its baseline and change internally consistent.

---

## 50. A row's baseline belongs to the same session as its price

**Decision:** when the winning provider states the close its own print is measured against, that close
becomes the row's `previous_close`. It is not borrowed from whichever provider holds the freshest copy
of a previous close.

**Why:** the previous close and the price were resolved independently, so a row could pair today's
pre-market price with a close two sessions old. A historical measurement before the fix paired a
retired-provider price of 355.36 with Yahoo's `previous_close` 348.51. Those two imply +1.97 %, while the `change_percent` beside them
read -0.076 %. The row was internally inconsistent, and the number an agent would compute from it was
reported by no provider at all.

**Why the baseline is exact:** the baseline travels with the print it belongs to, recovered from that
print's own change as `price / (1 + change/100)` rather than borrowed from another column or another
provider. That is the number the provider itself divided by, so it is exact instead of close enough,
and it keeps the reference session right too: a regular print is measured against the prior session's
close and an extended print against the last regular close, which are different numbers by construction.

**Consequence:** a row is a self-consistent observation. Reading `price`, `change_percent` and
`previous_close` from one row and computing the change gives the same answer as the field, whichever
session the row belongs to.

---

## 51. Overnight is an independently read session, not a chart inference

**Decision:** `stock_extended_hours` asks only Yahoo's `/v7/finance/quote` endpoint with
`overnightPrice=true` for its Blue Ocean ATS observation. `overnight` and `overnight_source` retain
that provider identity, and `overnight_readings` contains the actual reading. Its separate endpoint
failure remains visible in `overnight_errors` and the envelope's `errors` without replacing primary
quote-fetch failures. No retired quote socket supplies a second overnight reading, and no alternative
socket or scraping route is substituted.

**Why:** Blue Ocean trades 20:00-04:00 ET, a real session with real prints. Yahoo's 1-minute chart does
not cover that window, but its quote header publishes `overnightMarketPrice`, `overnightMarketChange`,
`overnightMarketChangePercent` and `overnightMarketTime`. Yahoo's `regularMarketPrice` is the published
overnight change reference; regular previous close, `fulldayPrice` and post-market price are not
substitutes. The same header supplies no overnight volume, so that field stays null.

**The price and normalized day change use Yahoo's explicit reference.** On a valid Yahoo observation,
calculate `change` and `change_percent` from its `reference_close`, and name that fact in
`change_reference`. Preserve the provider's reported changes separately rather than silently replacing
them. Never substitute regular previous close, `fulldayPrice` or post-market price. Without a valid
Yahoo reference, normalized change and reference stay null. This rule now describes only Yahoo's own
reading; it does not imply cross-provider overnight corroboration.

**Comparison has a calendar boundary.** A common `overnight` label is insufficient because the session
crosses midnight. Each print's 20:00 ET occurrence is calculated and retained as
`session_window_start_utc`. A normal one-reading result has no corroboration verdict, rather than a
synthetic agreement. Print timestamps retain seconds in `as_of_utc`.

**Closed-venue evidence stays dated rather than becoming live.** At and after 04:00 ET, Yahoo's last
print is preserved with `is_current: false`; `overnight_is_current` is false and that print cannot
replace a pre-market print. A current print must lie between the current occurrence's start and the
response clock, so an old evening print cannot masquerade as the following morning's overnight print.

**A missing print is not a fabricated fallback.** Endpoint errors, typed no-data results and a closed
venue remain distinct. The ordinary Finviz, Yahoo and StockAnalysis pre/post paths continue
independently of this Yahoo-only overnight addition.

**Consequence:** consumers can identify the sole overnight provider, distinguish no print from an
attempted endpoint failure, and avoid mistaking the last overnight trade for live premarket activity.

---

## 52. Inline images are portable output; local chart files are secondary

**Decision:** `stock_chart` uses `chart_service.get_chart_base64` to obtain bytes once, then returns
base64 and `mime_type` in the JSON envelope alongside an optional local path. It does not call
`download_chart` separately. A local write failure preserves the inline image, returns a null path and
records a warning. The existing path-only service remains available for callers that do not want an
inline payload.

**Why:** a remote client cannot follow a path inside the server's container, and a second fetch wastes
upstream capacity and can serve a different image in the two forms. Inline output is portable and the
path remains for local clients that already use it.

**Retention:** the service keeps at most 32 generated PNGs, ordered by modification time, and never
deletes unknown filenames or other contents of an operator-supplied directory. Pruning is best effort;
a live path is not an archive interface and may eventually refer to a pruned file. A local storage
failure does not turn a working PNG into an unavailable MCP result.

---

## 53. Only build inputs enter the image; the host listener starts closed to other devices

**Decision:** Docker copies only explicit distribution inputs and the installed Python package, not the
checkout. The ignore rules exclude local environments, docs, tests, caches, source-control state and
credential-shaped files, while retaining `.env.example`. Compose binds its host port to loopback by
default and only uses a different host address when `TAPEBASIS_BIND_ADDRESS` is explicitly set. The
container's listener remains `0.0.0.0` so its published port can work.

**Why:** copying the checkout carries the entire build context into an unauthenticated runtime image,
including any local `.env` and credentials. Publishing without a host address exposes the listener on
every interface on common Docker installations. The default must be safe even when an operator is
setting up the service for the first time.

**Boundary:** this is not an authentication feature and not a replacement for content-based secret
scanning. A deliberate remote deployment still requires authentication and TLS in front of the server.
DNS rebinding and host-header protections are a separate server-level change, not silently assumed to
exist here.

---

## 54. Close-confirmed backtest signals fill at the next open

**Decision:** RSI, Bollinger, MACD, EMA cross, Supertrend, RSI pullback, Keltner breakout and triple
EMA evaluate a signal at a completed close and execute its entry or exit at the next bar's open.
A final-bar signal cannot create a position. An open position is forced out at the final close.

**Why:** filling at the same close whose value established the signal used a price the strategy could
no longer trade at. It also allowed a final-bar entry and forced exit on the same bar, which is not an
implementable trade. Separating the signal bar from the execution bar makes the trade log, per-bar
equity and return calculation describe the same fills. Entry-bar equity is marked to that bar's close,
and transaction costs still apply at exit.

**Donchian exception:** its existing high/low breakout model identifies an intrabar event and fills at
the same bar's close. That assumption is preserved rather than silently changing the strategy to a
close-confirmed model; the separate assumption and final-bar entry suppression are explicit in
`execution_model`.

---

## 55. Option identity includes side and expiry, and missing is not zero

**Decision:** an option comparison key is side, expiry and strike, all required. Contract-level dates
take precedence, with the chain-level date supplying a missing contract date. Volume, open interest,
IV and quote fields use the first non-`None` provider alias, so a reported `0` is preserved. Missing
values remain `null`, never a fabricated zero. Session price parsing likewise rejects non-finite
numeric values rather than allowing `NaN` or infinity into freshness and comparison calculations.

**Why:** the same strike can describe calls, puts and multiple expiries. Strike-only matching could
report agreement between different contracts, especially when `expiry=None` lets each provider choose
its nearest expiry. Eager `or` aliases also replaced a zero with an unrelated fallback and made absent
activity indistinguishable from real zero activity.

**Consequence:** when the providers do not establish one shared expiry, `stock_options_chain` leaves
`data.expiry` null and records `data.overlap.not_comparable` with its reason. Differing nearest expiries
are not compared. An explicit expiry for which both providers return the same evidenced date retains
normal comparison behaviour.

---

## 56. A non-comparison is evidence, not agreement

**Decision:** every multi-value pair that cannot be judged remains in `pairs` with `match: null` and
a specific reason: non-numeric values, blank symbols, different sessions and
missing print times all receive reasons. `notice` claims compared fields agree only after at least
one comparison reached agreement. If every comparison is unresolved, it states that no agreement
verdict was reached.

`stock_extended_hours` selects the active or latest evidenced pre/post window rather than preferring
whichever session happens to contain a price. Different named windows and undated reads in a shared
window are not judged. An undated print affects only its own pairs. Yahoo and StockAnalysis
`as_of_utc` / `price_timestamp` values establish their own pair evidence; an unrelated regular
quote clock does not date another extended print. StockAnalysis's own pre/post label remains useful
evidence even without a timestamp, but an undated pair cannot agree. Yahoo candle times are seconds-preserving, UTC-aware ISO so this evidence reaches
the existing timestamp parser rather than being discarded by text formatting.

Each `after_hours_readings` entry carries its own print, session, timestamp, normalized `as_of_utc`,
baseline and derived change. It uses the provider's evidenced regular close or extended-change
arithmetic. Finviz can supply its snapshot baseline without proving a session or print time, and those
facts remain null next to the reference instead of suppressing it. The overnight rule of sharing
Yahoo's reference is deliberately not applied to pre/post sessions.

**Why:** silently dropping invalid pairs made an all-empty agreement aggregate indistinguishable from
success. A generic comparison of the first populated extended field could turn yesterday's post print
and today's pre print into a provider conflict. Preserving the raw readings and reason distinguishes
uncorroborated data from both agreement and conflict.

---

## 57. A resolved miss stays visible and keeps its type

**Decision:** resolution is a capability check, not a guarantee of data. In `stock_quote`, a
`NoDataError` after resolution remains `NO_DATA`. `NOT_ATTEMPTED` is reserved for a provider that the
request never asked.

`stock_prices` records a provider's per-symbol exceptions instead of reducing them to message strings
or converting an entirely empty result to `NOT_ATTEMPTED`. Each row exposes `misses` and `errors`,
with `provider`, `symbol`, the retained exception `code` and `message`. A requested Finviz batch
row with no usable price becomes `NO_DATA`. The envelope
aggregates those same symbol-tagged errors. `agrees` is `null` when neither price nor change percent
reached a verdict, and envelope coverage, comparisons and notice are built from the row verdicts.
Coverage belongs to each provider-symbol request, not a union of provider names: a complete `ALL`
row does not overwrite an attempted miss for another symbol. A Bloomberg budget cutoff is never a
request, so that symbol is absent from its ask set and has no Bloomberg error.

`technical_analysis` resolves Finviz and Yahoo independently. Its legacy exchange and timeframe
arguments are echoed, not used for retired upstream analysis. It returns their independent price
observations with the retired indicator analysis explicitly unavailable, not substituted.

**Why:** dropping these distinctions hid provider misses, discarded actionable error codes and could
claim `ALL` while listing failed legs or claiming agreement without a judged pair. Finviz's
last-reported earnings timestamp is likewise not evidence of an upcoming event, so only Yahoo can
populate `next_earnings_date`. Finviz screening keeps its native US filters and ranking; no retired
universe selection or ignored filter argument remains.

---

## 58. Overnight belongs in `stock_extended_hours` until a separate quote expansion

**Decision:** session metadata fixes do not add an overnight capability to `stock_quote`. Overnight
remains in `stock_extended_hours`, where Yahoo's separate quote-header request has explicit failure
and coverage semantics and its own contract tests. No retired socket is introduced into either tool.

**Why:** silently widening `stock_quote` would increase request cost and failure surface for every
quote, including instruments with no Blue Ocean session. Use `stock_extended_hours` for Yahoo's
Blue Ocean price, normalized change and closed-session status. It is single-source for this window.

**Consequence:** `is_current: false` after 04:00 ET remains an ordinary closed-overnight observation,
not an outage. The premarket reading and its comparison stay available independently.
---

## 59. Release publication is downstream of the tested artifact

**Decision:** main tests and package checks never publish. A version tag must match every distribution
and registry version, and the built wheel, sdist, npm tarball and image receive real install or startup
smoke checks. One `release` environment gates all publication. The approved job uses those artifacts
with checksum verification, publishing PyPI, npm and GHCR in sequence, then the MCP Registry after the
packages resolve. Main has no moving image publication and no independent tag image publisher bypasses
this gate.

**Why:** a tag string, a green unit test, or a successfully built file alone does not prove the code
being released. Independent publication workflows allow a later registry to ship after an earlier
smoke test or upload failed. Rebuilding after approval also loses the correspondence between tested
bytes and published bytes.

**Boundary:** registry uploads cannot form one transaction. If a later upload fails, an earlier upload
can remain visible. The pipeline stops instead of pretending a rollback occurred. Its fix is reviewed
deliberately, generally with a new version rather than different bytes carrying an already used one.

---

## 60. Publishing identity is short-lived; npm needs maintainer approval

**Decision:** PyPI and the MCP Registry use GitHub OIDC in the protected `release` publish job. No
persistent PyPI or MCP Registry token is configured in CI. The PyPI pending publisher can create the
first project. npm cannot be configured as a trusted publisher before its package exists, so its first
public upload was an explicit maintainer operation with interactive two-factor authentication before
the release tag. A set release-environment variable then lets the tag job verify that exact existing
version instead of uploading it twice. Registry version and SHA-512 integrity must match the tested
artifact; the marker alone never skips or replaces a package.
npm's trusted publishing is configured, but it cannot authenticate this repository yet. GitHub emits
immutable OIDC subject claims for repositories created after the cutoff, and npm's exchange endpoint
answers with `package not found` before it evaluates the configured publisher. This is upstream
[npm/cli#9969](https://github.com/npm/cli/issues/9969), not a workflow or registry spelling mistake, and
the claim format cannot be switched off here.
Until npm fixes that, the workflow never calls `npm publish`. It calls `npm stage publish` using a
granular access token restricted to **stage only** on the single `tapebasis` package, with no
organization access, no **Bypass 2FA**, the shortest practical expiration and revocation after use. The
secret exists only as the `release` environment secret `TAPEBASIS_NPM_STAGE_TOKEN`. CI therefore cannot
put a new version live on its own: a maintainer approves the staged version with two-factor
authentication on npm, and a later approved run verifies the live version and SHA-512 integrity before
GHCR, the MCP Registry and the Release notes run.

**Why:** a persistent CI token is unnecessary ongoing account exposure. The pending-publisher difference
between registries matters: assuming they both support pre-creation OIDC would guarantee a failed first
npm release, or tempt a permanent token fallback merely to bypass account provisioning. A stage-only
token keeps your approval decisive even if the token leaks. Direct token publication is deprecated and
will be removed in January 2027, so staging is also npm's supported automation direction. The MCP Registry
namespace needs no separate registry account: its `github-oidc` login proves the workflow's repository
identity and permits the matching `io.github.giraygokirmak/tapebasis` namespace.

**Consequence:** registry availability and account provisioning are release prerequisites, not CI
successes claimed in advance, and a release can require two runs. The first stages npm and explicitly
skips images, MCP metadata and Release notes; the second verifies npm and completes the rest. The
staging command's success message is not evidence, because npm can report a staged result while nothing
is live. Only the version and SHA-512 comparison counts. A stage-only token can still move dist-tags and
deprecate versions, so it is not a complete security boundary, and a token-based staged publication has
no trusted-publishing provenance attestation.
A generic failed step is not evidence of a missing secret. Before assigning a cause, inspect the
complete authenticated step log for the empty-secret guard, credential rejection or npm staging
error without copying credential values. A GitHub secret list is a name-only current-state reading:
it cannot expose an earlier run's injected value, prove revocation at the npm account, or disprove a
maintainer's later restoration. Historical release cleanup records likewise are not current credential
inventories. A mistaken removal or restoration must be recorded as an observed action separately from
an inference. Registry read-back still determines whether an interrupted command changed remote state.
Repository publication and recovery never use the browse automation plugin, including for settings or
secret inspection, deployment approval, workflow dispatch or registry publication. Credential-backed
GitHub REST calls and repository scripts are the only agent-operated publication interface. A human
account or two-factor approval is handed off for direct user action through the protected registry
control, never submitted through agent browser automation.

Npm stages the tested archive with an explicit `./dist/` path. Without `./`, npm parses the argument as
a GitHub repository shortcut and may fail over SSH before authentication starts. The CLI version,
repository binding and OIDC identity remain unchanged when correcting this argument parsing. The source
`publishConfig.registry` already selects the official registry. Newer npm examples use `registry-url`,
but pinned `setup-node` v4 also injects a `NODE_AUTH_TOKEN` placeholder and a dummy credential, which
would obscure the exchange failure, so it remains unset. The command uses `--loglevel verbose`, because
npm otherwise hides a token-exchange rejection behind a generic `ENEEDAUTH`. Diagnostic review uses only
non-secret error messages, never token values, and there is no direct-publication fallback to
`NPM_TOKEN` or `NODE_AUTH_TOKEN`. `server.json`, the npm
and PyPI ownership markers
and the OCI ownership label support verified MCP Registry publication after package uploads. `uvx tapebasis` always runs the
Python server; npm supplies only its launcher, not a separate implementation.

---

## 61. Partial release recovery is main-only and MCP-only

**Decision:** a failed tag run is never retried. Recovery uses `workflow_dispatch` on `main` with
`recover_source_run` and `recover_tag` inputs, gated by a separate `release-recovery` environment.
The recovery job skips new main validation and artifacts. It requires the original tag run's passing
validation and build, plus its started protected publish job. It validates the source run's tag,
commit and artifact digest, downloads the exact tested artifacts, and verifies PyPI, npm, and GHCR
content match those artifacts. It can only publish missing MCP Registry metadata; it cannot upload
packages or modify container images. If any package registry differs or is missing, the job stops.
The source bootstrap supplies the required npm bootstrap marker in the `release-recovery` environment.
GitHub Contents API base64 wrapping and ordinary ZIP files without Unix file-type bits are supported;
invalid encoding, path traversal, symlinks, missing members and checksum differences remain fatal.
Its source metadata parser falls back to the declared `tomli` dependency on Python 3.10, where the
standard library has no `tomllib`, exactly as `check_release.py` does. Both read the complete TOML
document; a pre-3.11 import failure is not permission to skip version identity.

**Why:** retrying a failed tag run reuses the old tag's YAML and risks duplicate uploads or overwriting
existing packages with different bytes. A main-only recovery path allows fixing workflow bugs without
moving tags or rebuilding artifacts. Restricting recovery to MCP metadata prevents accidental package
modification during incident response.

**Boundary:** recovery requires the original tag's artifacts to be intact and unexpired. If the tag
artifacts are missing or damaged, recovery cannot proceed; a new tag with a new version is required.
A rejected validation run such as `v1.1.0` has no artifact to resume and no package status to recover.
Its `CHANGELOG.md` publication status records that it was not published, rather than creating an
ordinary GitHub Release that could imply availability. Notes-only recovery still requires passing
validation, a successful build and an intact immutable artifact. The `release-recovery` environment must be configured with main-only deployment restrictions and
reviewer approval to prevent unauthorized registry changes.

---

## 59. News consensus is provider corroboration, not independent verification

**Decision:** the news merge matches a new provider item against an existing
story by same_url, then same_title, then a Jaccard threshold of 0.55 over at
least four significant shared tokens. If a feed already contributed to the
story and the new item matches, the duplicate is counted under
`duplicates_collapsed` and dropped. Consensus requires
`provider_count >= 2`, never a single-provider duplicate, and is labelled
with `consensus_kind: provider_corroboration` so a downstream agent cannot
read it as independent editorial verification. The merged list reorders by
`published_at`, with unknown timestamps sorted last. The default limit of 10,
with requested limits clamped to 1 through 50, is a cap on real unique stories,
not a target to fill, and a shortfall carries
an explicit `shortfall_reason`. Sentiment or editorial providers keep their
primary provenance, and the embedded `data.news` block carries its own labels
so a failed primary leg does not suppress or rebrand the aggregated news.

---

## 63. Continuation, notes and MCP recovery have separate powers

**Decision:** the source-bound `resume_source_run` and `resume_tag` pair may complete missing packages
from an older immutable tag's tested artifacts. The `notes_source_run` and `notes_tag` pair can only
write that tag's GitHub Release notes through a `release-notes` environment. MCP-only recovery remains
restricted to `recover_source_run` and `recover_tag` and can never become a package or image publisher.
Only the notes route accepts a validated tag run whose publication job never started. Blank, incomplete
or mixed dispatch inputs select no writing job.

**Why:** registry content can be partially uploaded while the source artifacts remain correct. Fixing
that requires the original digest-bound artifacts and a fresh reviewed main workflow, not retrying the
old workflow, moving a tag, or rebuilding different bytes. Notes need a narrower permission set than
package publication, and a valid source tag can have useful notes even without a started publisher.

**Boundary:** dispatch inputs enter shell commands through environment variables, never interpolation.
Credential-bearing HTTP helpers strip `Authorization` before following a cross-origin redirect. Only
direct registry HTTP 404 responses establish GHCR absence. Exact bytes or root digest
must match existing content, and authorization, transport and malformed-response failures are fatal.
Each missing tag gets at most one write followed by bounded reads. Release bodies use the reviewed
section from current main's `CHANGELOG.md`, not an automatic commit list or a claim that main is the old
source commit. The dispatched main commit may equal the source commit when the immutable tag points
there directly; source eligibility comes from the original Release push and immutable tag, not from an
unnecessary inequality between those two revisions. A dispatch event still cannot be a source run.
The old immutable tag remains the source of its version and commit binding; read-back of
the Release must match. Release writes omit `target_commitish` after verifying a live immutable tag, so GitHub does
not demand separate workflow-modification authority for an old source commit. This needs only `contents: write`, never
a persistent personal access token or tag movement. No such helper automatically grants the required environment approval.
These bounded release identities have independently reviewed alias exceptions. The `v1.1.1`
continuation can advance only `1` and `latest`, after a second lookup shows that alias at the tested
`1.0.0` digest. The `1.1.2` normal tag writer and its package continuation can advance only `1.1`, `1`
and `latest`, after each alias independently matches the tested `1.1.1` digest
`sha256:18a54e02f28d195030cd02ee1f45088eeb05a34792d532197f143f6a73a209d7` immediately before its
copy. The `1.1.3` normal writer and its package continuation use the same aliases and option, with
the independently read live `1.1.2` digest
`sha256:bfb7bf0adcc6717c0fd3281bc71182078fc861f7b0f49fb73e78018f847dcddd` as their
predecessor. The `1.1.4` normal writer and its package continuation use the same aliases and option
with the independently read live `1.1.3` digest
`sha256:08ded4615b33333c7c0ca988916da4c94f1339b53d664bdaea5b1d4c6f6f9028` as their predecessor.
The `1.2.0` normal writer and its package continuation can independently advance only `1.2`, `1` and
`latest` from the verified `1.1.4` digest
`sha256:c16423260ee6a777f2fa79e9b799da7e9552b136593d314e09243121b1397597`. Read-only GHCR checks on
2026-11-18 matched `1.1`, `1` and `latest` to that predecessor; `1.2` and `1.2.0` were absent.
The `1.2.1` normal writer and its package continuation can independently advance only `1.2`, `1`
and `latest` from the verified `1.2.0` digest
`sha256:91e9f419c8abff54ab9f35285e6306731df1736b8db43959f0d45b0805647c39`. Read-only GHCR checks on
2026-11-19 matched `1.2`, `1`, `1.2.0` and `latest` to that predecessor; `1.2.1` was absent.
The `1.2.2` normal writer and its package continuation can independently advance only `1.2`, `1`
and `latest` from the verified `1.2.1` root digest
`sha256:ecf86d6ec6ab0bfbcc84a1cfc7fcde2d41065312ba4474af252bf9326a5b71e9`. Read-only GHCR checks on
2026-12-15 matched `1.2.1`, `1.2`, `1` and `latest` to that predecessor; `1.2.2` was absent.
Each option is accepted only for its hard-coded version; none is a future-release
policy. Other normal writers, other continuations and MCP-only recovery omit these predecessor
arguments. An exact-version conflict, unrelated conflict, wrong predecessor, wrong
version, authorization failure or transport failure never advances the affected alias. Each operation
still performs at most one write per tag, followed by read-only verification of the new target.
An exact tag imported before a later failure and any earlier approved alias remain verified content,
not content to upload again.
Because Release creation deliberately omits `target_commitish`, GitHub can display `main` there without
changing the verified immutable tag. Later status documentation must not move the tag, patch that display
field to claim the old commit, or alter an existing reviewed Release body merely to record later registry
completion. Independent live checks rather than a Release `target_commitish` value establish registry
content.

---

## 64. Rejected source tags stay visibly unpublished

**Decision:** a source tag that fails validation or has no immutable build artifact does not acquire a
normal GitHub Release through a relaxed recovery route. The reviewed `CHANGELOG.md` section records
the rejection and the registry absence; continuation remains bound to tested artifacts.

**Why:** GitHub Releases represent published releases in the ordinary user interface, while their
prerelease flag means unstable, not unpublished. Creating one for a failed tag would contradict
the artifact checks and could imply installable packages that never existed. A separate record would
require an explicitly non-publication interface, not a silent weakening of the immutable artifact
contract. The rejected `v1.1.0` tag therefore remains a documented, unpublished source milestone.

---

## 62. Analyst counts retain their provider and population

**Decision:** `stock_quote` exposes provider-specific `analyst_targets` outside the ordinary
comparison population. Finviz and Investing retain separate target observations and populations;
there is no shared analyst-target agreement verdict. Finviz's visible
`AnalystRatings` island supplies its distinct visible-firm count together with rating rows, an
`includes_previous_ratings` marker and its date. These are different populations and never form an
agreement verdict or a combined count. Finviz's count does not claim to measure the contributors to
its average target.

No retired target-estimate or rating population is recovered. That earlier scanner/page evidence is
historical only. The active quote preserves Finviz's visible `AnalystRatings` rows and Investing's
separately observed forecast population. Different denominators do not become a recommendation total
merely because label numbers look similar. No target-estimate, rating bucket or analyst count is
recovered through retired access.

**Consequence:** Finviz's derivation remains auditable, Investing's observations remain separate,
and retired provider-prefixed compatibility fields stay null. A missing target count is null, real
zero Finviz buckets stay zero, and no active observation is relabelled as the retired population.
That absence creates no auxiliary request error, requested scope or change to primary quote
coverage. A surviving price target has one exact source under decision 36; no average is compared
against a nonexistent retired reading. `combined_analysis` exposes an empty analyst object and its
own retirement reasons rather than those quote-level provider observations.

---

## 65. Analyst distributions retain their observed fields and rows

**Current scope:** retired scanner bounds, rating buckets and forecast-page counts remain null; no
legacy scanner or page request is made and no replacement target population is synthesized. The
Finviz and Investing rules below describe only their surviving direct observations.

Finviz's Buy / Hold / Sell distribution classifies visible rating rows, not distinct firms or all
analysts. The final label after an arrow or older rating-only `to` separator is used. Recognized exact
labels and audited qualifiers expose `known_phrase` / `known_qualifier` matching metadata; novel labels,
including those ending in a known word, remain `unclassified` rather than inheriting Finviz frontend's
broad Hold or token-based Buy fallback. The derived row distribution deliberately can differ from
Finviz's displayed first-valid-rating-per-distinct-firm summary.

A row's parsed before/after labels and targets sit beside its preserved original strings.
`price_target_to` uses the newest target after a numeric arrow, matching Finviz's own upside calculation.
`implied_upside` is a decimal ratio computed only with the same SSR's positive finite `lastClose` and
remains null when an input is absent, invalid or nonpositive, or the result is non-finite. No other
provider supplies the reference price.

**Why retired observations are not reused:** historical NVDA scanner bounds, rating buckets and
forecast-page counts exposed the differences between target-estimate and rating populations. Those
retired surfaces now supply nothing. The lesson remains to keep Finviz and Investing populations
separate, not to request or reproduce those former fields.

Finviz's SSR retains richer transitions than its summary. Its frontend extracts the newest target for
upside, and a CLSA row carried `High Conviction Outperform → Outperform` with `$425 → $255`. Reusing an
old target, another provider's quote, or a hand-written analyst count would destroy those facts. The
frontend also has broad negative / positive phrase dictionaries and defaults other labels to Hold.
The server retains that useful dictionary evidence but makes unfamiliar labels explicit rather than
calling them a known consensus category.

**Consequence:** consumers can audit which active surface and population supplied every number,
distinguish Finviz visible-row distributions from Investing's forecast observations, and reproduce
each Finviz upside without a price substitution. An active auxiliary failure belongs only to its own
provider. No retired scanner range, distribution or forecast count survives. Richer observations do
not prove cross-provider agreement, a shared analyst denominator or editorial consensus.

Provider-prefixed `data` summaries expose those active counts without requiring consumers to walk
source rows or know institution or analyst names. `tradingview_rating_summary` and related retired
compatibility fields remain null. `finviz_rating_summary` supplies the visible-row total with Buy,
Hold, Sell, No Rating and Unclassified counts, plus scalar Buy/Hold/Sell fields.
Its `label_counts` retains exact values such as Overweight, In-line and Mkt Perform, and
`unlabeled_row_count` retains blank last labels. Both map and sum invariants are testable without
institution or analyst identity. Existing detail blocks stay intact. A Finviz total remains visible
actions including previous or repeated actions, not a firm count. `combined_analysis` does not
manufacture the retired analyst summary or attach retired provenance to Finviz's independent data.
Its analyst object and named capability reasons document the absent feature without an error or
added requested-provider scope. No recommendation total combines providers.

---

## Investing requires exact native identity, separate print clocks and isolated extras

**Decision:** Investing.com is a native equity and ETF reconciliation leg of `stock_quote` and
`stock_prices`, ordered after StockAnalysis and before Bloomberg in `PROVIDER_ORDER` and
`DEFAULT_ORDER`. `investing_quote(symbol, exchange="")` exposes the same verified page directly with
`INVESTING` / `SINGLE_SOURCE` and `cross_checked: false`, while returning `NONE` with a typed error
on every miss or failure. The direct call has no provider fallback.

**Why:** Investing search can return depositary receipts, cross-listings and unrelated asset classes
with the same symbol. Search order cannot prove identity. Only an exact native primary listing is
accepted without an exchange constraint, and the quote page must repeat the search instrument id,
symbol, exchange, currency, supported class and native path. No `/equities/<company>` slug is
constructed and no same-symbol foreign listing is substituted. Ambiguity, an unsupported class or a
mismatch is refused instead of becoming a plausible quote.

**Regular and extended prints are different observations.** `lastUpdateTime` dates the regular
print and `shown_date_time` dates each extended print; both are epoch milliseconds and remain
separate before freshness arbitration. The displayed `lastClose` is not assumed to be an arithmetic
previous close and is retained only as `investing_last_close_value` plus an exclusion explanation.
A separately published ETF `keyStatistics.prevClose` is the only admitted Investing baseline.

**Provider-only data cannot broaden comparison silently.** Investing supplies `market_cap` and
`pe_ratio` getters, but market cap is structurally `not_comparable` because providers can use
different share-count bases and as-of dates; P/E keeps its ordinary comparison. The average analyst
observation remains provider-labelled even where Finviz and Investing publish a comparable number;
their target populations, forecast counts and rating summaries are not combined. Investing's forecast population, Buy/Hold/Sell
buckets and daily technical model stay in `investing_analyst`, prefixed count/summary fields and
`investing_technical_1d`, never combined with other analyst populations or presented as Tapebasis
`technical_analysis`.

**Consequence:** `stock_prices` reads every resolved Investing identity with shared search/page
pacing and no provider-specific batch cap. Health uses a local TLS-aware probe because plain
`httpx` is refused; the probe reuses only the browser-capable access needed for transport while
independently checking exact NVDA identity and quote timestamp behavior. This adds only the
`investing_quote` tool and its metadata/docs, with no release, AUR or MCP registry publication
change.

---

## Equibles stays isolated, authenticated and plan-gated

**Decision:** phase 1 consists of `stock_fundamentals`, `stock_analyst_estimates` and
`stock_ownership_flows`. Phase 2 consists of `stock_short_positioning`,
`stock_options_analytics` and `stock_price_history`. All six use only the official
`https://api.equibles.com/v1` REST routes. Fourteen `equibles_*` family tools additionally expose
188 selected JSON GET routes through exact `dataset` and `filters` arguments. Equibles is represented
by the `EQUIBLES` provider label,
but not by `PROVIDER_ORDER`, `tools_market.ALL_PROVIDERS` or the reconciler's `DEFAULT_ORDER`.
Existing Finviz/Yahoo data and `stock_options_chain` are unchanged. Raw upstream objects stay in
named datasets rather than one combined payload. Provider rating, squeeze-score, prediction and AI
Brief datasets remain raw and source-labelled, never Tapebasis recommendations or synthesis.

**Why:** the integration has a distinct authentication, redistribution and freshness contract. A
Finviz-like scalar merge would lose filing scope, original units and publication delay, and would
make an uncorroborated licensed dataset look like multi-source agreement. Keeping Equibles outside
`PROVIDER_ORDER` is deliberate: that list drives existing market fan-out, comparisons, resolution
labels and freshness selection. It is not the catalogue enum. The six tools raise
`DataProvider.EQUIBLES` directly and leave every existing price leg unchanged.

### Attribution and failure are first-class

Every returned tool envelope carries exact `attribution: "Data by Equibles"`, `as_of`, per-dataset
`freshness` and `reporting_delay`, `access`, `params_applied` and the no-merge policy, including
when no dataset answered. Caller-argument validation happens before envelope construction and is not
disguised as an upstream response. A failed or denied dataset keeps its delay definition and null
observation dates instead of inheriting the local response clock. Intended query parameters stay
visible on preflight denial, with no claim that they were sent.

A partial dataset failure remains `data_provider: EQUIBLES`, not `PARTIAL`. `PARTIAL` is a
multi-source coverage statement and would make these responses sound corroborated. `errors` names
the failed dataset, `fields` identifies only Equibles as supplier, and `data` preserves the
surviving raw blocks. With some `403` responses, the status is `partially_available` and
`plan_required_datasets` lists the unavailable blocks. A dataset-wide plan denial expands that list
to the actual requested dataset names, not a synthetic `all` item. When all fail, state is `NONE` and `data` is null
while access/freshness metadata remains visible.

Freshness uses dataset-specific observation semantics rather than the maximum of every upstream
date. Statements use fiscal period dates, insiders use `transactionDate` while filing dates stay
separate as `publication_at`, guidance uses `filedDate`, short interest uses `settlementDate` and
options use underlying close/open-interest dates. `expiration` is a contract schedule, not an
observation. Publication availability must not be conflated with the value's observation date.
`observation_age_seconds` and date-only approximation flags never imply exact intraday knowledge.

### Actual API plan response replaces the local redistribution assertion

**Decision:** remove `TAPEBASIS_EQUIBLES_ENTITLEMENT`, the pre-request `not_entitled` refusal and
every local paid-tier helper. A normal Bearer key can be used with the documented Free, Plus or Pro
plan. The real API response is authoritative: `401` becomes `NOT_CONFIGURED`/`auth_rejected`, and
`403` becomes `PLAN_REQUIRED`. Some successful and some denied datasets become
`partially_available`, never an empty success or alternate-provider result. The contract has one
official `access` field and no legacy `entitlement` alias.

**Why:** a local policy could not verify an upstream plan and incorrectly denied accessible datasets
before the provider could answer. It also confused a cryptographic authentication fact with separate
operator obligations concerning use and redistribution. The operator remains responsible for those
obligations; Tapebasis's hermetic suite makes no claim to have validated a real account or contract.
A separate opt-in live check is not a contractual entitlement or a substitute for that operator review.

The frozen route map is exclusively an allowlist, not a plan authority. Options require the plan
Equibles documents for them, currently Plus or Pro. General live-price arbitration does not call
Equibles, and option analytics stay distinct from raw chains. Live transcript datasets bypass the
cache. Grouped calls expose no free URL or automatic pagination, and no runtime OpenAPI download is
used to expand the surface. Account-owned route families, binary/CSV assets, institution-copy
backtests and direct two-institution portfolio comparison remain out of scope.

### Secrets and quota fail closed

The token is read only from `TAPEBASIS_EQUIBLES_API_KEY`, with no companion plan setting. It is
placed only in an `Authorization: Bearer ...` header to the hard-coded official origin. URLs,
provenance, responses, exception strings and health state never contain it. Cache identity contains
a short SHA-256 fingerprint, so a key rotation misses the previous key's cache without
retaining the credential. Redirect responses are refused, upstream error prose is replaced with a
sanitized category, and no undocumented routes are reachable.

One selected dataset means one request and no automatic pagination. The transport explicitly calls
the shared limiter with `attempts=0`. Its general configuration remains intact but does not re-enable
Equibles retries. A `429` retains only public `X-RateLimit-*` and reset details, and blocks later
calls until reset. The block is checked both before entry and inside the protected send path; a
loop-local lock makes that check plus the one corresponding request atomic. A second concurrent
caller therefore cannot cross the daily quota after the first caller observes its `429`, even if
ordinary limiter concurrency is configured wider. These locks are weakly per event loop; there is
no import-time global asyncio primitive.

Health deliberately does not call the quota-bearing Equibles API. It reports local key presence
and, after a real response, structured quota/reset state through `rate_limits`.
A configured key is not described as verified access. `tapebasis_health` coverage describes all
checks in its local report, not network use, and `tapebasis_tool_map.providers_answered` describes
providers represented in the local catalogue, not providers contacted or exclusively reconciliation
legs.

**Validation boundary:** all transport, concurrency, access and freshness tests are hermetic
mocks. The suite automatically refuses any unfaked `api.equibles.com` transport. A separate opt-in
check on 2026-11-18 used an authorized process-environment credential for one company-profile request
and one raw options-chain request without recording the credential. The profile returned
`access: configured`; the chain returned `PLAN_REQUIRED`. These two observations are not validation of
every route, a successful Plus or Pro options response, or the operator's publication rights.

---

## Equibles joins exactly two shared fields, guarded by equivalence

**Decision:** `PROVIDER_ORDER`, `tools_market.ALL_PROVIDERS`, `DEFAULT_ORDER` and
`FRESHNESS_PROVIDER_ORDER` keep only the general market legs. Equibles stays out of live-price
ordering, health HTTP fan-out and symbol discovery. A separate
`RECONCILIATION_PROVIDER_ORDER = (*PROVIDER_ORDER, "EQUIBLES")` drives comparison and provenance
ordering, so an explicitly created capability attempt can be compared without inheriting a market
leg anywhere else. Period- and filing-scoped sidecars stay independent of the quote winner.

Only two shared observations are admitted:

- `stock_earnings` compares a Finviz quarterly `epsEstimate` with an Equibles EPS estimate when
  metric, period, statistic, unit, basis and dimensions match exactly and exactly one candidate
  matches. The raw Finviz row publishes no unit, basis or dimensions, so such a row is listed in
  `declined_comparisons` with that reason instead of producing agreement or disagreement. Equibles's
  numeric `dimAnalystCount` is carried separately as
  `eps_estimate_analyst_counts[eps_estimate_<period>]`, single-source and keyed by the provider's own
  period. The `analyst` display string is never parsed, a missing count stays null and a real zero
  stays zero.
- `stock_ownership` compares the latest Finviz `short_interest_shares_k * 1000` with Equibles
  `shortPosition` only when the FINRA `settlementDate` is identical. The converted unit is shares
  and the observation date is the settlement date. A missing or ambiguous counterpart is
  `not_comparable` and shows both sides' dates, never a new current price or ownership population.
  Insider and institutional table remain Finviz-only and the envelope remains `FINVIZ`.

Both adapters require `TAPEBASIS_EQUIBLES_API_KEY` before their fetch function is even scheduled; an
unconfigured deployment sends no Equibles request, supplies no Equibles attempt, adds no Equibles
entry to `providers_answered`, `sources`, `fields` or `errors`, and leaves `ALL`/`PARTIAL` exactly as
the other providers determine it. Both adapters accept the provider's actual plan response instead
of asserting a local paid tier. Every dedicated Equibles dataset stays single-source.

Historical OHLCV is never a live price, another fiscal period's EPS is never this period's EPS
estimate, a different filing population is never the same ownership observation, and option summary
analytics are never option contract rows.

**Why:** a blanket "never merged" rule hid genuinely identical observations, while name-based
merging would manufacture consensus from unrelated populations. Dynamic provider scope makes the
licensed provider's absence cost nothing and its presence prove itself field by field. Returning
`declined_comparisons` with a reason is deliberately different from both `match: true` and
`match: false`: an unproven basis is not evidence of a provider conflict.

**Validation boundary:** the equivalence, settlement-date, keyless-no-transport, coverage-preserving
and null-versus-zero behavior is tested hermetically in `test_equibles_integration.py`. The two
explicit live checks described above did not exercise these shared comparisons, prove paid options
coverage or establish publication rights.

## Attempt-scoped health is not the global monitor verdict

**Decision:** every ordinary response scopes `health_warn` and `degraded` to `Pair.asked`, the
providers that were actually attempted. An empty internal health scope is empty, never a wildcard
for `ALL`. Bloomberg's open transport circuit adds response-local degraded state only for responses
that attempted Bloomberg. The explicit `tapebasis_health` report remains the global view.

**Why:** an unrelated upstream failure is useful operator telemetry but cannot truthfully mark an
unaffected response as degraded. Replacing coverage-derived responded-provider scopes with a global
verdict creates the opposite error. Coverage, provider health and agreement remain independent.

---

## Frozen Equibles data also owns the published schema

**Decision:** every grouped Equibles tool publishes dataset-discriminated `oneOf` branches generated
from its frozen route catalogue, including exact allowed filters, required filters and declared
bounds. The ordinary `dataset` and `filters` callable remains unchanged. Real MCP `tools/call`
validation and direct invocation both use the same frozen authority before transport.

**Why:** publication and invocation diverge when one strips the typed arguments or generates a
second dataset list. Publishing copied low-level tool models preserves FastMCP's registered
function metadata and callable argument binding. Validation makes the route catalog discoverable
without allowing an arbitrary URL, implicit pagination, route fallback or symbol substitution.

---

## Explicit earnings pages preserve the default view

**Decision:** `stock_earnings` keeps its legacy visible defaults independently of the new pagination
arguments: up to 12 quarterly rows and 200 revisions, plus annual and reaction tables. An explicit
`sections` list pages the complete selected source tables in their existing chronological order.
`table_pages` reports source and returned counts, and `latest_quarter` remains a pre-page summary.
`fundamental_series` is opt-in and never introduced by table selection.

**Why:** changing a default 50-row page into a silent new cap would have truncated existing clients
rather than solving large explicit responses. Preserving source order and metadata makes a selected
history traversable without pretending that Equibles estimates or comparison populations changed.

---

## Related

- [Architecture](Architecture): how these decisions are implemented
- [Response Contract](Response-Contract): the observable result
- [Releasing](Releasing): account setup and the release procedure
- [Development](Development): house rules derived from these decisions
