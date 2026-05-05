from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Sequence

import pandas as pd

from src.data.providers.base import (
    CandleProvider,
    FundamentalsPayload,
    FundamentalsProvider,
    ProviderUnavailable,
    QuotePayload,
    QuoteProvider,
)

LOGGER = logging.getLogger(__name__)


class CompositeQuoteProvider(QuoteProvider):
    """Try providers in order; enrich live ticks with snapshot context.

    The primary provider is typically an `UpstoxWsQuoteProvider` that returns
    only `last_price` (and timestamp/volume). To populate `previous_close`,
    `day_high`, `day_low`, and derived day-change fields, we overlay the
    result from `enricher` (usually yfinance with aggressive caching) but
    keep the primary `last_price` / `source` so the dashboard surfaces WS
    freshness to the user.
    """

    name = "composite"

    def __init__(
        self,
        primary: QuoteProvider,
        fallbacks: Sequence[QuoteProvider] = (),
        enricher: QuoteProvider | None = None,
    ) -> None:
        self._primary = primary
        self._fallbacks: tuple[QuoteProvider, ...] = tuple(fallbacks)
        self._enricher = enricher

    async def get_quote(self, symbol: str) -> QuotePayload | None:
        primary_quote: QuotePayload | None = None
        try:
            primary_quote = await self._primary.get_quote(symbol)
        except Exception as error:
            LOGGER.debug("Primary quote provider %s failed for %s: %s", self._primary.name, symbol, error)

        if primary_quote is not None and primary_quote.get("last_price") is not None:
            enriched = primary_quote
            if self._enricher is not None and (
                enriched.get("previous_close") is None
                or enriched.get("day_high") is None
                or enriched.get("day_low") is None
            ):
                try:
                    context = await self._enricher.get_quote(symbol)
                except Exception as error:
                    LOGGER.debug("Quote enricher %s failed for %s: %s", self._enricher.name, symbol, error)
                    context = None
                if context is not None:
                    enriched = _merge_quote_context(enriched, context)
            return enriched

        for fallback in self._fallbacks:
            try:
                quote = await fallback.get_quote(symbol)
            except Exception as error:
                LOGGER.debug("Fallback quote provider %s failed for %s: %s", fallback.name, symbol, error)
                continue
            if quote is not None:
                return quote
        return None


class CompositeCandleProvider(CandleProvider):
    name = "composite"

    def __init__(self, providers: Sequence[CandleProvider]) -> None:
        if not providers:
            raise ValueError("CompositeCandleProvider requires at least one provider.")
        self._providers: tuple[CandleProvider, ...] = tuple(providers)

    def get_candles(
        self,
        symbol: str,
        interval: str,
        from_ts: datetime | date,
        to_ts: datetime | date,
    ) -> pd.DataFrame:
        last_error: Exception | None = None
        for provider in self._providers:
            try:
                frame = provider.get_candles(symbol, interval, from_ts, to_ts)
            except ProviderUnavailable as error:
                last_error = error
                LOGGER.info("Candle provider %s unavailable for %s: %s", provider.name, symbol, error)
                continue
            except Exception as error:
                last_error = error
                LOGGER.warning("Candle provider %s raised for %s: %s", provider.name, symbol, error)
                continue
            if frame is not None and not frame.empty:
                return frame
        if last_error is not None:
            raise ProviderUnavailable(f"All candle providers failed for {symbol}") from last_error
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume", "open_interest"])


class CompositeFundamentalsProvider(FundamentalsProvider):
    name = "composite"

    def __init__(self, providers: Sequence[FundamentalsProvider]) -> None:
        if not providers:
            raise ValueError("CompositeFundamentalsProvider requires at least one provider.")
        self._providers: tuple[FundamentalsProvider, ...] = tuple(providers)

    def get_fundamentals(self, symbol: str) -> FundamentalsPayload:
        last_error: Exception | None = None
        for provider in self._providers:
            try:
                return provider.get_fundamentals(symbol)
            except ProviderUnavailable as error:
                last_error = error
                continue
            except Exception as error:
                last_error = error
                LOGGER.warning("Fundamentals provider %s raised for %s: %s", provider.name, symbol, error)
                continue
        raise ProviderUnavailable(f"All fundamentals providers failed for {symbol}") from last_error


def _merge_quote_context(primary: QuotePayload, context: QuotePayload) -> QuotePayload:
    merged: QuotePayload = {**primary}
    for field in ("previous_close", "day_high", "day_low"):
        if merged.get(field) is None and context.get(field) is not None:
            merged[field] = context[field]  # type: ignore[literal-required]
    last_price = merged.get("last_price")
    previous_close = merged.get("previous_close")
    if last_price is not None and previous_close:
        merged["day_change"] = round(float(last_price) - float(previous_close), 4)
        merged["day_change_pct"] = round(
            ((float(last_price) - float(previous_close)) / float(previous_close)) * 100, 4
        )
    return merged
