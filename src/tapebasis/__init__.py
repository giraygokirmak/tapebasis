"""tapebasis: one MCP server, multiple market-data providers, cross-verified.

The server fans every overlapping request out to every active provider that
can serve it (Finviz, Yahoo Finance, StockAnalysis, Investing.com and Bloomberg),
compares the answers, and labels each response with exactly one
:data:`data_provider` value:

``ALL``
    Every provider that was asked answered. This is a statement about
    *coverage*, not about agreement: agreement is reported separately in
    ``comparisons`` and summarised in ``notice``.
``FINVIZ`` / ``YAHOO`` / ``SA`` / ``INVESTING`` / ``BLOOMBERG`` /
``MARKETAUX`` / ``COINGECKO``
    Only that provider produced data. Served, but explicitly single-source.
    Bloomberg's quote pages are exchange-delayed, so its payload carries the
    delay and a print time derived from the intraday series. StockAnalysis
    covers US equities and ETFs only, and serves the same consolidated tape
    Yahoo does, so that pair is weak corroboration. Direct Marketaux and
    CoinGecko results keep their own identities, never a retired provider's.
``EQUIBLES``
    Separate, authenticated Equibles datasets. These are single-source and
    are never merged into the market comparison above.
``NONE``
    No provider produced data. Retired TradingView compatibility handlers report
    their explicit NOT_ATTEMPTED status locally without requesting a provider.

Each provider is fetched natively and independently: a leg that quietly proxied
another provider would be worthless as a cross-check. Symbols are resolved per
provider dynamically, and every provider call is paced by a shared rate limiter.

See :mod:`tapebasis.reconcile` for the fan-out/comparison engine,
:mod:`tapebasis.ratelimit` for pacing, and :mod:`tapebasis.health` for the
upstream schema-drift monitor.
"""

__version__ = "1.2.2"

__all__ = ["__version__"]
