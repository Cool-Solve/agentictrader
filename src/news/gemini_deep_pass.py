from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field, ValidationError

from src.config import settings
from src.llm.clients import get_gemini_pro, get_groq
from src.news.finbert_filter import match_watchlist_symbols

if TYPE_CHECKING:
    from src.news.pipeline import NewsBrief, RawHeadline

LOGGER = logging.getLogger(__name__)


class DeepPassTrace(BaseModel):
    provider: str
    model: str
    status: str
    latency_ms: float | None = None
    prompt: str
    raw_text: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


def _headline_prompt(headline: "RawHeadline") -> str:
    return (
        "Return strict JSON matching the NewsBrief schema.\n"
        "Fields: headline_id, tickers, event_type, direction, magnitude, "
        "time_sensitivity, rationale, counter_considerations, generated_at.\n"
        "Allowed event_type: earnings, guidance, mna, regulatory, macro, "
        "management_change, product, legal, other.\n"
        "Allowed direction: bullish, bearish, mixed, neutral.\n"
        "Allowed time_sensitivity: immediate, intraday, multi_day, slow.\n"
        "Magnitude must be an integer from 1 to 5.\n\n"
        f"Headline ID: {headline.id}\n"
        f"Source: {headline.source}\n"
        f"Title: {headline.title}\n"
        f"Body: {headline.body or ''}\n"
    )


def _strip_code_fences(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 2:
            stripped = "\n".join(lines[1:-1])
    return stripped.strip()


def _extract_response_text(response: Any) -> str:
    if getattr(response, "text", None):
        return str(response.text)
    candidates = getattr(response, "candidates", None) or []
    parts: list[str] = []
    for candidate in candidates:
        content = getattr(candidate, "content", None)
        for part in getattr(content, "parts", []) or []:
            text = getattr(part, "text", None)
            if text:
                parts.append(text)
    return "\n".join(parts).strip()


def _heuristic_payload(headline: "RawHeadline") -> dict[str, Any]:
    text = f"{headline.title} {headline.body or ''}".upper()
    tickers = match_watchlist_symbols(f"{headline.title} {headline.body or ''}", settings.watchlist_symbols)
    direction = "bearish" if any(word in text for word in ("PROBE", "PENALTY", "FALL", "MISS")) else "bullish"
    event_type = "earnings" if any(word in text for word in ("RESULT", "EARNINGS", "PROFIT")) else "other"
    return {
        "headline_id": headline.id,
        "tickers": tickers,
        "event_type": event_type,
        "direction": direction if tickers else "neutral",
        "magnitude": 3 if tickers else 1,
        "time_sensitivity": "intraday" if tickers else "slow",
        "rationale": f"Structured fallback summary for headline: {headline.title}",
        "counter_considerations": "Generated without model credentials; confirm with live LLMs before trading.",
        "generated_at": datetime.now(UTC).isoformat(),
    }


def _validate_payload(payload: dict[str, Any]) -> "NewsBrief":
    from src.news.pipeline import NewsBrief

    return NewsBrief.model_validate(payload)


def _normalize_generated_at(headline: "RawHeadline", brief: "NewsBrief") -> "NewsBrief":
    now = datetime.now(UTC)
    lower_bound = headline.fetched_at - timedelta(days=1)
    upper_bound = now + timedelta(minutes=5)
    if lower_bound <= brief.generated_at <= upper_bound:
        return brief
    return brief.model_copy(update={"generated_at": now})


async def _generate_with_gemini(prompt: str) -> str:
    response = await asyncio.to_thread(
        get_gemini_pro().models.generate_content,
        contents=prompt,
    )
    return _extract_response_text(response)


async def _generate_with_groq(prompt: str) -> str:
    response = await asyncio.to_thread(
        get_groq().chat.completions.create,
        messages=[
            {"role": "system", "content": "Return strict JSON only."},
            {"role": "user", "content": prompt},
        ],
        temperature=0.2,
        response_format={"type": "json_object"},
    )
    choice = response.choices[0]
    return choice.message.content or ""


def _fallback_worthy(error: Exception) -> bool:
    message = str(error).lower()
    return any(keyword in message for keyword in ("quota", "rate limit", "429", "configured"))


async def process(headline: "RawHeadline") -> "NewsBrief":
    brief, _ = await process_with_trace(headline)
    return brief


async def process_with_trace(headline: "RawHeadline") -> tuple["NewsBrief", DeepPassTrace]:
    prompt = _headline_prompt(headline)
    started_perf = time.perf_counter()
    try:
        gemini_text = await _generate_with_gemini(prompt)
        payload = json.loads(_strip_code_fences(gemini_text))
        brief = _normalize_generated_at(headline, _validate_payload(payload))
        return brief, DeepPassTrace(
            provider="gemini",
            model=settings.GEMINI_MODEL,
            status="accepted",
            latency_ms=round((time.perf_counter() - started_perf) * 1000, 6),
            prompt=prompt,
            raw_text=gemini_text,
            payload=payload,
        )
    except (json.JSONDecodeError, ValidationError, RuntimeError) as error:
        if not isinstance(error, (json.JSONDecodeError, ValidationError)) and not _fallback_worthy(error):
            raise
        LOGGER.warning("Gemini deep pass failed for %s, trying Groq fallback: %s", headline.id, error)

    fallback_started = time.perf_counter()
    try:
        groq_text = await _generate_with_groq(prompt)
        payload = json.loads(_strip_code_fences(groq_text))
        brief = _normalize_generated_at(headline, _validate_payload(payload))
        return brief, DeepPassTrace(
            provider="groq",
            model=settings.GROQ_MODEL,
            status="accepted",
            latency_ms=round((time.perf_counter() - fallback_started) * 1000, 6),
            prompt=prompt,
            raw_text=groq_text,
            payload=payload,
        )
    except Exception as error:  # pragma: no cover - only hit when both LLM routes fail live.
        LOGGER.warning("Groq fallback failed for %s, using heuristic brief: %s", headline.id, error)
        payload = _heuristic_payload(headline)
        brief = _normalize_generated_at(headline, _validate_payload(payload))
        return brief, DeepPassTrace(
            provider="heuristic",
            model="heuristic",
            status="accepted",
            latency_ms=round((time.perf_counter() - fallback_started) * 1000, 6),
            prompt=prompt,
            raw_text=None,
            payload=payload,
        )
