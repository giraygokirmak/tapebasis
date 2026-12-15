# Configuration

Every setting is optional. Defaults are chosen so a bare `pip install` works.

## Server

| Variable | Default | Purpose |
| --- | --- | --- |
| `HOST` | `127.0.0.1` | Bind address for streamable-http (`--host` overrides) |
| `PORT` | `8000` | Bind port (`--port` overrides) |
| `DEBUG_MCP` | - | Any non-empty value enables debug logging |

## Health monitor

| Variable | Default | Purpose |
| --- | --- | --- |
| `TAPEBASIS_HEALTH_ENABLED` | `true` | Turn the drift monitor on/off |
| `TAPEBASIS_HEALTH_INTERVAL` | `300` | Seconds between background probe rounds |
| `TAPEBASIS_HEALTH_TTL` | `60` | Seconds a cached verdict is reused |
| `TAPEBASIS_HEALTH_STATE` | `~/.tapebasis/health_state.json` | Baseline + verdict file |
| `TAPEBASIS_HEALTH_TIMEOUT` | `12` | Per-probe HTTP timeout (s) |

See [Health Monitor](Health-Monitor).

## Rate limiting (registered providers)

Market-comparison upstreams are undocumented and rate-limited by their owners, so their registered
request paths use a per-provider limiter
([`ratelimit.py`](https://github.com/giraygokirmak/tapebasis/blob/main/src/tapebasis/ratelimit.py)).
This includes TradingView scanner and chart websocket, Finviz HTML/JSON, Yahoo chart API,
StockAnalysis quote API, Investing pages and Bloomberg quote pages. The documented Equibles API is
the exception to scraping, not to pacing: its authenticated reads use the same limiter, but do not
retry after daily-quota exhaustion. Direct Marketaux has a separate cache and daily budget, while
direct CoinGecko makes uncached requests bounded by its HTTP timeout; neither uses `ProviderLimiter`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `TAPEBASIS_TV_MIN_INTERVAL` | `0.5` | Minimum seconds between TradingView request starts |
| `TAPEBASIS_TV_MAX_INFLIGHT` | `2` | Max concurrent TradingView requests |
| `TAPEBASIS_TV_MAX_RETRIES` | `2` | Retries per TradingView request |
| `TAPEBASIS_FINVIZ_MIN_INTERVAL` | `0.35` | Minimum seconds between Finviz request starts |
| `TAPEBASIS_FINVIZ_MAX_INFLIGHT` | `2` | Max concurrent Finviz requests |
| `TAPEBASIS_FINVIZ_MAX_RETRIES` | `2` | Retries per Finviz request |
| `TAPEBASIS_YAHOO_MIN_INTERVAL` | `1.0` | Minimum seconds between Yahoo request starts |
| `TAPEBASIS_YAHOO_MAX_INFLIGHT` | `1` | Max concurrent Yahoo requests |
| `TAPEBASIS_YAHOO_MAX_RETRIES` | `2` | Retries per Yahoo request |
| `TAPEBASIS_YAHOO_CACHE_TTL` | `15` | Quote cache lifetime (s); absorbs the duplicate asks of one agent turn |
| `TAPEBASIS_SA_MIN_INTERVAL` | `0.5` | Minimum seconds between StockAnalysis request starts |
| `TAPEBASIS_SA_MAX_INFLIGHT` | `2` | Max concurrent StockAnalysis requests |
| `TAPEBASIS_SA_MAX_RETRIES` | `2` | Retries per StockAnalysis request |
| `TAPEBASIS_SA_TIMEOUT` | `20` | stockanalysis.com HTTP timeout (s) |
| `TAPEBASIS_SA_CACHE_TTL` | `20` | Quote cache lifetime (s); the upstream advertises a 3 s shared cache |
| `TAPEBASIS_INVESTING_MIN_INTERVAL` | `2.0` | Minimum seconds between Investing request starts |
| `TAPEBASIS_INVESTING_MAX_INFLIGHT` | `1` | Max concurrent Investing requests |
| `TAPEBASIS_INVESTING_MAX_RETRIES` | `2` | Retries per Investing request |
| `TAPEBASIS_INVESTING_IMPERSONATE` | `chrome124` | Browser fingerprint used by the native search and quote page |
| `TAPEBASIS_INVESTING_TIMEOUT` | `30` | investing.com HTTP timeout (s) |
| `TAPEBASIS_INVESTING_CACHE_TTL` | `20` | Verified quote-page cache lifetime (s) |
| `TAPEBASIS_INVESTING_SEARCH_CACHE_TTL` | `600` | Native search-result cache lifetime (s) |
| `TAPEBASIS_BLOOMBERG_MIN_INTERVAL` | `10.0` | Minimum seconds between Bloomberg request starts |
| `TAPEBASIS_BLOOMBERG_MAX_INFLIGHT` | `1` | Max concurrent Bloomberg requests |
| `TAPEBASIS_BLOOMBERG_MAX_RETRIES` | `1` | Retries per Bloomberg request |
| `TAPEBASIS_BLOOMBERG_IMPERSONATE` | `chrome124` | Browser fingerprint `curl_cffi` presents; `chrome` and `chrome131` are refused |
| `TAPEBASIS_BLOOMBERG_TIMEOUT` | `30` | bloomberg.com HTTP timeout (s) |
| `TAPEBASIS_BLOOMBERG_CACHE_TTL` | `60` | Bloomberg page cache lifetime (s) |
| `TAPEBASIS_BLOOMBERG_DEADLINE_SECONDS` | `12.0` | Overall deadline for direct `bloomberg_quote` and `bloomberg_markets`, recorded as `TIMEOUT` |
| `TAPEBASIS_BLOOMBERG_QUOTE_DEADLINE` | `12.0` | Longest `stock_quote` waits for its Bloomberg leg before recording a `TIMEOUT` |
| `TAPEBASIS_BLOOMBERG_BATCH_MAX` | `4` | Tickers per `stock_prices` call asked of Bloomberg |
| `TAPEBASIS_BLOOMBERG_BATCH_BUDGET` | `12.0` | Total seconds one `stock_prices` call may spend inside the Bloomberg leg; the rest is reported, not waited out |

Some behaviours are not configurable, because they are safety properties rather than tuning knobs:

- **A shared, exponential cooldown.** After a `429` (or a websocket `invalid symbol` / `resolve
  error`), the provider is paused for the whole process: 5 s, doubling to a 120 s ceiling, with
  jitter, decaying on success. One blocked request protects every later caller instead of each one
  rediscovering the block.
- **A bounded Bloomberg circuit.** Two successive real upstream failures pause new work for 60 seconds;
  the provider is never permanently disabled. Cached quotes remain available. Expiry exposes
  `half_open` and admits one controlled transport probe: a validated success closes the circuit,
  another real failure reopens it. An HTTP 200 with malformed provider data is a failure, not a
  success. Caller cancellation does not increment the upstream failure streak, and unrelated provider
  pacing keeps its existing behavior. Failure and cooldown thresholds are fixed, not public tuning
  knobs.
- **A short TTL cache**, so a quote asked twice in one agent turn does not reach the network twice.
  The native market-comparison adapters have one: TradingView 15 s (scanner) and 120 s (chart),
  Finviz 30 s, Yahoo 15 s, StockAnalysis 20 s, Investing 20 s for quote pages and 600 s for native
  search, Bloomberg 60 s. Marketaux separately caches articles and sentiment for four hours with a
  stale-on-failure policy; direct CoinGecko does not cache its HTTP response.
- **A paced request, waited for once.** A provider request waits its turn in the shared limiter, and
  the request body does not wait a second time. Waiting in both places cost a full extra
  `min_interval` on every single call.
- **Primitives that belong to their loop.** The semaphore and interval lock behind
  `min_interval` / `max_inflight` are created per event loop on first use and keyed weakly by the
  loop, like the pooled HTTP clients. An `asyncio` primitive built at import time binds to the first
  loop that contends it, and the second loop to contend raises
  `RuntimeError: ... is bound to a different event loop`.
- **A per-process gate.** Limiter state is process-local; running several containers multiplies the
  effective request rate.

Yahoo is paced slowly (`1.0 s`, one at a time) because it starts answering `429` after a short burst
and stays angry for a while. Bloomberg is paced slowest of all (`10 s`, one at a time): its HTML path
tolerated five requests 10 s apart, while its separate API bucket burned after about ten rapid calls
and stayed 403 for minutes. Raising concurrency or lowering an interval increases throughput at the
cost of a block that outlasts the burst.

Because that pace is slow, the quote tools bound the cost instead of hiding it:
`TAPEBASIS_BLOOMBERG_QUOTE_DEADLINE` turns a queued or blocked leg into a stated `TIMEOUT` while the
other readings still go out, `TAPEBASIS_BLOOMBERG_BATCH_MAX` caps how many tickers one
`stock_prices` call asks Bloomberg about, and `TAPEBASIS_BLOOMBERG_BATCH_BUDGET` stops the leg once
the time is spent: a batch used to wait through multiple pacing intervals. Tickers the
budget cut off are named in `warnings`, so they never look like instruments Bloomberg does not carry.

StockAnalysis sits in the middle (`0.5 s`, two at a time): it fronts its API with Cloudflare and
advertises a 3 s shared cache, so a normal pace is fine, while a burst from one IP is still punished.
Its quote leg needs no batch cap for that reason, and `TAPEBASIS_SA_CACHE_TTL` absorbs the duplicate
questions of one agent turn without ever serving a price a live feed would disagree with.

Current limiter state (`min_interval_s`, `max_inflight`, `cooling_down_s`, `block_streak`,
`cached_entries`) is reported by `tapebasis_health` and `GET /health` under `rate_limits`.
For Equibles it additionally includes public `quota` counters, `quota_blocked_until_epoch`,
`quota_blocked_remaining_s` and `quota_block_active` once a real response supplies those headers.
This quota and reset state is process-local and in-memory: restarting loses the remembered deadline,
so deployment-level quota coordination still needs an external control.

## Equibles

Equibles is a separate single-provider surface. Only its official versioned REST routes are used;
no web-page scraping or general market comparison is involved. Every general market tool still
works without these variables.

| Variable | Default | Purpose |
| --- | --- | --- |
| `TAPEBASIS_EQUIBLES_API_KEY` | unset | Key sent only in the `Authorization: Bearer ...` request header to the official API origin |

| `TAPEBASIS_EQUIBLES_TIMEOUT` | `30` | HTTP timeout in seconds; keep it positive for ordinary operation |
| `TAPEBASIS_EQUIBLES_CACHE_TTL` | `900` | In-memory cache lifetime in seconds; keyed by query and short SHA-256 key fingerprint, never the raw key. Live transcripts bypass cache |
| `TAPEBASIS_EQUIBLES_MIN_INTERVAL` | `1.0` | Seconds between API requests |
| `TAPEBASIS_EQUIBLES_MAX_INFLIGHT` | `1` | Ordinary request concurrency; a separate loop-local quota gate serializes the quota check plus its corresponding send |
| `TAPEBASIS_EQUIBLES_MAX_RETRIES` | `1` | Ordinary shared-limiter setting only. The Equibles tool transport explicitly requests zero retries, so this setting does not re-enable them |

There is no local plan or redistribution assertion. The account's actual Free, Plus or Pro API response
decides dataset access, and a normal Bearer key is not intrinsically restricted to Free. Equibles
documents daily request allowances of 100 for Free, 10,000 for Plus and 100,000 for Pro. Option
routes require the documented paid plan, currently Plus or Pro. The 14 grouped tools expose only the
local frozen allowlist, not arbitrary URLs or runtime schema downloads. Account-owned route groups
and binary/CSV assets remain excluded. The operator remains responsible for API terms and permitted
redistribution; hermetic tests do not validate a real credential, plan or publication rights.

Without the key, every Equibles call returns `NOT_CONFIGURED` with `access.status: not_configured`
before transport. Upstream `401` returns `NOT_CONFIGURED` with `auth_rejected` and marks the key
unusable. Upstream `403` returns `PLAN_REQUIRED` with `plan_required`; a mixed multi-block response
uses `partially_available` and lists `plan_required_datasets`. Neither denial becomes empty or
substitute data. Every returned envelope preserves `Data by Equibles`, `as_of`, per-dataset
`freshness`, `reporting_delay` and `access`, including configuration/plan denial and transport failure.

The same key optionally enables an exact-context EPS-estimate comparison in `stock_earnings` and the
same-FINRA-settlement-date short-interest comparison in `stock_ownership`. These conditional adapters
add no live-price provider or ownership population. With the key absent no adapter is called, no
Equibles request or provider scope appears, and shared tools keep the coverage their other providers
earn. Malformed caller arguments fail before envelope construction. Secret-bearing upstream error text
is not repeated, redirects are refused and cache identity changes when a key rotates. See
[Response Contract](Response-Contract), [Tools Reference](Tools-Reference) and
[Equibles Datasets](Equibles-Datasets).

Each selected grouped dataset makes exactly one JSON GET, with no automatic pagination or alternate
provider. Every established tool also bounds its individual selected datasets. A daily `429` is never
retried. Public `Retry-After` and `X-RateLimit-*` headers are parsed where available, new requests stay
blocked until that reset, and the health tool reads only this local state plus key presence; it does
not spend quota on an artificial health request. Live transcript datasets bypass the cache. The
remembered reset and blocker are in-memory only, so a restart or another worker does not inherit them.

## Concurrency and blocking work

| Variable | Default | Purpose |
| --- | --- | --- |
| `TAPEBASIS_BLOCKING_THREADS` | `4` | Worker ceiling for the pool that runs blocking provider calls |

Much of the provider layer is synchronous: native TradingView scanning posts through HTTPX and can
sleep through bounded backoff, chart and quote history use `websocket-client`, and Finviz's HTML
scraping and local option/backtest calculations block too. Each has to be moved off the event loop.
Using `asyncio.to_thread` would place that work on the loop's default executor, shared with
everything else that pool serves. Under its default sizing an eight-core host has twelve workers, so
a whole-market screen can occupy them for seconds while an unrelated fast path queues behind it.

Blocking provider work therefore gets its own pool with its own ceiling
([`blocking_pool.py`](https://github.com/giraygokirmak/tapebasis/blob/main/src/tapebasis/blocking_pool.py)).
The default is deliberately smaller than the default executor's, because this is the *slow* lane: the
limiter, not this number, controls the request rate, and this only bounds how many slow calls can sit
in flight. The pool is created once per event loop and shut down with the server lifespan.

Nothing collapses duplicate concurrent work at the tool level: identical requests that arrive in the
same instant are merged by [`singleflight.py`](https://github.com/giraygokirmak/tapebasis/blob/main/src/tapebasis/singleflight.py),
so five identical `stock_quote` calls make one Yahoo request instead of five serialised behind
`max_inflight=1`. Nothing is cached there: that stays each provider's short TTL cache.

## Finviz (provider layer)

| Variable | Default | Purpose |
| --- | --- | --- |
| `FINVIZ_CACHE_TTL` | `30` | Scraped-page cache lifetime (s) |
| `FINVIZ_TIMEOUT` | `25` | finviz.com HTTP timeout (s) |
| `FINVIZ_MAX_RETRIES` | `2` | Retries per failed request inside the provider layer |
| `FINVIZ_CHART_DIR` | `~/.tapebasis/charts` | Optional local chart copy; at most 32 generated PNGs, with inline base64 always primary |
| `FINVIZ_NEWS_TTL` | `60` | News cache lifetime (s) |
| `FINVIZ_USER_AGENT` | browser UA | Override the User-Agent sent to finviz.com |

Finviz's quote data is scraped from rendered HTML, so a short cache keeps prices fresh at the cost of
more upstream requests. `FINVIZ_CACHE_TTL=30` is a deliberate middle ground.

`FINVIZ_TIMEOUT=25` is a fail-fast ceiling: the fan-out waits for the slowest leg, so a hanging Finviz
sets the latency of a response that the other providers could have answered in a second.

## TradingView provider layer

The `TRADINGVIEW_MCP_*` variables tune technical analysis and native scanner resilience inside the
provider package. The independent Yahoo OHLCV backtest calculator does not read them. The scanner,
chart websocket and every tool-level fan-out also use the `TAPEBASIS_TV_*` limiters above: every native
request passes their ordinary cap and spacing, while analysis calls with throttle enabled additionally
use the `TRADINGVIEW_MCP_*` in-flight slots and start interval. These legacy settings do not replace
the tool limiter.

| Variable | Default | Purpose |
| --- | --- | --- |
| `TRADINGVIEW_MCP_MIN_INTERVAL_S` | `0.5` | Minimum seconds between analysis-call starts |
| `TRADINGVIEW_MCP_MAX_INFLIGHT` | `2` | Max concurrent analysis calls |
| `TRADINGVIEW_MCP_RETRY_DELAYS` | `1.0,4.0` | Retry backoff schedule (seconds, comma-separated) |
| `TRADINGVIEW_MCP_RETRY_JITTER` | `0.2` | ±20 % jitter so parallel callers do not retry in lockstep |
| `TRADINGVIEW_MCP_SOCKET_TIMEOUT` | `20` | Socket timeout (s) |
| `TRADINGVIEW_MCP_CACHE_TTL` | `60` | Successful-result cache lifetime (s) |
| `TRADINGVIEW_MCP_STALE_TTL` | `21600` | How long a cached result may still be served (6 h) |
| `TRADINGVIEW_MCP_FAILURE_COOLDOWN_S` | `15` | Pause after a failure before retrying |
| `TRADINGVIEW_MCP_BATCH_BUDGET_S` | provider default | Wall-clock budget for one batch of analysis calls |
| `TRADINGVIEW_MCP_BATCH_MAX_CONSECUTIVE_FAILS` | provider default | Abort a batch after this many consecutive failures |

## News and sentiment

| Variable | Default | Purpose |
| --- | --- | --- |
| `MARKETAUX_API_TOKEN` | - | **Optional.** Licensed Marketaux news + entity sentiment |
| `MARKETAUX_DAILY_BUDGET` | `90` | Marketaux request cap per day |

Neither is required. Without a token, sentiment is scored locally from Finviz headlines and
Finviz and Yahoo can still contribute `stock_news` stories. The direct Marketaux leg is still
attempted locally, without a tokenless HTTP request, and remains visible as `MARKETAUX` /
`NOT_CONFIGURED` in errors and provider-call coverage. See [Sentiment](Sentiment).

## No proxy configuration

There is deliberately **no proxy support**. Every provider reaches its upstream directly. If
you need egress control, do it at the network or container level.

## Example `.env`

```bash
# Health monitor
TAPEBASIS_HEALTH_ENABLED=true
TAPEBASIS_HEALTH_INTERVAL=300
TAPEBASIS_HEALTH_TTL=60

# Finviz
FINVIZ_CACHE_TTL=30
FINVIZ_TIMEOUT=25

# Per-provider pacing
TAPEBASIS_TV_MIN_INTERVAL=0.5
TAPEBASIS_TV_MAX_INFLIGHT=2
TAPEBASIS_FINVIZ_MIN_INTERVAL=0.35
TAPEBASIS_FINVIZ_MAX_INFLIGHT=2
TAPEBASIS_YAHOO_MIN_INTERVAL=1.0
TAPEBASIS_YAHOO_MAX_INFLIGHT=1
TAPEBASIS_YAHOO_CACHE_TTL=15
TAPEBASIS_SA_MIN_INTERVAL=0.5
TAPEBASIS_SA_MAX_INFLIGHT=2
TAPEBASIS_SA_CACHE_TTL=20
TAPEBASIS_BLOOMBERG_MIN_INTERVAL=10.0
TAPEBASIS_BLOOMBERG_MAX_INFLIGHT=1
TAPEBASIS_BLOOMBERG_DEADLINE_SECONDS=12.0
TAPEBASIS_BLOOMBERG_QUOTE_DEADLINE=12.0
TAPEBASIS_BLOOMBERG_BATCH_MAX=4
TAPEBASIS_BLOOMBERG_BATCH_BUDGET=12.0

# Optional official Equibles REST tools. Keep the real key only in a protected
# process environment; never share a committed example containing a real key.
TAPEBASIS_EQUIBLES_API_KEY=
# The real Free, Plus or Pro API response controls dataset access.
# No local plan assertion variable is used.
TAPEBASIS_EQUIBLES_TIMEOUT=30
TAPEBASIS_EQUIBLES_CACHE_TTL=900
TAPEBASIS_EQUIBLES_MIN_INTERVAL=1.0
TAPEBASIS_EQUIBLES_MAX_INFLIGHT=1

# Optional: licensed news + sentiment
# MARKETAUX_API_TOKEN=
MARKETAUX_DAILY_BUDGET=90
```

Docker reads `.env` automatically. For stdio clients, pass variables in the client's `env` block or
export them in the parent process.

## Data written to disk

| Path | Contents | Safe to delete? |
| --- | --- | --- |
| `~/.tapebasis/health_state.json` | Probe baselines + last verdicts | Yes, re-baselines on next round |
| `~/.tapebasis/charts/` | Generated chart PNGs | Yes |

The chart service retains at most 32 PNGs with its own generated filename pattern, deleting the oldest
by modification time. It never deletes unrelated files or unknown filenames, even when the configured
chart directory already contains them. Retention is best effort: a filesystem pruning error does not
invalidate a downloaded inline image. Directory write and cleanup races can temporarily exceed the
limit until the next successful cleanup. `FINVIZ_CHART_MAX_FILES` is not configurable.

Both live under `~/.tapebasis` by default; in Docker that is the `tapebasis-state` volume. The image
itself receives only the installed package, including its coinlist text data. Runtime state under
`.tapebasis` is excluded from the Docker build context.

## Symbol resolution cache

Symbol resolution is cached per `(provider, query)` for **1 hour**, in memory. It is not persisted and
has no environment variable: a restart simply re-resolves. This is separate from the rate-limit TTL
cache, which is measured in seconds.

## Related

- [Health Monitor](Health-Monitor): what the health variables control
- [Docker](Docker): volume layout and `.env` handling
- [Troubleshooting](Troubleshooting): symptoms traced to settings
