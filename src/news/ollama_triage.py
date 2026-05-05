"""Fast local Ollama-based triage for news headlines.

Batch-processes raw headlines to extract NSE symbols and classify relevance
before the expensive Gemini/Groq deep pass. Falls back to enhanced regex
matching when Ollama is unavailable.
"""

from __future__ import annotations

import json
import logging
import re
import time
from functools import lru_cache
from typing import TYPE_CHECKING, Any, Literal

import httpx
from pydantic import BaseModel

if TYPE_CHECKING:
    from src.news.pipeline import RawHeadline

from src.config import settings

LOGGER = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# NSE Symbol -> Company name aliases
# ---------------------------------------------------------------------------

NSE_COMPANY_NAMES: dict[str, tuple[str, ...]] = {
    "RELIANCE": ("Reliance", "Reliance Industries", "RIL"),
    "HDFCBANK": ("HDFC Bank",),
    "TCS": ("Tata Consultancy", "Tata Consultancy Services"),
    "INFY": ("Infosys",),
    "ICICIBANK": ("ICICI Bank", "ICICI"),
    "SBIN": ("SBI", "State Bank of India", "State Bank"),
    "ADANIENT": ("Adani Enterprises",),
    "ADANIPORTS": ("Adani Ports", "Adani Ports & SEZ"),
    "APOLLOHOSP": ("Apollo Hospitals", "Apollo Hospital"),
    "ASIANPAINT": ("Asian Paints",),
    "AXISBANK": ("Axis Bank",),
    "BAJAJ-AUTO": ("Bajaj Auto",),
    "BAJAJFINSV": ("Bajaj Finserv",),
    "BAJFINANCE": ("Bajaj Finance",),
    "BEL": ("Bharat Electronics",),
    "BHARTIARTL": ("Bharti Airtel", "Airtel"),
    "BPCL": ("Bharat Petroleum", "BPCL"),
    "BRITANNIA": ("Britannia", "Britannia Industries"),
    "CIPLA": ("Cipla",),
    "COALINDIA": ("Coal India", "CIL"),
    "DRREDDY": ("Dr Reddy", "Dr. Reddy's", "Dr Reddy's Laboratories"),
    "EICHERMOT": ("Eicher Motors", "Royal Enfield"),
    "GRASIM": ("Grasim", "Grasim Industries"),
    "HCLTECH": ("HCL Tech", "HCL Technologies"),
    "HDFCLIFE": ("HDFC Life",),
    "HEROMOTOCO": ("Hero MotoCorp", "Hero"),
    "HINDALCO": ("Hindalco", "Hindalco Industries"),
    "HINDUNILVR": ("Hindustan Unilever", "HUL"),
    "INDUSINDBK": ("IndusInd Bank",),
    "ITC": ("ITC Limited",),
    "JSWSTEEL": ("JSW Steel",),
    "KOTAKBANK": ("Kotak Mahindra Bank", "Kotak Bank"),
    "LT": ("L&T", "Larsen & Toubro", "Larsen and Toubro"),
    "LTIM": ("LTIMindtree", "LTI Mindtree"),
    "M&M": ("Mahindra & Mahindra", "Mahindra and Mahindra"),
    "MARUTI": ("Maruti Suzuki",),
    "MAXHEALTH": ("Max Healthcare", "Max Health"),
    "NESTLEIND": ("Nestle India",),
    "NTPC": ("NTPC Limited",),
    "ONGC": ("Oil and Natural Gas", "ONGC"),
    "POWERGRID": ("Power Grid", "Power Grid Corporation"),
    "SBILIFE": ("SBI Life",),
    "SHRIRAMFIN": ("Shriram Finance",),
    "SUNPHARMA": ("Sun Pharma", "Sun Pharmaceutical"),
    "TATACONSUM": ("Tata Consumer", "Tata Consumer Products"),
    "TATAMOTORS": ("Tata Motors",),
    "TATASTEEL": ("Tata Steel",),
    "TECHM": ("Tech Mahindra",),
    "TITAN": ("Titan Company",),
    "ULTRACEMCO": ("UltraTech Cement", "UltraTech"),
}

# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------


class TriageResult(BaseModel):
    headline_id: str
    symbols: list[str]
    relevance: Literal["actionable", "contextual", "irrelevant"]
    sentiment: Literal["bullish", "bearish", "neutral", "mixed"]


class _OllamaTriageItem(BaseModel):
    """Schema sent to Ollama for structured output."""

    index: int
    symbols: list[str]
    relevance: Literal["actionable", "contextual", "irrelevant"]
    sentiment: Literal["bullish", "bearish", "neutral", "mixed"]


class _OllamaTriageBatch(BaseModel):
    items: list[_OllamaTriageItem]


# ---------------------------------------------------------------------------
# Ollama availability check
# ---------------------------------------------------------------------------

