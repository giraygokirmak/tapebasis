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

The `v1.2.3` release contains the native TradingView restoration. Its PyPI and npm packages, MCP
Registry metadata, GHCR image and reviewed GitHub Release are published, with source-bound read-back
recorded after the protected continuation completed. GHCR serves `1.2.3`, `1.2`, `1` and `latest`
for `linux/amd64` and `linux/arm64` at root digest
`sha256:a15a69baf4e98bc71ee80db1441ec991f774a6c4d1f5d10f38bc3d7917cfc9a4`. The immutable `1.2.2`
tag keeps its original source and bytes; its Python and npm packages were published, while its GHCR
image, MCP Registry metadata and GitHub Release were not completed. See [Releasing](Releasing) for
immutable release identity and the protected publication steps. A historical live Equibles check
confirmed one company-profile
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
stock_quote("XAUUSD")          # gold: TradingView and Bloomberg, the rest not carried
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
  "providers_answered": ["TRADINGVIEW", "FINVIZ", "YAHOO", "SA", "INVESTING", "BLOOMBERG"],
  "notice": "Every provider asked answered (TradingView, Finviz, Yahoo Finance, StockAnalysis, Investing.com and Bloomberg). Coverage is ALL; agreement is a separate axis. Compared fields agree within tolerance. The value shown is FINVIZ's because it printed more recently than the other providers'.",
  "data": { "price": 332.33, "previous_close": 331.9, ... },
  "fields": {
    "price": { "source": "FINVIZ", "supplied": ["TRADINGVIEW", "FINVIZ", "YAHOO", "SA", "INVESTING", "BLOOMBERG"], "compared": ["TRADINGVIEW", "FINVIZ", "YAHOO", "SA", "INVESTING"], "agreement": true },
    "peers": { "source": "FINVIZ", "supplied": ["FINVIZ"], "compared": [], "agreement": null }
  },
  "freshness": {
    "tradingview": "2026-11-04T15:41:00+00:00",
    "finviz": "2026-11-04T15:42:00+00:00",
    "yahoo": "2026-11-04T15:39:00+00:00",
    "sa": "2026-11-04T15:39:00+00:00",
    "investing": "2026-11-04T15:40:00+00:00",
    "bloomberg": "2026-11-04T15:30:00+00:00",
    "chosen": "FINVIZ",
    "decision": "newest",
    "newest_print": "2026-11-04T15:42:00+00:00"
  },
  "comparisons": [
    { "field": "price", "match": true,
      "values": { "TRADINGVIEW": 331.9, "FINVIZ": 332.33, "YAHOO": 331.9, "SA": 331.9, "INVESTING": 332.32, "BLOOMBERG": 332.1 },
      "diff_pct": 0.1294 }
  ],
  "resolutions": {
    "TRADINGVIEW": { "symbol": "NASDAQ:AAPL", "method": "search" },
    "FINVIZ": { "symbol": "AAPL", "method": "normalise" },
    "YAHOO": { "symbol": "AAPL", "method": "alias" },
    "SA": { "symbol": "aapl", "method": "mechanical" },
    "INVESTING": { "symbol": "6408", "method": "search" },
    "BLOOMBERG": { "symbol": "AAPL:US", "method": "mechanical" }
  },
  "warnings": [
    "Not cross-checked (no shared basis for comparison): change_percent, previous_close, volume"
  ],
  "degraded": false
}
```

Key things to notice:

1. `data_provider` is `ALL` and `providers_answered` names every provider that answered.
2. `data.price` is **one** number. `freshness` explains where it came from: Finviz printed at
   `15:42Z`, TradingView at `15:41Z`, Investing at `15:40Z`, Yahoo and StockAnalysis at `15:39Z`,
   and Bloomberg at `15:30Z`, so the newest reading won. Every raw price is still in `comparisons`.
3. `fields` shows `price.source` is `FINVIZ`, the freshest print, cross-checked against the other
   active providers whose readings were judged (`compared`), while `peers` came from Finviz alone.
   Per-field provenance, not a blanket claim: a value is never labelled as a joint product of
   multiple providers.
4. The non-Bloomberg same-session price pairs are at most three minutes apart, within the
   15-minute comparison window. Bloomberg's nearest pair is 12 minutes apart, so its declared delay
   leaves that pair `not_comparable`; it stays in `supplied` and `values`, but not in `compared`.
   A warning about session-relative fields is not an error: those fields had no shared session
   baseline, so day change, previous close and volume were not compared.
5. `resolutions` shows the ticker each provider was asked for. This is where a symbol surprise
   becomes explicable. If that symbol was resolved but a provider returned nothing, its error stays
   `NO_DATA`; it is not turned into `NOT_ATTEMPTED`.

The positive `Compared fields agree within tolerance` notice requires an actual agreeing pair.
Unusable pairs stay visible with `match: null` and a `not_comparable` reason. If no comparison can
reach a verdict, the notice states that instead of implying agreement.

If `data_provider` were `TRADINGVIEW`, `FINVIZ`, `YAHOO`, `SA`, `INVESTING` or
`BLOOMBERG`, the notice would say the data is **not corroborated** and an agent
must relay that. A `BLOOMBERG` label is worth one extra check:
its equity and index quotes are exchange-delayed, so `exchange_delay` and `print_time` travel with the
payload and decide whether the number can be called live.

## An instrument only some providers carry

```
stock_quote("XAUUSD")
```

```jsonc
{
  "data_provider": "ALL",
  "verification": "MULTI_SOURCE",
  "providers_answered": ["TRADINGVIEW", "BLOOMBERG"],
  "notice": "Every provider asked answered (TradingView and Bloomberg). ...",
  "data": { "price": 4042.04, ... },
  "comparisons": [
    { "field": "price", "match": true,
      "values": { "TRADINGVIEW": 4042.04, "BLOOMBERG": 4041.87 }, "diff_pct": 0.0042 }
  ],
  "resolutions": {
    "TRADINGVIEW": { "symbol": "OANDA:XAUUSD", "method": "alias" },
    "FINVIZ": { "symbol": null, "note": "Finviz carries US equities/ETFs only" },
    "YAHOO": { "symbol": null, "note": "Yahoo Finance has no spot gold pair; its nearest series is COMEX gold futures (GC=F), a different instrument, not substituted." },
    "SA": { "symbol": null, "note": "StockAnalysis's quote API carries US equities and ETFs only" },
    "BLOOMBERG": { "symbol": "XAUUSD:CUR", "method": "alias" }
  },
  "errors": []
}
```

Gold is a good demonstration of the rules: some providers do not carry spot gold, and `errors` stays
empty because none of them *failed*. Yahoo's note refuses to substitute a futures contract for a spot
pair: a different instrument at a different price is not the same quote. The two that do carry it,
TradingView and Bloomberg, are `ALL` with both readings in `comparisons`. If Bloomberg's page is
blocked or times out, the same call degrades to `TRADINGVIEW` / `SINGLE_SOURCE` and the notice says
the value is not corroborated.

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
