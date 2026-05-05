from __future__ import annotations

import logging
import re
from functools import lru_cache
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from src.news.pipeline import RawHeadline

LOGGER = logging.getLogger(__name__)

try:  # pragma: no cover - dependency + model availability vary by environment.
    from transformers import pipeline as hf_pipeline
except Exception:  # pragma: no cover
    hf_pipeline = None

_CLASSIFIER = None
try:
    from src.news.ollama_triage import NSE_COMPANY_NAMES as _SYMBOL_ALIASES
except ImportError:
    _SYMBOL_ALIASES: dict[str, tuple[str, ...]] = {
        "LT": ("L&T", "Larsen & Toubro", "Larsen and Toubro"),
        "RELIANCE": ("Reliance", "Reliance Industries", "Reliance Industries Ltd", "Reliance Industries Limited"),
    }


class MaterialityDecision(BaseModel):
    label: Literal["pos", "neg", "neu"]
    signed_score: float
    mentions_watchlist: bool
    matched_symbols: list[str] = Field(default_factory=list)
    accepted: bool
    classifier: str


def _load_classifier():
    global _CLASSIFIER
    if _CLASSIFIER is not None:
        return _CLASSIFIER
    if hf_pipeline is None:
        return None
    try:
        _CLASSIFIER = hf_pipeline("sentiment-analysis", model="ProsusAI/finbert", tokenizer="ProsusAI/finbert")
    except Exception as error:  # pragma: no cover
        LOGGER.warning("FinBERT model unavailable, using heuristic fallback: %s", error)
        _CLASSIFIER = None
    return _CLASSIFIER


def classify(headline: "RawHeadline") -> tuple[Literal["pos", "neg", "neu"], float]:
    text = f"{headline.title}. {headline.body or ''}".strip()
    classifier = _load_classifier()
    if classifier is not None:
        result = classifier(text[:512])[0]
        label = str(result.get("label", "neutral")).lower()
        score = float(result.get("score", 0.0))
        if "positive" in label:
            return "pos", score
        if "negative" in label:
            return "neg", -score
        return "neu", 0.0

    lowered = text.lower()
    positive_keywords = ("beats", "surges", "gains", "upgrade", "wins", "approval", "profit jumps")
    negative_keywords = ("falls", "misses", "downgrade", "probe", "penalty", "loss widens", "warns")
    if any(keyword in lowered for keyword in positive_keywords):
        return "pos", 0.8
    if any(keyword in lowered for keyword in negative_keywords):
        return "neg", -0.8
    return "neu", 0.0


def classifier_name() -> str:
    return "ProsusAI/finbert" if _load_classifier() is not None else "heuristic"


def match_watchlist_symbols(text: str, watchlist: list[str]) -> list[str]:
    matches: list[str] = []
    seen: set[str] = set()
    for symbol in watchlist:
        normalized_symbol = symbol.upper()
        if normalized_symbol in seen:
            continue
        if any(pattern.search(text) for pattern in _symbol_patterns(normalized_symbol)):
            matches.append(normalized_symbol)
            seen.add(normalized_symbol)
    return matches


@lru_cache(maxsize=None)
def _symbol_patterns(symbol: str) -> tuple[re.Pattern[str], ...]:
    variants = (symbol, *_SYMBOL_ALIASES.get(symbol, ()))
    return tuple(re.compile(_variant_regex(variant)) for variant in variants)


def _variant_regex(variant: str) -> str:
    escaped_parts = [re.escape(part) for part in variant.strip().split()]
    body = r"\s+".join(escaped_parts)
    return rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])"


def analyze(headline: "RawHeadline", watchlist: list[str]) -> MaterialityDecision:
    label, signed_score = classify(headline)
    text = f"{headline.title} {headline.body or ''}"
    matched_symbols = sorted(match_watchlist_symbols(text, watchlist))
    mentions_watchlist = bool(matched_symbols)
    accepted = mentions_watchlist
    return MaterialityDecision(
        label=label,
        signed_score=signed_score,
        mentions_watchlist=mentions_watchlist,
        matched_symbols=matched_symbols,
        accepted=accepted,
        classifier=classifier_name(),
    )


def is_material(headline: "RawHeadline", watchlist: list[str]) -> bool:
    return analyze(headline, watchlist).accepted
