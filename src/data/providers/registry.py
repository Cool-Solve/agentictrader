from __future__ import annotations

from functools import lru_cache

from src.config import settings
from src.data.providers.base import (
    CandleProvider,
    FundamentalsProvider,
    QuoteProvider,
)
from src.data.providers.composite import (
    CompositeCandleProvider,
    CompositeFundamentalsProvider,
    CompositeQuoteProvider,
)
from src.data.providers.tick_cache import get_tick_cache
from src.data.providers.upstox_rest import UpstoxRestCandleProvider
from src.data.providers.upstox_ws import UpstoxWsQuoteProvider
from src.data.providers.yfinance_provider import (
    YFinanceCandleProvider,
    YFinanceFundamentalsProvider,
    YFinanceQuoteProvider,
)


def _build_composite_quote_provider() -> QuoteProvider:
    ws_provider = UpstoxWsQuoteProvider(
        cache=get_tick_cache(),
        max_age_seconds=settings.TICK_CACHE_MAX_AGE_SECONDS,
    )
    yf_provider = YFinanceQuoteProvider()
    return CompositeQuoteProvider(
        primary=ws_provider,
        fallbacks=(yf_provider,),
        enricher=yf_provider,
    )


def _build_composite_candle_provider() -> CandleProvider:
    return CompositeCandleProvider(
        providers=(YFinanceCandleProvider(), UpstoxRestCandleProvider()),
    )


def _build_composite_fundamentals_provider() -> FundamentalsProvider:
    return CompositeFundamentalsProvider(providers=(YFinanceFundamentalsProvider(),))


@lru_cache(maxsize=1)
def get_quote_provider() -> QuoteProvider:
    kind = (settings.DATA_PROVIDER_QUOTE or "composite").strip().lower()
    if kind == "composite":
        return _build_composite_quote_provider()
    if kind == "upstox_ws":
        return UpstoxWsQuoteProvider(
            cache=get_tick_cache(),
            max_age_seconds=settings.TICK_CACHE_MAX_AGE_SECONDS,
        )
    if kind == "yfinance":
        return YFinanceQuoteProvider()
    raise ValueError(f"Unsupported DATA_PROVIDER_QUOTE={kind!r}")


@lru_cache(maxsize=1)
def get_candle_provider() -> CandleProvider:
    kind = (settings.DATA_PROVIDER_CANDLES or "composite").strip().lower()
    if kind == "composite":
        return _build_composite_candle_provider()
    if kind == "yfinance":
        return YFinanceCandleProvider()
    if kind == "upstox_rest":
        return UpstoxRestCandleProvider()
    raise ValueError(f"Unsupported DATA_PROVIDER_CANDLES={kind!r}")


@lru_cache(maxsize=1)
def get_fundamentals_provider() -> FundamentalsProvider:
    kind = (settings.DATA_PROVIDER_FUNDAMENTALS or "composite").strip().lower()
    if kind == "composite":
        return _build_composite_fundamentals_provider()
    if kind == "yfinance":
        return YFinanceFundamentalsProvider()
    raise ValueError(f"Unsupported DATA_PROVIDER_FUNDAMENTALS={kind!r}")


def reset_registry_for_testing() -> None:
    get_quote_provider.cache_clear()
    get_candle_provider.cache_clear()
    get_fundamentals_provider.cache_clear()
