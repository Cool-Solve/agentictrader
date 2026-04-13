from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from src.news import finbert_filter


def test_analyze_accepts_watchlist_match_even_when_sentiment_is_neutral(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(finbert_filter, "classify", lambda headline: ("neu", 0.0))
    headline = SimpleNamespace(
        id="headline-1",
        source="marketaux",
        url="https://example.com/headline-1",
        title="RELIANCE launches a new retail campaign",
        body="Company update mentions RELIANCE by name.",
        fetched_at=datetime.now(UTC),
    )

    decision = finbert_filter.analyze(headline, ["RELIANCE", "INFY"])

    assert decision.accepted is True
    assert decision.mentions_watchlist is True
    assert decision.matched_symbols == ["RELIANCE"]
    assert decision.label == "neu"


def test_analyze_rejects_headline_without_watchlist_match(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(finbert_filter, "classify", lambda headline: ("pos", 0.92))
    headline = SimpleNamespace(
        id="headline-2",
        source="livemint",
        url="https://example.com/headline-2",
        title="Banking sector sees broad strength",
        body="No tracked ticker appears in this story.",
        fetched_at=datetime.now(UTC),
    )

    decision = finbert_filter.analyze(headline, ["RELIANCE", "INFY"])

    assert decision.accepted is False
    assert decision.mentions_watchlist is False
    assert decision.matched_symbols == []


def test_analyze_rejects_substring_false_positive_for_lt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(finbert_filter, "classify", lambda headline: ("pos", 0.92))
    headline = SimpleNamespace(
        id="headline-3",
        source="economictimes",
        url="https://example.com/headline-3",
        title="RMZ to invest USD 35bn to build digital infra, housing, commercial projects, exploring IPO",
        body=(
            "Realty firm RMZ plans large housing projects and is also considering launching "
            "an Initial Public Offering."
        ),
        fetched_at=datetime.now(UTC),
    )

    decision = finbert_filter.analyze(headline, ["LT"])

    assert decision.accepted is False
    assert decision.mentions_watchlist is False
    assert decision.matched_symbols == []


def test_analyze_rejects_common_noun_reliance_but_accepts_company_mentions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(finbert_filter, "classify", lambda headline: ("neg", -0.91))
    false_positive = SimpleNamespace(
        id="headline-4",
        source="economictimes",
        url="https://example.com/headline-4",
        title="Basmati rice exports hit by Hormuz crisis",
        body="The heavy reliance on the Middle East makes finding alternative markets difficult.",
        fetched_at=datetime.now(UTC),
    )

    rejected = finbert_filter.analyze(false_positive, ["RELIANCE"])

    assert rejected.accepted is False
    assert rejected.matched_symbols == []

    company_headline = SimpleNamespace(
        id="headline-5",
        source="moneycontrol",
        url="https://example.com/headline-5",
        title="Reliance jumps after strong quarterly earnings beat",
        body="Reliance Industries posted better than expected numbers.",
        fetched_at=datetime.now(UTC),
    )

    accepted = finbert_filter.analyze(company_headline, ["RELIANCE"])

    assert accepted.accepted is True
    assert accepted.mentions_watchlist is True
    assert accepted.matched_symbols == ["RELIANCE"]


def test_analyze_matches_lt_alias(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(finbert_filter, "classify", lambda headline: ("pos", 0.88))
    headline = SimpleNamespace(
        id="headline-6",
        source="moneycontrol",
        url="https://example.com/headline-6",
        title="L&T bags a large transmission order",
        body="Larsen & Toubro said the deal should support order inflows this quarter.",
        fetched_at=datetime.now(UTC),
    )

    decision = finbert_filter.analyze(headline, ["LT"])

    assert decision.accepted is True
    assert decision.mentions_watchlist is True
    assert decision.matched_symbols == ["LT"]
