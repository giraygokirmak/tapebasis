# Health Monitor

Active providers depend on things that can move without notice: Finviz's HTML class names and
unversioned `/api/*` JSON islands, Yahoo's chart API shape, StockAnalysis's quote API envelope and
Investing's identity-verified native pages. Retired access has no probe or request scope.

A provider that catches its own exception looks healthy from the outside. So the monitor probes each
upstream **independently of the provider code paths**: it can fail even when every tool call
succeeds, and that failure is the signal.

The direct network probe set covers Finviz, Yahoo and StockAnalysis. Bloomberg is a leg too, but it
cannot be safely probed, see below. Investing has its own local TLS-aware native search and
quote-page probe, also described below. Equibles has a local-only probe: it checks key presence and
remembers public quota headers after a real API response, never spending upstream quota for health
or claiming to verify plan access. Retired capabilities have no probe, limiter or network state.

## Probes

| Probe | Provider | Asserts |
| --- | --- | --- |
| `finviz.indices_api` | FINVIZ | `DJI`, `SPX`, `COMP` keys present in `/api/indices_data` |
| `finviz.quote_html` | FINVIZ | `js-snapshot-table` marker still in the rendered `/stock?t=AAPL` page |
| `finviz.news_api` | FINVIZ | `html` key present in `/api/news/quote/AAPL` |
| `yahoo.chart_api` | YAHOO | `chart.result[0].meta` and `chart.result[0].timestamp` present for an equity |
| `yahoo.chart_fx` | YAHOO | the FX resolution path still answers (`EURUSD=X`) |
| `yahoo.chart_crypto` | YAHOO | the crypto resolution path still answers (`BTC-USD`) |
| `sa.quote_api` | SA | `data.p` present in `/api/quotes/s/aapl` |
| `investing.quote_html` | INVESTING | Native search identifies one supported instrument, then the page repeats its id, symbol, exchange, currency and class and supplies a print clock |
| `equibles.api_key` | EQUIBLES | Local only: key presence and last real public quota headers. No URL is contacted and no plan is inferred |

Bloomberg has **no network probe**, deliberately. Its site gates plain HTTP clients on the TLS fingerprint:
`httpx` receives a 403 robot page whatever headers it sends, while `curl_cffi` with a specific
impersonation version gets 200. A probe built on `httpx` would therefore report `DOWN` on a perfectly
healthy provider. `bloomberg_quote` / `bloomberg_markets` report the failure actually hit
(`UPSTREAM_BLOCKED`, `SCHEMA_DRIFT`, `NOT_CONFIGURED` when `curl_cffi` is
missing), and the tool response is the availability signal. `tapebasis_tool_map` names Bloomberg in
`providers_answered` and warns that its quote pages have no network probe, so the gap is
stated rather than implied. Investing instead has a local, TLS-aware `investing.quote_html`
probe. It reuses the exact native search and verified quote-page boundary: supported class,
instrument id, symbol, exchange, currency, native path and print timestamps must all agree.
It verifies that access path without claiming every other Investing listing or page is healthy.

Equibles is not a reconciliation leg and its `equibles.api_key` probe deliberately never reaches a
network URL. If `TAPEBASIS_EQUIBLES_API_KEY` is absent, its status is `NOT_CONFIGURED`; otherwise it
is `OK` with the explicit statement that only an actual tool call verifies account access. This
status is not a health claim about account plan access or publication rights. It records only public
`X-RateLimit-*` quota counters after real responses. `tapebasis_health` under `rate_limits`
also carries daily `quota`, `quota_blocked_until_epoch`, `quota_blocked_remaining_s` and
`quota_block_active` when provided by a real response. No raw Bearer key, response prose or synthetic
health-request quota consumption is involved.

The two extra Yahoo probes exist because the FX and crypto ticker conventions are separate
assumptions. A probe that only checked `AAPL` would keep reporting `OK` while `EURUSD=X` silently
started 404-ing, and the old version of this page documented a `XAUUSD=X` probe, which tested a pair
Yahoo never carried. A probe must exercise a ticker the provider actually serves.

Probes use a browser User-Agent and the same headers a real request would send, so a WAF change is
caught rather than bypassed by an unusual header.

## Fingerprints and baselines

A probe that returns HTTP 200 with a renamed field is still broken. So each successful probe records
a **SHA-256 fingerprint of the payload's key paths** as a baseline:

```json
{
  "probes": {
    "finviz.quote_html": {
      "status": "OK",
      "fingerprint": "3f8a…",
      "checked_at": "2026-11-04T06:20:11+00:00"
    }
  }
}
```

Persisted to `~/.tapebasis/health_state.json` (override: `TAPEBASIS_HEALTH_STATE`). Later
probes compare against it, so a renamed field is caught even though the endpoint still answers 200.

The baseline file matters: without it, the first probe of a shape that already drifted would be
recorded as the new normal. With it, drift is detected on the next round.

