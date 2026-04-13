from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from src.tools import web


def test_web_search_uses_bridge_when_available(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        web,
        "search_google_ai_scraper",
        lambda query, thread_id=None, mode="pro": {
            "summary": "Raw bridge summary",
            "evidence": ["bridge evidence"],
            "thread_id": "abc",
            "markdown": "Raw bridge summary",
        },
    )
    monkeypatch.setattr(web, "_summarize_with_groq", lambda query, payload: "Condensed summary")

    result = web.web_search("Reliance latest news")

    assert result.provider == "google-ai-scraper"
    assert result.value["summary"] == "Condensed summary"
    assert result.evidence == ["bridge evidence"]


def test_web_search_falls_back_to_duckduckgo_html(monkeypatch: pytest.MonkeyPatch) -> None:
    html = Path("tests/tools/fixtures/duckduckgo_results.html").read_text()

    class FakeResponse:
        def __init__(self, text: str) -> None:
            self.text = text

        def raise_for_status(self) -> None:
            return None

    monkeypatch.setattr(web, "search_google_ai_scraper", lambda query, thread_id=None, mode="pro": (_ for _ in ()).throw(RuntimeError("no backend")))
    monkeypatch.setattr(web.httpx, "post", lambda *args, **kwargs: FakeResponse(html))
    monkeypatch.setattr(web, "_summarize_with_groq", lambda query, payload: payload["summary"])

    result = web.web_search("Reliance earnings")

    assert result.provider == "duckduckgo-html"
    assert "Reliance rises after earnings beat" in result.value["summary"]
    assert len(result.evidence) == 2
