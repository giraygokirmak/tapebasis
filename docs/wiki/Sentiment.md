# Sentiment

`market_sentiment` and the sentiment leg of `combined_analysis` have two backends, chosen at
runtime. The local Finviz path requires no API key; the licensed Marketaux path requires its token.

| Condition | Backend | `data_provider` |
| --- | --- | --- |
| `MARKETAUX_API_TOKEN` set and usable | Marketaux entity sentiment (licensed) | `MARKETAUX` |
| no token, or Marketaux rejected / quota exhausted / outage | Finviz headlines scored locally (VADER) | `FINVIZ` |
| neither available | labelled empty payload, `sentiment_score: null`, `sentiment_label: Unavailable` | `NONE` |

Both produce the same payload shape, so a caller never has to branch on which ran. The payload always
says which one did: `provider`, `scoring`, and the envelope's `data_provider`.

## Why the labels differ

The local path scores **Finviz headlines**. The numbers are Finviz's; only the scoring is ours.
Labelling that response `TRADINGVIEW` would claim a provenance the data does not have: the exact
mislabelling this server exists to prevent. So the local path is `FINVIZ`, and
`sources.FINVIZ` reads `"Finviz headlines scored locally (VADER)"`. The licensed path does not pass
through TradingView either: `sources.MARKETAUX` reads `"Direct Marketaux API entity sentiment"`, and
both its `data_provider` and sentiment-field source are `MARKETAUX`.

`data.news` is a sibling payload, not the score: it merges the latest-10
stories from Marketaux, Finviz and Yahoo, records per-story `providers`,
`provider_count` and `consensus`, and sorts newest-first. When Finviz
headlines themselves are unavailable `sentiment_score` becomes `null`,
`sentiment_label` becomes `Unavailable` on the local Finviz path and `data_provider` becomes `NONE`.
The news block still carries whichever feeds actually answered.

Sentiment is single-source by nature. There is nothing to cross-check a sentiment score against, and
inventing a second opinion would not make it corroborated. The label names whichever feed supplied
the headlines, and that is the honest maximum for this capability. Bloomberg and StockAnalysis are
not candidates here: neither publishes a comparable headline sentiment feed. Their quote pages do join
the cross-check in `stock_quote` / `stock_prices`, but sentiment is a different capability with
nothing to compare against.

## Local scoring

[`sentiment.py`](https://github.com/giraygokirmak/tapebasis/blob/main/src/tapebasis/sentiment.py) is VADER (MIT; ships its own lexicon,
no download, no network) with a financial overlay.

Plain VADER is tuned for social-media text and scores financial headlines as neutral more often than
it should:

| Headline | Plain VADER | With overlay |
| --- | --- | --- |
| `Apple beats estimates, raises guidance, shares surge` | `0.00` (neutral) | `+0.88` |
| `Analysts downgrade Apple on iPhone demand concerns` | neutral | `-0.57` |
| `Apple stock drops on weak margin forecast` | `-0.44` | `-0.66` |
| `Apple announces $100B buyback, dividend raised 4%` | neutral | `+0.64` |
| `Apple: 3 Key Takeaways for Long-Term Investors` | `0.00` | `0.00` |

The overlay adds ~150 domain terms at explicit valences (`beat`, `miss`, `upgrade`, `downgrade`,
`plunge`, `buyback`, `dilution`, `recall`, `layoffs`, …). Valences are floats on VADER's -4…+4 scale:
VADER adds them arithmetically, so a string valence raises `TypeError` at scoring time.

Scoring is **deterministic**: the same headlines always produce the same number. It is a summary of
headline tone, not a prediction and not a trading signal.

### What is aggregated

```
sentiment_score      mean compound score of the scored headlines, in [-1, 1]
sentiment_label      Strongly Bullish > 0.2 > Bullish > 0.05 > Neutral
                     > -0.05 > Bearish > -0.2 > Strongly Bearish
posts_analyzed       how many headlines produced a score
bullish/bearish/neutral_count   buckets; they always sum to posts_analyzed
top_posts            up to 5 headlines ranked by |score|, not by arrival order
scoring              {method, engine, runs, note}
```

`top_posts` is ranked by conviction so the samples shown are the ones that actually moved the
average.

### Neutral is a finding; unavailable is not

| Value | Meaning |
| --- | --- |
| `sentiment_score: 0.0`, `label: "Neutral"` | The headlines were scored and the tone is balanced |
| `sentiment_score: null`, `label: "Unavailable"` | There was nothing to score |

These are never conflated. Reporting `0.0` for a failed fetch would dress a data gap up as a finding:
a reader would conclude "the news is balanced" when the truth is "we could not look".

When the Marketaux path is skipped, the reason is preserved in `licensed_path_unavailable` so the gap
is diagnosable without being an error (falling back is normal when no token is configured).

## Marketaux (optional, licensed)

Setting `MARKETAUX_API_TOKEN` upgrades both news and sentiment:

- `stock_news` gains another feed: licensed article text, publishers and real URLs.
- `market_sentiment` uses Marketaux's own entity sentiment scores instead of local scoring.

Free plan: 100 requests/day, 3 articles per request. The service enforces a hard daily budget
(`MARKETAUX_DAILY_BUDGET`, default **90**, a safety margin under 100) and a 4-hour TTL cache, and
serves stale cache before it serves nothing.

Within one sentiment backend, Marketaux articles and their entity sentiment
come from one licensed call. A news-bearing tool now also asks Finviz and
Yahoo independently for its merged news block, so total request cost covers
every attempted leg rather than only sentiment.

The merged `stock_news` feed aggregates headlines from Marketaux, Finviz and
Yahoo, deduplicates across providers and fills the latest-10 window with
whatever real stories exist. With no Marketaux token only Finviz and Yahoo
contribute. With a token, the free plan's cap of three Marketaux articles means
that feed alone usually cannot supply ten; Finviz and Yahoo still contribute
their real articles, and a shortfall is reported rather than padded. A missing token returns a
`NOT_CONFIGURED` error attributed to `MARKETAUX`, not `NO_DATA` misattributed to TradingView; an

unidentifiable symbol returns `INVALID_TICKER`. Neither request failure creates a health-monitor claim.
Local
scoring over Finviz headlines has no Marketaux cap.

Direct Marketaux uses synchronous `urllib.request` with its own four-hour cache, stale-on-failure
policy and daily budget. It is not a `ProviderLimiter` caller: its daily quota is the binding
constraint rather than the price providers' shared pacing and cooldown discipline.

## Environment

| Variable | Default | Purpose |
| --- | --- | --- |
| `MARKETAUX_API_TOKEN` | - | Optional. Enables licensed news + entity sentiment |
| `MARKETAUX_DAILY_BUDGET` | `90` | Request cap per day |

No variable is required for local scoring.

## Related

- [Tools Reference](Tools-Reference): `market_sentiment` in context
- [Response Contract](Response-Contract): `data_provider` semantics
