from __future__ import annotations

from datetime import UTC, datetime
import json
import shlex
import subprocess
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup
import httpx

from src.config import settings

from .base import ToolRegistry, ToolResult


def _bridge_search(query: str, thread_id: str | None = None) -> dict[str, Any]:
    if not settings.GOOGLE_AI_SCRAPER_BRIDGE_COMMAND:
        raise RuntimeError("Google AI Scraper bridge command is not configured.")
    payload = {"query": query, "mode": "pro", "thread_id": thread_id}
    completed = subprocess.run(
        shlex.split(settings.GOOGLE_AI_SCRAPER_BRIDGE_COMMAND),
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        check=True,
    )
    return json.loads(completed.stdout)


def _google_ai_scraper_health(url: str | None = None) -> dict[str, Any]:
    base_url = (url or settings.GOOGLE_AI_SCRAPER_URL).rstrip("/") + "/"
    response = httpx.get(urljoin(base_url, "health"), timeout=10.0)
    response.raise_for_status()
    payload = response.json()
    if not payload.get("extension_connected"):
        raise RuntimeError("Google AI Scraper backend is reachable but the browser extension is not connected.")
    return payload


def _google_ai_scraper_search_http(
    query: str,
    *,
    thread_id: str | None = None,
    mode: str = "pro",
    authuser: int | None = None,
    url: str | None = None,
) -> dict[str, Any]:
    base_url = (url or settings.GOOGLE_AI_SCRAPER_URL).rstrip("/") + "/"
    _google_ai_scraper_health(base_url)
    params: dict[str, Any] = {"q": query, "mode": mode}
    if thread_id:
        params["thread_id"] = thread_id
    if authuser is not None:
        params["authuser"] = authuser
    response = httpx.get(urljoin(base_url, "ask"), params=params, timeout=90.0)
    response.raise_for_status()
    return response.json()


def _normalize_google_payload(payload: dict[str, Any]) -> dict[str, Any]:
    markdown = str(payload.get("markdown") or "").strip()
    citations = payload.get("citations") or []
    summary = str(payload.get("summary") or "").strip()
    if not summary and markdown:
        lines = [
            line.strip(" -*")
            for line in markdown.splitlines()
            if line.strip() and not line.strip().startswith("|") and not line.strip().startswith("```")
        ]
        summary = " ".join(lines[:3]).strip()
    evidence = citations if citations else ([markdown[:800]] if markdown else [])
    return {
        "summary": summary,
        "markdown": markdown,
        "citations": citations,
        "evidence": evidence,
        "thread_id": payload.get("thread_id"),
        "query_id": payload.get("query_id"),
        "error": payload.get("error"),
    }


def search_google_ai_scraper(query: str, thread_id: str | None = None, *, mode: str = "pro") -> dict[str, Any]:
    last_error: Exception | None = None
    if settings.GOOGLE_AI_SCRAPER_URL:
        try:
            return _normalize_google_payload(
                _google_ai_scraper_search_http(query, thread_id=thread_id, mode=mode)
            )
        except Exception as error:
            last_error = error
    if settings.GOOGLE_AI_SCRAPER_BRIDGE_COMMAND:
        try:
            return _normalize_google_payload(_bridge_search(query, thread_id=thread_id))
        except Exception as error:
            last_error = error
    if last_error is not None:
        raise last_error
    raise RuntimeError("No Google AI Scraper backend or bridge is configured.")


def _duckduckgo_html(query: str) -> dict[str, Any]:
    response = httpx.post(
        "https://html.duckduckgo.com/html/",
        data={"q": query},
        headers={"User-Agent": "agentic-trader/0.1"},
        timeout=20.0,
    )
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    results: list[dict[str, str]] = []
    for result in soup.select(".result")[:5]:
        title_node = result.select_one(".result__a") or result.select_one(".result__title")
        snippet_node = result.select_one(".result__snippet")
        title = title_node.get_text(" ", strip=True) if title_node else ""
        snippet = snippet_node.get_text(" ", strip=True) if snippet_node else ""
        link = str(title_node.get("href") or "") if title_node else ""
        if title:
            results.append({"title": title, "snippet": snippet, "link": link})
    return {"summary": "\n".join(item["title"] for item in results), "evidence": results}


def _summarize_with_groq(query: str, payload: dict[str, Any]) -> str:
    if not settings.GROQ_API_KEY:
        return str(payload.get("summary") or payload.get("markdown") or "")
    from src.llm.clients import get_groq

    response = get_groq().chat.completions.create(
        messages=[
            {"role": "system", "content": "Summarize search results for a trading agent in 3 short bullet-like sentences."},
            {"role": "user", "content": json.dumps({"query": query, "payload": payload}, default=str)},
        ],
        temperature=0,
        max_tokens=200,
    )
    return response.choices[0].message.content or ""


def web_search(query: str) -> ToolResult:
    provider = "google-ai-scraper"
    try:
        payload = search_google_ai_scraper(query)
        if not str(payload.get("summary") or "").strip() and payload.get("thread_id"):
            payload = search_google_ai_scraper(query, thread_id=str(payload["thread_id"]))
        if not str(payload.get("summary") or "").strip() and not str(payload.get("markdown") or "").strip():
            raise RuntimeError("Google AI Scraper returned no usable summary or markdown.")
    except Exception:
        provider = "duckduckgo-html"
        payload = _duckduckgo_html(query)

    evidence = payload.get("evidence") or payload.get("citations") or []
    summary = _summarize_with_groq(query, payload) or str(payload.get("summary") or "").strip()
    if not summary:
        derived: list[str] = []
        for item in evidence[:3]:
            if isinstance(item, dict):
                title = str(item.get("title") or "").strip()
                snippet = str(item.get("snippet") or "").strip()
                derived.append(": ".join(part for part in [title, snippet] if part))
            else:
                derived.append(str(item).strip())
        summary = " | ".join(part for part in derived if part)
    return ToolResult(
        name="web_search",
        value={"query": query, "summary": summary, "raw": payload},
        evidence=[json.dumps(item, default=str) if not isinstance(item, str) else item for item in evidence[:5]],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=300,
        provider=provider,
    )


def register_tools(registry: ToolRegistry) -> None:
    registry.register("web_search", web_search, {"web", "intelligence"}, cost_units=2)
