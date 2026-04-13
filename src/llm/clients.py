from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

import httpx
from anthropic import Anthropic
from google import genai
from groq import Groq

from src.config import settings

_TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}


@dataclass
class UsageCounter:
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0

    def record(self, input_tokens: int = 0, output_tokens: int = 0, total_tokens: int | None = None) -> None:
        self.requests += 1
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.total_tokens += total_tokens if total_tokens is not None else input_tokens + output_tokens

    def snapshot(self) -> dict[str, int]:
        return {
            "requests": self.requests,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
        }


def _extract_status_code(error: Exception) -> int | None:
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code
    for attribute in ("status_code", "code"):
        value = getattr(error, attribute, None)
        if isinstance(value, int):
            return value
    response = getattr(error, "response", None)
    if response is not None and hasattr(response, "status_code"):
        return response.status_code
    return None


def _run_with_retry(callable_: Callable[[], Any], *, label: str, attempts: int = 4) -> Any:
    delay = 1.0
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return callable_()
        except Exception as error:  # pragma: no cover - vendor SDK exceptions are integration-specific.
            last_error = error
            status_code = _extract_status_code(error)
            if status_code not in _TRANSIENT_STATUS_CODES or attempt == attempts:
                raise
            time.sleep(delay)
            delay *= 2
    if last_error is not None:
        raise last_error
    raise RuntimeError(f"{label} failed without raising an exception.")


def _require_key(name: str, value: str) -> None:
    if not value:
        raise RuntimeError(f"{name} is not configured.")


class _LazyAnthropicMessages:
    def __init__(self, service: "_LazyAnthropicService") -> None:
        self._service = service

    def create(self, **kwargs: Any) -> Any:
        payload = dict(kwargs)
        payload.setdefault("model", settings.llm_model)
        response = _run_with_retry(
            lambda: self._service.client.messages.create(**payload),
            label=f"{settings.llm_provider}.messages.create",
        )
        usage = getattr(response, "usage", None)
        self._service.usage_counter.record(
            input_tokens=getattr(usage, "input_tokens", 0) or 0,
            output_tokens=getattr(usage, "output_tokens", 0) or 0,
        )
        return response


class _LazyAnthropicService:
    def __init__(self) -> None:
        self.usage_counter = UsageCounter()
        self.messages = _LazyAnthropicMessages(self)
        self._client: Anthropic | None = None

    @property
    def client(self) -> Anthropic:
        if self._client is None:
            _require_key(settings.llm_api_key_name, settings.llm_api_key)
            client_kwargs: dict[str, Any] = {"api_key": settings.llm_api_key}
            if settings.llm_base_url:
                client_kwargs["base_url"] = settings.llm_base_url
            self._client = Anthropic(**client_kwargs)
        return self._client


class _LazyGeminiModels:
    def __init__(self, service: "_LazyGeminiService") -> None:
        self._service = service

    def generate_content(self, **kwargs: Any) -> Any:
        payload = dict(kwargs)
        payload.setdefault("model", settings.GEMINI_MODEL)
        response = _run_with_retry(
            lambda: self._service.client.models.generate_content(**payload),
            label="gemini.generate_content",
        )
        usage = getattr(response, "usage_metadata", None)
        self._service.usage_counter.record(
            input_tokens=getattr(usage, "prompt_token_count", 0) or 0,
            output_tokens=getattr(usage, "candidates_token_count", 0) or 0,
            total_tokens=getattr(usage, "total_token_count", None),
        )
        return response

    def embed_content(self, **kwargs: Any) -> Any:
        payload = dict(kwargs)
        payload.setdefault("model", settings.GEMINI_EMBED_MODEL)
        response = _run_with_retry(
            lambda: self._service.client.models.embed_content(**payload),
            label="gemini.embed_content",
        )
        usage = getattr(response, "usage_metadata", None)
        self._service.usage_counter.record(
            input_tokens=getattr(usage, "prompt_token_count", 0) or 0,
            output_tokens=0,
            total_tokens=getattr(usage, "total_token_count", None),
        )
        return response


class _LazyGeminiService:
    def __init__(self) -> None:
        self.usage_counter = UsageCounter()
        self.models = _LazyGeminiModels(self)
        self._client: genai.Client | None = None

    @property
    def client(self) -> genai.Client:
        if self._client is None:
            _require_key("GOOGLE_API_KEY", settings.GOOGLE_API_KEY)
            self._client = genai.Client(api_key=settings.GOOGLE_API_KEY)
        return self._client


class _LazyGroqCompletions:
    def __init__(self, service: "_LazyGroqService") -> None:
        self._service = service

    def create(self, **kwargs: Any) -> Any:
        payload = dict(kwargs)
        payload.setdefault("model", settings.GROQ_MODEL)
        response = _run_with_retry(
            lambda: self._service.client.chat.completions.create(**payload),
            label="groq.chat.completions.create",
        )
        usage = getattr(response, "usage", None)
        self._service.usage_counter.record(
            input_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            output_tokens=getattr(usage, "completion_tokens", 0) or 0,
            total_tokens=getattr(usage, "total_tokens", None),
        )
        return response


class _LazyGroqChat:
    def __init__(self, service: "_LazyGroqService") -> None:
        self.completions = _LazyGroqCompletions(service)


class _LazyGroqService:
    def __init__(self) -> None:
        self.usage_counter = UsageCounter()
        self.chat = _LazyGroqChat(self)
        self._client: Groq | None = None

    @property
    def client(self) -> Groq:
        if self._client is None:
            _require_key("GROQ_API_KEY", settings.GROQ_API_KEY)
            self._client = Groq(api_key=settings.GROQ_API_KEY)
        return self._client


_lock = threading.Lock()
_primary_llm: _LazyAnthropicService | None = None
_gemini_pro: _LazyGeminiService | None = None
_groq: _LazyGroqService | None = None


def get_primary_llm() -> _LazyAnthropicService:
    global _primary_llm
    if _primary_llm is None:
        with _lock:
            if _primary_llm is None:
                _primary_llm = _LazyAnthropicService()
    return _primary_llm


def get_sonnet() -> _LazyAnthropicService:
    return get_primary_llm()


def get_gemini_pro() -> _LazyGeminiService:
    global _gemini_pro
    if _gemini_pro is None:
        with _lock:
            if _gemini_pro is None:
                _gemini_pro = _LazyGeminiService()
    return _gemini_pro


def get_groq() -> _LazyGroqService:
    global _groq
    if _groq is None:
        with _lock:
            if _groq is None:
                _groq = _LazyGroqService()
    return _groq


def reset_clients_for_tests() -> None:
    global _primary_llm, _gemini_pro, _groq
    with _lock:
        _primary_llm = None
        _gemini_pro = None
        _groq = None