_ollama_available_cache: tuple[float, bool] | None = None
_CACHE_TTL = 60.0


async def is_ollama_available() -> bool:
    global _ollama_available_cache
    now = time.monotonic()
    if _ollama_available_cache is not None:
        cached_at, cached_result = _ollama_available_cache
        if now - cached_at < _CACHE_TTL:
            return cached_result

    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get(f"{settings.OLLAMA_BASE_URL}/api/tags")
            available = resp.status_code == 200
    except Exception:
        available = False

    _ollama_available_cache = (now, available)
    if not available:
        LOGGER.warning("Ollama not available at %s — falling back to regex triage", settings.OLLAMA_BASE_URL)
    return available


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------

def _build_symbol_reference(watchlist: list[str]) -> str:
    lines: list[str] = []
    for symbol in watchlist:
        aliases = NSE_COMPANY_NAMES.get(symbol, ())
        if aliases:
            lines.append(f"  {symbol}: {', '.join(aliases)}")
        else:
            lines.append(f"  {symbol}")
    return "\n".join(lines)


def _build_system_prompt(watchlist: list[str]) -> str:
    ref = _build_symbol_reference(watchlist)
    return (
        "You are a financial news triage system for the Indian stock market (NSE/BSE).\n"
        "For each headline, identify which NSE ticker symbols are mentioned and classify relevance.\n\n"
        "NSE SYMBOL REFERENCE (Symbol: Company Names):\n"
        f"{ref}\n\n"
        "RULES:\n"
        "1. Only output symbols from the reference list above.\n"
        "2. Match company names, abbreviations, and common aliases to their NSE symbol.\n"
        "3. relevance: 'actionable' = directly affects stock price (earnings, deals, regulatory).\n"
        "   'contextual' = mentions the company but not a trading catalyst.\n"
        "   'irrelevant' = no tracked company mentioned or not financial news.\n"
        "4. sentiment: 'bullish', 'bearish', 'neutral', or 'mixed'.\n"
        "5. A headline can mention multiple symbols.\n"
        "6. Output a JSON object: {\"items\": [{\"index\": 0, \"symbols\": [\"SYMBOL\"], "
        "\"relevance\": \"actionable\", \"sentiment\": \"bullish\"}]}.\n"
        "7. 'index' matches the [N] number of the headline.\n"
    )


def _build_user_message(headlines: list["RawHeadline"]) -> str:
    parts: list[str] = []
    for i, h in enumerate(headlines):
        body_snippet = (h.body or "")[:150].strip()
        entry = f"[{i}] {h.title}"
        if body_snippet:
            entry += f"\n    {body_snippet}"
        parts.append(entry)
    return "Extract symbols from these headlines:\n\n" + "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Ollama API call
# ---------------------------------------------------------------------------

def _strip_code_fences(text: str) -> str:
    """Strip markdown code fences from LLM output."""
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        # Remove first line (```json) and last line (```)
        if len(lines) >= 2:
            end = len(lines) - 1
            if lines[end].strip() == "```":
                stripped = "\n".join(lines[1:end])
            else:
                stripped = "\n".join(lines[1:])
    return stripped.strip()