## Drift is judged on the fields this server reads

A whole-shape comparison reports a removed key nobody reads as an outage. Two cosmetic upstream
removals (`COMP.premarketProxyTicker` and `data.epv`) did exactly that: every tool response carried
`degraded: true` and three warnings for as long as the process lived, which trains a reader to ignore
the warning that matters.

So every JSON probe declares `watched_keys`: the field names its parser actually reads. Drift is
reported when one of those disappears. An **added** key is never drift, because a superset cannot
break a parser. Matching is exact on the key and happens at any depth, since the same field sits at
different depths per endpoint, such as Finviz's nested quote island or StockAnalysis's `data.p`.

The full key-path fingerprint is still recorded, because it is the useful thing to look at when
diagnosing a rename.

## Resetting a baseline

After an intentional upstream change that you have checked and adapted to, the stored baseline is
stale and will keep reporting `DRIFT`. Ask the monitor to accept the shape it is serving now:

```
tapebasis_health(accept_baseline=True)
```

The result carries `baseline_accepted` with the probes it re-recorded and the ones it skipped, and a
warning naming the accepted probes. A probe that is `DOWN` has no shape to record and keeps its old
baseline.

Accepting is a decision, not a convenience: it states that the current payload is correct and the
difference was cosmetic or already adapted to. Only do it when you know the current shape is right,
because it hides an active drift. Editing the state file by hand is no longer needed for this, though
deleting it still works as a hard reset:

```bash
rm ~/.tapebasis/health_state.json
```

Retired probe IDs in an older persisted file are not live monitored-provider scope. They are not
recontacted, but old baselines and verdicts should not be presented as current health. Use
`accept_baseline=True` only after reviewing the current active probes, or explicitly reset the state
file to discard those legacy entries. Ordinary compatibility responses and `tapebasis_tool_map` do
not add retired-provider health scope.

In Docker, the state lives on the `tapebasis-state` volume:

```bash
docker compose exec tapebasis rm /home/mcpuser/.tapebasis/state/health_state.json
```

## Verdicts

| Status | Meaning |
| --- | --- |
| `OK` | Status and shape match the baseline |
| `DRIFT` | Answered, but the status or shape changed: renamed field, moved route, missing marker |
| `DOWN` | Timeout, connection error, or unexpected HTTP status |
| `UNKNOWN` | Not probed yet |
| `NOT_CONFIGURED` | Used by the local Equibles probe when its key is absent; not equated with upstream downtime |

## How drift reaches a normal tool call

Drift is surfaced, never swallowed. A response that attempted an affected provider gets:

- a `warnings` entry naming the affected upstream
- `degraded: true`
- a `WARNING` appended to `notice`.

```jsonc
{
  "data_provider": "ALL",
  "notice": "Every provider asked answered ... WARNING: the provider health monitor reports an upstream change or outage, see tapebasis_health.",
  "warnings": ["FINVIZ finviz.quote_html: DRIFT, payload shape changed"],
  "degraded": true
}
```

`degraded` is scoped to the providers **this call actually attempted**. A Finviz-only tool does not go
degraded because an unrelated Yahoo endpoint drifted. An empty internal health scope does not mean the global `ALL`
state. Direct Marketaux configuration or transport failures remain structured request errors, never
synthetic monitor findings, and no retired probe exists. Bloomberg has no network probe, but its open failure circuit marks only
calls that attempted Bloomberg as degraded. A response that reached `ALL` can still be `degraded: true`:
coverage and upstream health are separate facts, and both are reported.

## Timing

| Setting | Default | Effect |
| --- | --- | --- |
| `TAPEBASIS_HEALTH_ENABLED` | `true` | Turn the monitor on/off |
| `TAPEBASIS_HEALTH_INTERVAL` | `300` | Seconds between background probe rounds |
| `TAPEBASIS_HEALTH_TTL` | `60` | Seconds a cached verdict is reused |
| `TAPEBASIS_HEALTH_TIMEOUT` | `12` | Per-probe HTTP timeout (s) |

The monitor runs in the background; tool calls only read the cached verdict, so **health checking
never adds latency to a data call**. `/health` also reads the cache, so it is cheap enough for a
container healthcheck to hit every 30 s.

## `tapebasis_health`

```
tapebasis_health()                      # cached verdict
tapebasis_health(refresh=True)          # probe the active network providers now
tapebasis_health(accept_baseline=True)  # accept the shape being served now
```

Returns per-probe status, message, fingerprint, and whether the result matches the baseline, plus a
`rate_limits` block with each provider's limiter state:

