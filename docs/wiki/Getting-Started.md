# Getting Started

## Requirements

- Python 3.10 – 3.13
- No API keys, database or external services for the general market tools; dedicated Equibles tools
  require their own Bearer key

## Install

### PyPI or npm

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run the Python distribution directly:

```bash
uvx tapebasis --help
```

With Node.js 18 or newer, the npm launcher runs that same `uvx tapebasis` command:

```bash
npx tapebasis --help
```

The launcher has no runtime dependencies of its own, forwards arguments and environment, and works over stdio. Set `TAPEBASIS_UVX` if uvx is not on the client's `PATH`. It prints an installation link when uv is missing. On Windows it invokes an executable directly, without a command shell.

The `v1.2.1` Python and npm artifacts, MCP Registry metadata and reviewed GitHub Release are published,
with source-bound read-back recorded after the protected continuation completed. GHCR serves the
`1.2.1` image for `linux/amd64` and `linux/arm64`. The declared next version, `1.2.2`, is a release
candidate rather than a claim of registry availability. A checkout installation uses that candidate's
source and is not identical to the published `1.2.1` package. See [Releasing](Releasing) for the
protected publication steps. A historical live Equibles check confirmed one company-profile
request, while that account returned `PLAN_REQUIRED` for the options chain. This does not establish
Plus or Pro coverage or publication rights. See [Releasing](Releasing) for publication run IDs and
image digests.

