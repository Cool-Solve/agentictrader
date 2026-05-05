from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from src.config import settings
from src.llm.clients import get_groq
from src.news.gemini_deep_pass import (
    _headline_prompt,
    _normalize_generated_at,
    _strip_code_fences,
    _validate_payload,
)

if TYPE_CHECKING:
    from src.news.pipeline import NewsBrief, RawHeadline

LOGGER = logging.getLogger(__name__)


class GroqGateTrace(BaseModel):
    provider: str = "groq"
    model: str
    status: str
    latency_ms: float | None = None
    prompt: str
    raw_text: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


async def _generate(prompt: str) -> str:
    response = await asyncio.to_thread(
        get_groq().chat.completions.create,
        model=settings.GROQ_GATE_MODEL,
        messages=[
            {"role": "system", "content": "Return strict JSON only."},
            {"role": "user", "content": prompt},
        ],
        temperature=0.2,
        response_format={"type": "json_object"},
    )
    choice = response.choices[0]
    return choice.message.content or ""


async def process_with_trace(
    headline: "RawHeadline", *, article_text: str | None = None,
) -> tuple["NewsBrief", GroqGateTrace]:
    """Run Groq gate on a headline. Raises on any failure."""
    prompt = _headline_prompt(headline, article_text=article_text)
    started = time.perf_counter()

    raw_text = await _generate(prompt)
    payload = json.loads(_strip_code_fences(raw_text))
    brief = _normalize_generated_at(headline, _validate_payload(payload))

    return brief, GroqGateTrace(
        model=settings.GROQ_GATE_MODEL,
        status="accepted",
        latency_ms=round((time.perf_counter() - started) * 1000, 6),
        prompt=prompt,
        raw_text=raw_text,
        payload=payload,
    )