```jsonc
{
  "providers": { "FINVIZ": "OK", "YAHOO": "OK", "SA": "OK", "INVESTING": "OK",
                 "EQUIBLES": "NOT_CONFIGURED" },
  "degraded": false,
  "issues": [ ... ],
  "bloomberg_circuit": {
    "circuit": "closed", "consecutive_failures": 0, "cooldown_remaining_s": 0.0,
    "failure_threshold": 2, "cooldown_s": 60.0
  },
  "rate_limits": {
    "FINVIZ": { "min_interval_s": 0.35, "max_inflight": 2, "cooling_down_s": 0.0,
                "block_streak": 0, "cached_entries": 9 },
    "YAHOO": { "min_interval_s": 1.0, "max_inflight": 1, "cooling_down_s": 4.7,
               "block_streak": 1, "cached_entries": 3 },
    "SA": { "min_interval_s": 0.5, "max_inflight": 2, "cooling_down_s": 0.0,
            "block_streak": 0, "cached_entries": 5 },
    "BLOOMBERG": { "min_interval_s": 10.0, "max_inflight": 1, "cooling_down_s": 0.0,
                   "block_streak": 0, "cached_entries": 1 },
    "INVESTING": { "min_interval_s": 2.0, "max_inflight": 1, "cooling_down_s": 0.0,
                   "block_streak": 0, "cached_entries": 2 },
    "EQUIBLES": { "min_interval_s": 1.0, "max_inflight": 1, "cooling_down_s": 0.0,
                  "block_streak": 0, "cached_entries": 1,
                  "quota": { "daily_limit": 100, "remaining": 0,
                             "reset_at": "2026-11-19T00:00:00+00:00" },
                  "quota_blocked_until_epoch": 1795046400.0,
                  "quota_blocked_remaining_s": 3600.0,
                  "quota_block_active": true }
  }
}
```

Retired provider labels appear in neither `providers` nor active limiter state. The legacy
`tv_access.limiter_state()` helper is descriptive only, with `enabled: false`; it creates no limiter
and attempts no call.

`BLOOMBERG` appears under `rate_limits` but not under `providers`: it is paced like the other
upstreams, and it is not probed. `bloomberg_circuit` separately exposes `closed`, `open` and
`half_open`, its real upstream failure streak, threshold and retry delay. `open` is a 60-second
bounded pause after consecutive real failures, including validated transport and parsing failures;
`half_open` permits one recovery probe after expiry. Only a valid, parseable quote HTML body closes
it, while another real upstream failure reopens it. A malformed HTTP 200 is a failure. Missing
instrument data (`NO_DATA`) adds no upstream failure, proves no recovery and does not close the
circuit. Bloomberg is never permanently disabled by this mechanism. Caller cancellation is not counted as a second
failure. This is different from ordinary pacing cooldown, although both can be visible at once.

`EQUIBLES` appears under `providers` as well as `rate_limits`, but its provider entry describes local
configuration rather than upstream accessibility. The quota example means a real earlier tool call
exhausted the daily allowance: do not call again until its structured reset. This state is kept only
in the running process's in-memory limiter, not in `health_state.json`: restarting loses the
remembered reset, so cross-process or cross-restart quota coordination needs an external control.
Health `refresh=True` still makes no artificial Equibles request.

A positive `cooling_down_s` means a provider is paused right now: after a `429`, or after the
Bloomberg bot wall answered 403. That is usually the explanation for a response that suddenly went
single-source. Use `refresh=True` when you suspect drift but the cache has not rolled over.

## Probe health vs. request health

The probes answer "is the upstream shape still what the parser expects". They cannot answer "was this
particular request rate-limited". Those are separate diagnostics:

| Symptom | Where to look |
| --- | --- |
| A provider silently stopped contributing | `errors` (codes) + `rate_limits` (`cooling_down_s`) |
| A provider answers but fields are missing | probe `DRIFT` for that provider |
| Everything is `NONE` | DNS/network first, then `tapebasis_health(refresh=True)` |
| `bloomberg_*` returns `NONE` / `UPSTREAM_BLOCKED` / `UPSTREAM_RATE_LIMIT` | there is no probe: inspect `bloomberg_circuit`, `rate_limits.BLOOMBERG.cooling_down_s` and the typed request error |

## Probes are paced like every other request

A probe goes through its provider's limiter, so the monitor looks like the same well-behaved client
the rest of the server does. Before this, three Yahoo probes were gathered at once against a limiter
configured for one request per second and one in flight, on the same upstream the server paces
precisely because it answers `429` to a burst.

A probe round therefore takes longer than an unpaced gather would, and costs nothing on the request
path, which only reads the cached verdict.

## Why not just retry?

A retry fixes a transient failure. Drift is not transient: the endpoint answers, it just no longer
means what the code assumes. Retrying forever would look healthy while returning wrong numbers. The
monitor's job is to make that state visible to the agent reading the response.

## Related

- [Response Contract](Response-Contract): `degraded` and `warnings`
- [Configuration](Configuration): the health and rate-limit variables
- [Troubleshooting](Troubleshooting): what to do when a probe reports `DRIFT`