Package names and Git tags do not prove that every registry carries the same release. Consult the
reviewed [changelog](https://github.com/giraygokirmak/tapebasis/blob/main/CHANGELOG.md) for summaries
and [Releasing](Releasing) for publication status and partial-release recovery. The release tag alone
never proves that the staged npm approval and protected continuation have completed.

### Checkout

```bash
git clone https://github.com/giraygokirmak/tapebasis.git
cd tapebasis
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e .
```

Verify:

```bash
tapebasis --help
python -c "from tapebasis import server; print('ok')"
```

## Run over stdio (most MCP clients)

stdio is the default transport. The client spawns the process and talks over stdin/stdout.

```jsonc
// Claude Desktop: ~/Library/Application Support/Claude/claude_desktop_config.json
//                 (Linux: ~/.config/Claude/claude_desktop_config.json)
{
  "mcpServers": {
    "tapebasis": {
      "command": "npx",
      "args": ["tapebasis"],
      "env": {
        "MARKETAUX_API_TOKEN": "",     // optional; leave empty to use local scoring
      }
    }
  }
}
```

Alternatively, use `"command": "uvx", "args": ["tapebasis"]`, or the absolute path to the checkout's tapebasis executable. `npx` and `uvx` must be available in the client process's `PATH`; some GUI clients do not inherit your shell's `PATH`.

## Run over streamable HTTP

```bash
tapebasis streamable-http --host 0.0.0.0 --port 8000
```

| Flag | Env fallback | Default |
| --- | --- | --- |
| `--host` | `HOST` | `127.0.0.1` |
| `--port` | `PORT` | `8000` |

Endpoints:

- `POST/GET /mcp`: the MCP streamable-HTTP endpoint
- `GET /health`: cached health verdict plus per-provider rate-limit state, no upstream call (safe for
  container healthchecks)

```bash
curl -s localhost:8000/health | python -m json.tool
```

Bind to `127.0.0.1` unless you are behind a private network. The server has no authentication of its
own.

## First calls

```
stock_quote("AAPL")            # every provider that carries it
stock_quote("XAUUSD")          # gold: Bloomberg, other active providers not carried
market_indices()               # S&P 500, Dow, Nasdaq, Russell 2000, VIX
stock_news("NVDA")
market_sentiment("TSLA")       # works with no API key
tapebasis_health()             # upstream drift/outage + rate-limit state
tapebasis_tool_map()           # what is multi-sourced, before calling anything
```

## Reading your first response

```jsonc
{
  "data_provider": "ALL",
  "verification": "MULTI_SOURCE",
  "providers_answered": ["FINVIZ", "YAHOO", "SA", "INVESTING", "BLOOMBERG"],
  "notice": "Every provider asked answered (Finviz, Yahoo Finance, StockAnalysis, Investing.com and Bloomberg). Coverage is ALL; agreement is a separate axis. Compared fields agree within tolerance. The value shown is FINVIZ's because it printed more recently than the other providers'.",
  "data": { "price": 332.33, "previous_close": 331.9, ... },
  "fields": {
    "price": { "source": "FINVIZ", "supplied": ["FINVIZ", "YAHOO", "SA", "INVESTING", "BLOOMBERG"], "compared": ["FINVIZ", "YAHOO", "SA", "INVESTING", "BLOOMBERG"], "agreement": true },
    "peers": { "source": "FINVIZ", "supplied": ["FINVIZ"], "compared": [], "agreement": null }
  },
  "freshness": {
    "finviz": "2026-11-04T15:42:00+00:00",
    "investing": "2026-11-04T15:40:00+00:00",
    "yahoo": "2026-11-04T15:39:00+00:00",
    "sa": "2026-11-04T15:39:00+00:00",
    "bloomberg": "2026-11-04T15:30:00+00:00",
    "chosen": "FINVIZ",
    "decision": "newest",
    "newest_print": "2026-11-04T15:42:00+00:00"
  },
  "comparisons": [
    { "field": "price", "match": true,
      "values": { "FINVIZ": 332.33, "YAHOO": 331.9, "SA": 331.9, "INVESTING": 332.32, "BLOOMBERG": 332.1 },
      "diff": 0.43, "diff_pct": 0.1294 }
  ],
  "resolutions": {
    "FINVIZ": { "symbol": "AAPL", "method": "normalise" },
    "YAHOO": { "symbol": "AAPL", "method": "alias" },
    "SA": { "symbol": "aapl", "method": "mechanical" },
    "INVESTING": { "symbol": "6408", "method": "search" },
    "BLOOMBERG": { "symbol": "AAPL:US", "method": "mechanical" }
  },
  "warnings": [],
  "degraded": false
}
```

Key things to notice:

1. `data_provider` is `ALL` and `providers_answered` names every provider that answered.
2. `data.price` is **one** number. `freshness` explains where it came from: Finviz printed at
   `15:42Z`, Investing at `15:40Z`, Yahoo and StockAnalysis at `15:39Z`, and Bloomberg at `15:30Z`,
   so the newest reading won. These same-session prints are at most 12 minutes apart, within the
   15-minute comparison window. Every raw price is still in `comparisons`.
3. `fields` shows `price.source` is `FINVIZ`, the freshest print, cross-checked against the other
   active providers whose readings were judged (`compared`), while `peers` came from Finviz alone.
   Per-field provenance, not a blanket claim: a value is never labelled as a joint product of
   multiple providers.
4. The empty `warnings` list fits this fully agreeing example. When providers describe different
   sessions, a `Not cross-checked` warning is not an error: session-relative fields such as day
   change, previous close and volume are **not** compared. Reporting that is more honest than calling
   it a conflict or silently implying agreement.
5. `resolutions` shows the ticker each provider was asked for. This is where a symbol surprise
   becomes explicable. If that symbol was resolved but a provider returned nothing, its error stays
   `NO_DATA`; it is not turned into `NOT_ATTEMPTED`.

The positive `Compared fields agree within tolerance` notice requires an actual agreeing pair.
Unusable pairs stay visible with `match: null` and a `not_comparable` reason. If no comparison can
reach a verdict, the notice states that instead of implying agreement.

If `data_provider` were `FINVIZ`, `YAHOO`, `SA`, `INVESTING` or `BLOOMBERG`, the notice would say
the data is **not corroborated** and an agent must relay that. `TRADINGVIEW` never appears as a live
state: disabled compatibility handlers return `NONE` and `errors: []` with their explicit local status.
A `BLOOMBERG` label is worth one extra check:
its equity and index quotes are exchange-delayed, so `exchange_delay` and `print_time` travel with the
payload and decide whether the number can be called live.

## An instrument only some providers carry

```
stock_quote("XAUUSD")
```

```jsonc
{
  "data_provider": "BLOOMBERG",
  "verification": "SINGLE_SOURCE",
  "providers_answered": ["BLOOMBERG"],
  "notice": "Only Bloomberg answered. This is single-source and not corroborated.",
  "data": { "price": 4042.04, ... },
  "comparisons": [],
  "resolutions": {
    "FINVIZ": { "symbol": null, "note": "Finviz carries US equities/ETFs only" },
    "YAHOO": { "symbol": null, "note": "Yahoo Finance has no spot gold pair; its nearest series is COMEX gold futures (GC=F), a different instrument, not substituted." },
    "SA": { "symbol": null, "note": "StockAnalysis's quote API carries US equities and ETFs only" },
    "BLOOMBERG": { "symbol": "XAUUSD:CUR", "method": "alias" }
  },
  "errors": []
}
```

Gold demonstrates the rules: active providers that do not carry spot gold are outside coverage,
not failures. Yahoo's note refuses to substitute a futures contract for a spot pair. Bloomberg
alone supplies this response, so it is `BLOOMBERG` / `SINGLE_SOURCE`, not `ALL`. If Bloomberg's
page is blocked or times out, no retired provider supplies a substitute quote.

## Bloomberg: one provider asked, so single-source

```
bloomberg_markets()
```

```jsonc
{
  "data_provider": "BLOOMBERG",
  "verification": "SINGLE_SOURCE",
  "providers_answered": ["BLOOMBERG"],
  "cross_checked": false,
  "reconciliation_leg": false,
  "print_time": null,
  "data": {
    "government_yields": [
      { "symbol": "GT10:GOV", "name": "US 10 Yr", "price": 4.8777106, "change_percent": -0.0102 }
    ],
    "indices": [ { "symbol": "SPX:IND", "name": "S&P 500", "price": 7688.62 } ],
    "commodities": [ ... ],
    "fx": [ ... ]
  },
  "warnings": [ "Bloomberg's market board carries no per-instrument print time ..." ]
}
```

This tool asks one provider, so the payload is single-source by construction. The provider itself is
not: `stock_quote` asks Bloomberg in parallel with every other provider, and its reading appears in
`comparisons`. There its declared 15-minute delay is handled openly: a pair a delay length apart is
reported as `not_comparable` with the reason, and a delayed page never wins a freshness tie. The
government benchmark curve is the capability no other provider here publishes, which is why the
provider is worth asking at all. Access needs `curl_cffi`, which `pip install -e .` brings in:
bloomberg.com rejects plain HTTP clients on the TLS fingerprint.

## Next

- [Response Contract](Response-Contract): every field explained
- [Tools Reference](Tools-Reference): all 56 tools
- [Equibles Datasets](Equibles-Datasets): exact grouped dataset names, routes and filters
- [Configuration](Configuration): environment variables
- [Docker](Docker): prebuilt GHCR image or a local build