async def _call_ollama(messages: list[dict[str, str]]) -> dict[str, Any]:
    timeout = httpx.Timeout(settings.OLLAMA_TRIAGE_TIMEOUT_SECONDS, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(
            f"{settings.OLLAMA_BASE_URL}/api/chat",
            json={
                "model": settings.OLLAMA_TRIAGE_MODEL,
                "messages": messages,
                "format": "json",
                "stream": False,
                "think": False,
                "options": {"temperature": 0.0, "num_predict": 4096},
            },
        )
        resp.raise_for_status()
        return resp.json()


# ---------------------------------------------------------------------------
# Batch triage (Ollama)
# ---------------------------------------------------------------------------

async def batch_triage(
    headlines: list["RawHeadline"],
    watchlist: list[str],
) -> list[TriageResult]:
    if not headlines:
        return []

    if not settings.OLLAMA_TRIAGE_ENABLED:
        LOGGER.info("Ollama triage disabled, using fallback")
        return fallback_triage(headlines, watchlist)

    if not await is_ollama_available():
        return fallback_triage(headlines, watchlist)

    watchlist_set = {s.upper() for s in watchlist}
    batch_size = settings.OLLAMA_TRIAGE_BATCH_SIZE
    all_results: list[TriageResult] = []

    for batch_start in range(0, len(headlines), batch_size):
        batch = headlines[batch_start : batch_start + batch_size]
        try:
            results = await _triage_batch(batch, watchlist, watchlist_set)
            all_results.extend(results)
        except Exception:
            LOGGER.exception("Ollama triage failed for batch at offset %d, falling back to regex", batch_start)
            all_results.extend(fallback_triage(batch, watchlist))

    return all_results


async def _triage_batch(
    batch: list["RawHeadline"],
    watchlist: list[str],
    watchlist_set: set[str],
) -> list[TriageResult]:
    messages = [
        {"role": "system", "content": _build_system_prompt(watchlist)},
        {"role": "user", "content": _build_user_message(batch)},
    ]

    started = time.perf_counter()
    response = await _call_ollama(messages)
    elapsed_ms = (time.perf_counter() - started) * 1000
    LOGGER.info(
        "Ollama triage batch of %d headlines in %.0fms (%.0fms/headline)",
        len(batch),
        elapsed_ms,
        elapsed_ms / len(batch),
    )

    content = _strip_code_fences(response.get("message", {}).get("content", ""))
    if not content:
        raise ValueError("Ollama returned empty content")

    raw = json.loads(content)

    # Accept either {"items": [...]} or a bare list [...]
    items_raw: list[dict[str, Any]] = []
    if isinstance(raw, dict) and "items" in raw:
        items_raw = raw["items"]
    elif isinstance(raw, list):
        items_raw = raw
    else:
        raise ValueError(f"Unexpected response shape: {type(raw)}")

    # Build index -> result map
    result_map: dict[int, _OllamaTriageItem] = {}
    for item_dict in items_raw:
        try:
            item = _OllamaTriageItem.model_validate(item_dict)
            result_map[item.index] = item
        except Exception:
            LOGGER.debug("Skipping malformed triage item: %s", item_dict)

    results: list[TriageResult] = []
    for i, headline in enumerate(batch):
        item = result_map.get(i)
        if item is not None:
            # Post-filter: only keep symbols that are in the watchlist
            valid_symbols = [s.upper() for s in item.symbols if s.upper() in watchlist_set]
            results.append(
                TriageResult(
                    headline_id=headline.id,
                    symbols=valid_symbols,
                    relevance=item.relevance if valid_symbols or item.relevance == "irrelevant" else "irrelevant",
                    sentiment=item.sentiment,
                )
            )
        else:
            # Ollama didn't return a result for this headline — fallback
            fb = _fallback_single(headline, watchlist, watchlist_set)
            results.append(fb)

    return results


# ---------------------------------------------------------------------------
# Enhanced regex fallback
# ---------------------------------------------------------------------------

def fallback_triage(
    headlines: list["RawHeadline"],
    watchlist: list[str],
) -> list[TriageResult]:
    watchlist_set = {s.upper() for s in watchlist}
    return [_fallback_single(h, watchlist, watchlist_set) for h in headlines]


def _fallback_single(
    headline: "RawHeadline",
    watchlist: list[str],
    watchlist_set: set[str],
) -> TriageResult:
    text = f"{headline.title} {headline.body or ''}"
    matched = _enhanced_match_symbols(text, watchlist)

    # Basic sentiment from keywords
    lowered = text.lower()
    bullish_kw = ("beats", "surges", "gains", "upgrade", "wins", "approval", "profit jumps", "rises", "rallies")
    bearish_kw = ("falls", "misses", "downgrade", "probe", "penalty", "loss widens", "warns", "drops", "slumps")
    has_bull = any(kw in lowered for kw in bullish_kw)
    has_bear = any(kw in lowered for kw in bearish_kw)
    if has_bull and has_bear:
        sentiment: Literal["bullish", "bearish", "neutral", "mixed"] = "mixed"
    elif has_bull:
        sentiment = "bullish"
    elif has_bear:
        sentiment = "bearish"
    else:
        sentiment = "neutral"

    if matched:
        relevance: Literal["actionable", "contextual", "irrelevant"] = "actionable"
    else:
        relevance = "irrelevant"

    return TriageResult(
        headline_id=headline.id,
        symbols=matched,
        relevance=relevance,
        sentiment=sentiment,
    )


def _enhanced_match_symbols(text: str, watchlist: list[str]) -> list[str]:
    """Match symbols using NSE_COMPANY_NAMES aliases (50 entries vs the old 2)."""
    matches: list[str] = []
    seen: set[str] = set()
    for symbol in watchlist:
        normalized = symbol.upper()
        if normalized in seen:
            continue
        if any(pat.search(text) for pat in _symbol_patterns(normalized)):
            matches.append(normalized)
            seen.add(normalized)
    return matches


@lru_cache(maxsize=None)
def _symbol_patterns(symbol: str) -> tuple[re.Pattern[str], ...]:
    variants = (symbol, *NSE_COMPANY_NAMES.get(symbol, ()))
    return tuple(re.compile(_variant_regex(v)) for v in variants)


def _variant_regex(variant: str) -> str:
    escaped_parts = [re.escape(part) for part in variant.strip().split()]
    body = r"\s+".join(escaped_parts)
    return rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])"
