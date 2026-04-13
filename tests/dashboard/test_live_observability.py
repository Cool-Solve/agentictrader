from __future__ import annotations

from contextlib import closing
from datetime import UTC, datetime

import pytest

from src import config as config_module
from src.agents.state import DebateInput, DebateState, FiiDiiSnapshot, GlobalCues, TradeDecision
from src.dashboard.queries import connect, load_health, load_lineage, load_overview, load_portfolio, load_watchlist
from src.dashboard.snapshot_refresh import SnapshotRefresher
from src.data.marketaux_client import MarketauxClient
from src.execution.orchestrator import ExecutionOrchestrator
from src.execution.paper import PaperBroker
from src.journal.sqlite_store import insert_raw_headlines
from src.news.pipeline import NewsPipeline, RawHeadline
from src.signals.base import FundamentalsView, SentimentView, TechnicalView


def _require_settings(*names: str) -> None:
    missing = [name for name in names if not getattr(config_module.settings, name)]
    if missing:
        pytest.skip(f"Missing required env vars: {', '.join(missing)}")


@pytest.mark.asyncio
@pytest.mark.network
async def test_live_runtime_observability_smoke(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    _require_settings("UPSTOX_ACCESS_TOKEN")
    monkeypatch.setattr(config_module.settings, "DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(config_module.settings, "CACHE_DIR", str(tmp_path / "cache"))

    broker = PaperBroker(start_cash=250_000.0)
    refresher = SnapshotRefresher(broker)

    def _build_input(symbol: str, trigger_kind: str, portfolio) -> DebateInput:
        now = datetime.now(UTC)
        return DebateInput(
            symbol=symbol,
            technical=TechnicalView(
                symbol=symbol,
                generated_at=now,
                rsi_14=52.0,
                macd_state="bull_cross",
                macd_cross_age_min=5,
                vwap_status="above",
                ema_stack="bullish",
                atr_14=12.0,
                support=2480.0,
                resistance=2580.0,
                score=0.6,
            ),
            sentiment=SentimentView(
                symbol=symbol,
                generated_at=now,
                window_minutes=240,
                n_briefs=0,
                weighted_direction=0.0,
                dominant_event_type=None,
                max_magnitude=0,
                most_recent_brief_id=None,
                score=0.0,
            ),
            fundamentals=FundamentalsView(
                symbol=symbol,
                generated_at=now,
                market_cap=1_000_000.0,
                sector="Energy",
                day_high=2520.0,
                day_low=2488.0,
                day_change_pct=1.2,
            ),
            positions=[],
            cash=portfolio.cash,
            vix=14.0,
            fii_dii_today=FiiDiiSnapshot(trade_date=now.date().isoformat(), records=[]),
            global_cues=GlobalCues(cues={}),
            triggered_by=trigger_kind,
        )

    async def _fake_runner(debate_input: DebateInput) -> DebateState:
        state = DebateState.from_input(debate_input)
        state.decision = TradeDecision(
            action="BUY",
            symbol=debate_input.symbol,
            quantity=1,
            entry_price=2510.0,
            stop_loss=2470.0,
            target=2575.0,
            confidence=0.7,
            reasoning="live observability smoke",
            dissenting_view="none",
            debate_id=state.debate_id,
        )
        return state

    orchestrator = ExecutionOrchestrator(
        broker,
        debate_runner=_fake_runner,
        debate_input_builder=_build_input,
        snapshot_refresher=refresher,
    )
    await orchestrator.process_manual("RELIANCE")
    refresher.refresh_all(reason="live_runtime_smoke")

    with closing(connect()) as connection:
        overview = load_overview(connection)
        watchlist = load_watchlist(connection)
        portfolio = load_portfolio(connection)
        health = load_health(connection)

    assert overview["portfolio"]["equity"] > 0
    assert any(row["symbol"] == "RELIANCE" for row in watchlist)
    assert portfolio["current"]["equity"] > 0
    assert any(item["service"] == "orchestrator" for item in health["heartbeats"])


@pytest.mark.asyncio
@pytest.mark.network
async def test_live_news_observability_smoke(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    _require_settings("MARKETAUX_API_KEY")
    if not (config_module.settings.GOOGLE_API_KEY or config_module.settings.GROQ_API_KEY):
        pytest.skip("Need GOOGLE_API_KEY or GROQ_API_KEY for deep-pass observability smoke.")

    monkeypatch.setattr(config_module.settings, "DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(config_module.settings, "CACHE_DIR", str(tmp_path / "cache"))

    marketaux = MarketauxClient()
    try:
        headlines = marketaux.fetch_watchlist(["RELIANCE", "INFY"], limit=5)
    finally:
        marketaux.close()

    if not headlines:
        pytest.skip("No live Marketaux headlines were returned during this run.")

    insert_raw_headlines(headlines)
    headline = RawHeadline.model_validate(headlines[0])
    pipeline = NewsPipeline(watchlist=["RELIANCE", "INFY"], materiality_checker=lambda *_: True)
    brief = await pipeline.process_one(headline)
    if brief is None:
        pytest.skip("The live headline did not produce a stored brief.")

    with closing(connect()) as connection:
        overview = load_overview(connection)
        lineage = load_lineage(connection, headline_id=brief.headline_id)

    assert overview["last_news_at"] is not None
    assert lineage["raw_headline"] is not None
    assert lineage["brief"] is not None
    assert lineage["analysis_runs"]
