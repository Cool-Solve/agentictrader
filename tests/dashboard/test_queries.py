from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from src.config import settings
from src.dashboard.queries import (
    load_debate_summaries,
    load_health,
    load_lineage,
    load_news,
    load_news_sources,
    load_overview,
    load_portfolio,
    load_timeline,
    load_tool_metrics,
    load_watchlist,
    preferred_signal_symbol,
)
from src.journal.sqlite_store import (
    MonitorPlanRow,
    PendingActionRow,
    insert_news_analysis_run,
    insert_news_brief,
    insert_raw_headlines,
    insert_system_event,
    mark_headline_processed,
    upsert_debate,
    upsert_monitor_plan,
    upsert_pending_action,
    upsert_service_heartbeat,
)


def test_overview_and_watchlist_queries(seeded_dashboard_db) -> None:
    overview = load_overview(seeded_dashboard_db)
    debates_today = load_debate_summaries(seeded_dashboard_db, trade_day=date(2026, 4, 13))
    watchlist = load_watchlist(seeded_dashboard_db)

    assert overview["portfolio"]["equity"] == 100577.5
    assert overview["last_news_at"] is not None
    assert len(overview["kpis"]) >= 6
    assert any(
        card["label"] == "Debates Today" and card["link_target"] == "?page=Debates&debate_scope=today"
        for card in overview["kpis"]
    )
    assert [summary["debate_id"] for summary in debates_today] == ["debate-hdfc-1", "debate-rel-1"]
    assert [summary["debate_id"] for summary in load_debate_summaries(seeded_dashboard_db, symbol="RELIANCE")] == [
        "debate-rel-1"
    ]
    assert len(watchlist) >= 3
    assert any(row["symbol"] == "RELIANCE" and row["last_debate_id"] == "debate-rel-1" for row in watchlist)
    assert any(row["symbol"] == "INFY" and row["position_qty"] == 5 for row in watchlist)


def test_lineage_news_and_tool_queries(seeded_dashboard_db) -> None:
    lineage = load_lineage(seeded_dashboard_db, headline_id="headline-rel-1")
    vetoed_lineage = load_lineage(seeded_dashboard_db, headline_id="headline-hdfc-1")
    news_rows = load_news(seeded_dashboard_db, symbol="RELIANCE")
    tool_metrics = load_tool_metrics(seeded_dashboard_db)
    timeline = load_timeline(seeded_dashboard_db, symbol="RELIANCE")

    assert lineage["raw_headline"]["id"] == "headline-rel-1"
    assert lineage["brief"]["headline_id"] == "headline-rel-1"
    assert lineage["debate"]["debate_id"] == "debate-rel-1"
    assert lineage["trigger_event"]["payload"]["headline_id"] == "headline-rel-1"
    assert len(lineage["analysis_runs"]) == 2
    assert lineage["flow"]["trigger"]["kind"] == "news"
    assert lineage["flow"]["decision"]["action"] == "BUY"
    assert lineage["flow"]["decision"]["planned_notional"] == 25100.0
    assert lineage["flow"]["execution"]["status"] == "closed"
    assert lineage["flow"]["execution"]["entry_trade"]["id"] == "trade-rel-entry"
    assert lineage["flow"]["execution"]["entry_notional"] == 25112.6
    assert any(event["event_type"] == "debate_completed" for event in lineage["flow_events"])
    assert vetoed_lineage["flow"]["execution"]["status"] == "vetoed"
    assert any(row["headline"]["id"] == "headline-rel-1" for row in news_rows)
    assert any(metric["name"] == "correlation_check" and metric["error_count"] == 1 for metric in tool_metrics)
    assert any(event["event_type"] == "fill" for event in timeline)
    assert any(event["event_type"] == "exit" for event in timeline)


def test_lineage_explains_analyzed_brief_without_auto_trigger(seeded_dashboard_db) -> None:
    created_at = datetime(2026, 4, 13, 7, 0, tzinfo=UTC)
    insert_raw_headlines(
        [
            {
                "id": "headline-omc-1",
                "source": "livemint",
                "url": "https://example.com/omc-q4",
                "title": "HPCL vs BPCL vs IOC ahead of Q4",
                "body": "Oil PSU earnings setup stays mixed into results season.",
                "fetched_at": created_at.isoformat(),
            }
        ]
    )
    insert_news_analysis_run(
        {
            "headline_id": "headline-omc-1",
            "stage": "finbert_filter",
            "model": "ProsusAI/finbert",
            "status": "accepted",
            "created_at": created_at + timedelta(seconds=5),
            "latency_ms": 41.0,
            "input_payload": {"headline_id": "headline-omc-1"},
            "output_payload": {"accepted": True, "matched_symbols": ["BPCL"]},
        }
    )
    insert_news_analysis_run(
        {
            "headline_id": "headline-omc-1",
            "stage": "gemini_deep_pass",
            "model": "gemini-3.1-pro-preview",
            "status": "accepted",
            "created_at": created_at + timedelta(seconds=12),
            "latency_ms": 910.0,
            "input_payload": {"headline_id": "headline-omc-1"},
            "output_payload": {"brief": {"headline_id": "headline-omc-1"}},
        }
    )
    insert_news_brief(
        {
            "headline_id": "headline-omc-1",
            "tickers": ["HPCL", "BPCL", "IOC"],
            "event_type": "earnings",
            "direction": "mixed",
            "magnitude": 3,
            "time_sensitivity": "multi_day",
            "rationale": "Q4 earnings impact will unfold over several sessions.",
            "counter_considerations": "Refining margins may offset some retail pressure.",
            "generated_at": (created_at + timedelta(seconds=12)).isoformat(),
        }
    )
    insert_system_event(
        {
            "source": "news_pipeline",
            "event_type": "heartbeat",
            "level": "info",
            "created_at": created_at + timedelta(seconds=6),
            "payload": {
                "service": "news_poller",
                "headline_id": "headline-omc-1",
                "stage": "finbert_filter",
                "accepted": True,
                "matched_symbols": ["BPCL"],
            },
        }
    )
    insert_system_event(
        {
            "source": "news_pipeline",
            "event_type": "heartbeat",
            "level": "info",
            "created_at": created_at + timedelta(seconds=13),
            "payload": {
                "service": "deep_pass_worker",
                "headline_id": "headline-omc-1",
                "brief_id": "headline-omc-1",
            },
        }
    )

    lineage = load_lineage(seeded_dashboard_db, headline_id="headline-omc-1")

    assert lineage["symbol"] == "BPCL"
    assert lineage["flow"]["trigger"]["status"] == "not_eligible"
    assert "only immediate or intraday" in lineage["flow"]["trigger"]["reason"]
    assert lineage["flow"]["execution"]["reason"] == lineage["flow"]["trigger"]["reason"]
    assert any(event["source"] == "news_pipeline" for event in lineage["events"])
    assert any(event["event_type"] == "heartbeat" for event in lineage["flow_events"])
    assert any("FinBERT accepted" in event["summary"] for event in lineage["flow_events"])


def test_lineage_follows_watchlist_trigger_for_multi_ticker_headline(seeded_dashboard_db) -> None:
    created_at = datetime(2026, 4, 13, 8, 0, tzinfo=UTC)
    insert_raw_headlines(
        [
            {
                "id": "headline-omc-2",
                "source": "economictimes",
                "url": "https://example.com/omc-crude",
                "title": "HPCL BPCL IOCL slide as crude spikes",
                "body": "Higher crude prices pressure margins for OMC names.",
                "fetched_at": created_at.isoformat(),
            }
        ]
    )
    insert_news_analysis_run(
        {
            "headline_id": "headline-omc-2",
            "stage": "finbert_filter",
            "model": "ProsusAI/finbert",
            "status": "accepted",
            "created_at": created_at + timedelta(seconds=5),
            "latency_ms": 35.0,
            "input_payload": {"headline_id": "headline-omc-2"},
            "output_payload": {"accepted": True, "matched_symbols": ["BPCL"]},
        }
    )
    insert_news_analysis_run(
        {
            "headline_id": "headline-omc-2",
            "stage": "gemini_deep_pass",
            "model": "gemini-3.1-pro-preview",
            "status": "accepted",
            "created_at": created_at + timedelta(seconds=10),
            "latency_ms": 802.0,
            "input_payload": {"headline_id": "headline-omc-2"},
            "output_payload": {"brief": {"headline_id": "headline-omc-2"}},
        }
    )
    insert_news_brief(
        {
            "headline_id": "headline-omc-2",
            "tickers": ["HPCL", "BPCL", "IOCL"],
            "event_type": "macro",
            "direction": "bearish",
            "magnitude": 4,
            "time_sensitivity": "immediate",
            "rationale": "Crude spike hits downstream margin assumptions immediately.",
            "counter_considerations": "Government pricing support could soften the blow.",
            "generated_at": (created_at + timedelta(seconds=10)).isoformat(),
        }
    )
    upsert_debate(
        debate_id="debate-bpcl-1",
        symbol="BPCL",
        created_at=created_at + timedelta(seconds=14),
        payload={
            "debate_id": "debate-bpcl-1",
            "created_at": (created_at + timedelta(seconds=14)).isoformat(),
            "symbol": "BPCL",
            "triggered_by": "news",
            "decision": {
                "action": "HOLD",
                "symbol": "BPCL",
                "quantity": 0,
                "entry_price": 320.0,
                "stop_loss": 312.0,
                "target": 334.0,
                "confidence": 0.24,
                "reasoning": "Macro shock is real but execution edge is weak.",
                "dissenting_view": "Watch crude and government response first.",
                "debate_id": "debate-bpcl-1",
            },
            "transcript": [],
            "tool_calls": [],
        },
    )
    insert_system_event(
        {
            "source": "news_pipeline",
            "event_type": "heartbeat",
            "level": "info",
            "created_at": created_at + timedelta(seconds=6),
            "payload": {
                "service": "news_poller",
                "headline_id": "headline-omc-2",
                "stage": "finbert_filter",
                "accepted": True,
                "matched_symbols": ["BPCL"],
            },
        }
    )
    insert_system_event(
        {
            "source": "orchestrator",
            "event_type": "trigger",
            "level": "info",
            "symbol": "BPCL",
            "created_at": created_at + timedelta(seconds=11),
            "payload": {"kind": "news", "headline_id": "headline-omc-2"},
        }
    )
    insert_system_event(
        {
            "source": "orchestrator",
            "event_type": "debate_started",
            "level": "info",
            "symbol": "BPCL",
            "debate_id": "debate-bpcl-1",
            "created_at": created_at + timedelta(seconds=14),
            "payload": {"kind": "news", "headline_id": "headline-omc-2"},
        }
    )
    insert_system_event(
        {
            "source": "orchestrator",
            "event_type": "debate_completed",
            "level": "info",
            "symbol": "BPCL",
            "debate_id": "debate-bpcl-1",
            "created_at": created_at + timedelta(seconds=16),
            "payload": {"kind": "news", "decision": {"action": "HOLD", "quantity": 0}},
        }
    )

    lineage = load_lineage(seeded_dashboard_db, headline_id="headline-omc-2")

    assert lineage["symbol"] == "BPCL"
    assert lineage["trigger_event"]["symbol"] == "BPCL"
    assert lineage["flow"]["trigger"]["kind"] == "news"
    assert lineage["flow"]["trigger"]["status"] == "triggered"
    assert lineage["flow"]["debate"]["debate_id"] == "debate-bpcl-1"
    assert any(event["event_type"] == "debate_started" for event in lineage["flow_events"])


def test_lineage_explains_skipped_debate_when_daily_limit_is_reached(seeded_dashboard_db) -> None:
    created_at = datetime(2026, 4, 13, 8, 30, tzinfo=UTC)
    headline_id = "headline-limit-1"
    symbol = "ICICIBANK"
    message = f"Daily debate limit of {settings.DEBATE_DAILY_LIMIT} is already exhausted."
    insert_raw_headlines(
        [
            {
                "id": headline_id,
                "source": "economictimes",
                "url": "https://example.com/icici-limit",
                "title": "ICICI Bank earnings beat estimates on higher NII",
                "body": "The bank reported a strong quarter, but the system has already used its debate budget for the day.",
                "fetched_at": created_at.isoformat(),
            }
        ]
    )
    insert_news_analysis_run(
        {
            "headline_id": headline_id,
            "stage": "finbert_filter",
            "model": "ProsusAI/finbert",
            "status": "accepted",
            "created_at": created_at + timedelta(seconds=4),
            "latency_ms": 30.0,
            "input_payload": {"headline_id": headline_id},
            "output_payload": {"accepted": True, "matched_symbols": [symbol]},
        }
    )
    insert_news_analysis_run(
        {
            "headline_id": headline_id,
            "stage": "gemini_deep_pass",
            "model": "gemini-3.1-pro-preview",
            "status": "accepted",
            "created_at": created_at + timedelta(seconds=9),
            "latency_ms": 780.0,
            "input_payload": {"headline_id": headline_id},
            "output_payload": {"brief": {"headline_id": headline_id}},
        }
    )
    insert_news_brief(
        {
            "headline_id": headline_id,
            "tickers": [symbol],
            "event_type": "earnings",
            "direction": "bullish",
            "magnitude": 4,
            "time_sensitivity": "intraday",
            "rationale": "Strong earnings would normally qualify for a debate-triggered review.",
            "counter_considerations": "The debate budget is exhausted for the day.",
            "generated_at": (created_at + timedelta(seconds=9)).isoformat(),
        }
    )
    insert_system_event(
        {
            "source": "orchestrator",
            "event_type": "trigger",
            "level": "info",
            "symbol": symbol,
            "created_at": created_at + timedelta(seconds=10),
            "payload": {"kind": "news", "headline_id": headline_id},
        }
    )
    insert_system_event(
        {
            "source": "orchestrator",
            "event_type": "alert",
            "level": "warning",
            "symbol": symbol,
            "created_at": created_at + timedelta(seconds=11),
            "payload": {
                "kind": "news",
                "reason": "debate_limit",
                "limit": settings.DEBATE_DAILY_LIMIT,
                "message": message,
            },
        }
    )

    lineage = load_lineage(seeded_dashboard_db, headline_id=headline_id)

    assert lineage["debate"] is None
    assert lineage["flow"]["trigger"]["status"] == "triggered"
    assert lineage["flow"]["execution"]["status"] == "debate_limit"
    assert lineage["flow"]["execution"]["reason"] == message
    assert any(event["event_type"] == "alert" for event in lineage["flow_events"])
    assert any("Debate limit reached" in event["summary"] for event in lineage["flow_events"])


def test_watchlist_and_lineage_surface_pending_actions(seeded_dashboard_db) -> None:
    created_at = datetime(2026, 4, 13, 14, 45, tzinfo=UTC)
    next_check_at = created_at + timedelta(hours=12)
    symbol = "ICICIBANK"
    insert_news_brief(
        {
            "headline_id": "headline-pending-action-1",
            "tickers": [symbol],
            "event_type": "earnings",
            "direction": "bullish",
            "magnitude": 3,
            "time_sensitivity": "immediate",
            "rationale": "Queued after the close for next-open review.",
            "counter_considerations": "Gap risk could change the setup.",
            "generated_at": created_at.isoformat(),
        }
    )
    insert_system_event(
        {
            "source": "orchestrator",
            "event_type": "trigger",
            "level": "info",
            "symbol": symbol,
            "created_at": created_at,
            "payload": {"kind": "news", "headline_id": "headline-pending-action-1"},
        }
    )
    insert_system_event(
        {
            "source": "orchestrator",
            "event_type": "pending_action",
            "level": "info",
            "symbol": symbol,
            "created_at": created_at + timedelta(seconds=5),
            "payload": {
                "pending_action_id": "pending-icici-1",
                "status": "queued",
                "reason": "market_closed",
                "headline_id": "headline-pending-action-1",
            },
        }
    )
    upsert_pending_action(
        PendingActionRow(
            id="pending-icici-1",
            origin_key="recheck_trigger:news:ICICIBANK:headline-pending-action-1",
            symbol=symbol,
            action_mode="recheck_trigger",
            status="queued",
            trigger_kind="news",
            headline_id="headline-pending-action-1",
            next_check_at=next_check_at,
            payload={"queue_reason": "market_closed"},
            created_at=created_at,
            updated_at=created_at + timedelta(seconds=5),
        )
    )

    watchlist = load_watchlist(seeded_dashboard_db)
    row = next(item for item in watchlist if item["symbol"] == symbol)
    lineage = load_lineage(seeded_dashboard_db, headline_id="headline-pending-action-1")

    assert row["pending_action_id"] == "pending-icici-1"
    assert row["pending_action_status"] == "queued"
    assert row["pending_action_mode"] == "recheck_trigger"
    assert datetime.fromisoformat(row["next_check_at"].replace("Z", "+00:00")) == next_check_at
    assert lineage["flow"]["execution"]["status"] == "queued"
    assert lineage["flow"]["execution"]["pending_action"]["id"] == "pending-icici-1"
    assert any(event["event_type"] == "pending_action" for event in lineage["flow_events"])


def test_watchlist_and_lineage_surface_active_monitors(seeded_dashboard_db) -> None:
    created_at = datetime(2026, 4, 13, 10, 0, tzinfo=UTC)
    symbol = "HDFCBANK"
    headline_id = "headline-monitor-1"
    insert_news_brief(
        {
            "headline_id": headline_id,
            "tickers": [symbol],
            "event_type": "earnings",
            "direction": "bullish",
            "magnitude": 3,
            "time_sensitivity": "intraday",
            "rationale": "Need confirmation after the first reaction.",
            "counter_considerations": "Initial move may reverse quickly.",
            "generated_at": created_at.isoformat(),
        }
    )
    upsert_debate(
        debate_id="debate-monitor-1",
        symbol=symbol,
        created_at=created_at,
        payload={
            "debate_id": "debate-monitor-1",
            "created_at": created_at.isoformat(),
            "symbol": symbol,
            "triggered_by": "news",
            "decision": {
                "action": "HOLD",
                "symbol": symbol,
                "quantity": 0,
                "entry_price": 1800.0,
                "stop_loss": 1760.0,
                "target": 1860.0,
                "confidence": 0.42,
                "reasoning": "Wait for follow-through.",
                "dissenting_view": "Breakout may fail.",
                "debate_id": "debate-monitor-1",
                "monitor_plan": {"objective": f"Watch {symbol} for follow-through."},
            },
            "transcript": [],
            "tool_calls": [],
        },
    )
    insert_system_event(
        {
            "source": "orchestrator",
            "event_type": "monitor_plan",
            "level": "info",
            "symbol": symbol,
            "debate_id": "debate-monitor-1",
            "created_at": created_at + timedelta(seconds=5),
            "payload": {
                "monitor_plan_id": "monitor-hdfc-1",
                "status": "active",
                "objective": f"Watch {symbol} for follow-through.",
                "headline_id": headline_id,
                "reason": "created",
            },
        }
    )
    upsert_monitor_plan(
        MonitorPlanRow(
            id="monitor-hdfc-1",
            symbol=symbol,
            objective=f"Watch {symbol} for follow-through.",
            status="active",
            trigger_kind="news",
            headline_id=headline_id,
            source_debate_id="debate-monitor-1",
            base_cadence_seconds=30,
            started_at=created_at,
            expires_at=created_at + timedelta(minutes=20),
            next_check_at=created_at + timedelta(seconds=30),
            payload={"monitor_plan": {"objective": f"Watch {symbol} for follow-through."}},
        )
    )

    watchlist = load_watchlist(seeded_dashboard_db)
    row = next(item for item in watchlist if item["symbol"] == symbol)
    lineage = load_lineage(seeded_dashboard_db, headline_id=headline_id)

    assert row["monitor_plan_id"] == "monitor-hdfc-1"
    assert row["monitor_status"] == "active"
    assert row["monitor_objective"] == f"Watch {symbol} for follow-through."
    assert lineage["flow"]["execution"]["status"] == "monitoring"
    assert lineage["flow"]["execution"]["monitor_plan"]["id"] == "monitor-hdfc-1"
    assert any(event["event_type"] == "monitor_plan" for event in lineage["flow_events"])


def test_portfolio_includes_recent_paper_transactions(seeded_dashboard_db) -> None:
    portfolio = load_portfolio(seeded_dashboard_db)
    transactions = portfolio["paper_transactions"]
    summary = portfolio["summary"]

    assert summary["started_with"] == 100000.0
    assert summary["current_balance"] == 92945.0
    assert summary["invested"] == 7592.5
    assert summary["current_equity"] == 100577.5
    assert summary["total_pnl"] == 577.5
    assert summary["day_pnl"] == 577.5
    assert len(summary["cards"]) == 6

    assert [transaction["id"] for transaction in transactions] == [
        "trade-infy-entry",
        "trade-rel-exit",
        "trade-rel-entry",
    ]

    buy = next(transaction for transaction in transactions if transaction["id"] == "trade-rel-entry")
    sell = next(transaction for transaction in transactions if transaction["id"] == "trade-rel-exit")

    assert buy["transaction_type"] == "entry"
    assert buy["mode"] == "paper"
    assert buy["net_cash_effect"] == -25132.6
    assert buy["cash_after"] == 74900.0
    assert buy["reason"] == "Earnings follow-through with manageable risk."
    assert buy["reason_source"] == "debate"

    assert sell["transaction_type"] == "exit"
    assert sell["mode"] == "paper"
    assert sell["net_cash_effect"] == 25721.0
    assert sell["cash_after"] == 100510.0
    assert sell["reason"] == "Target hit"
    assert sell["reason_source"] == "exit_event"


def test_health_query_marks_stale_components(seeded_dashboard_db) -> None:
    health = load_health(seeded_dashboard_db)

    dashboard_refresh = next(item for item in health["heartbeats"] if item["service"] == "dashboard_refresh")
    assert dashboard_refresh["stale"] is True
    assert any(item["service"] == "orchestrator" for item in health["heartbeats"])
    assert any(event["event_type"] == "error" for event in health["errors"])
    assert any(event["event_type"] == "fallback" for event in health["fallbacks"])


def test_load_news_sources_reports_schedule_and_health(seeded_dashboard_db) -> None:
    now = datetime.now(UTC)
    livemint_checked_at = now - timedelta(seconds=5)
    marketaux_checked_at = now - timedelta(seconds=30)
    upsert_service_heartbeat(
        {
            "service": "news_source:livemint",
            "status": "ok",
            "last_seen_at": livemint_checked_at,
            "payload": {
                "fresh_for_seconds": 120,
                "source": "livemint",
                "kind": "rss",
                "check_interval_seconds": 30,
            },
        }
    )
    upsert_service_heartbeat(
        {
            "service": "news_source:marketaux",
            "status": "degraded",
            "last_seen_at": marketaux_checked_at,
            "payload": {
                "fresh_for_seconds": 480,
                "source": "marketaux",
                "kind": "api",
                "check_interval_seconds": 240,
                "error": "rate limit",
            },
        }
    )

    sources = load_news_sources(seeded_dashboard_db, now=now)

    livemint = next(source for source in sources if source["source"] == "livemint")
    marketaux = next(source for source in sources if source["source"] == "marketaux")
    economictimes = next(source for source in sources if source["source"] == "economictimes")

    assert livemint["status"] == "ok"
    assert livemint["headline_count"] >= 1
    assert datetime.fromisoformat(livemint["next_check_at"].replace("Z", "+00:00")) == livemint_checked_at + timedelta(seconds=30)

    assert marketaux["status"] == "degraded"
    assert marketaux["message"] == "rate limit"
    assert datetime.fromisoformat(marketaux["next_check_at"].replace("Z", "+00:00")) == marketaux_checked_at + timedelta(seconds=240)

    assert economictimes["source"] == "economictimes"
    assert economictimes["headline_count"] == 0
    assert economictimes["last_checked_at"] is not None


def test_overview_limits_service_health_to_core_services_and_marks_missing(seeded_dashboard_db) -> None:
    seeded_dashboard_db.execute("DELETE FROM service_heartbeats WHERE service = 'dashboard_refresh'")
    seeded_dashboard_db.commit()

    overview = load_overview(seeded_dashboard_db)

    assert [heartbeat["service"] for heartbeat in overview["heartbeats"]] == [
        "orchestrator",
        "news_poller",
        "deep_pass_worker",
        "dashboard_refresh",
    ]
    dashboard_refresh = next(item for item in overview["heartbeats"] if item["service"] == "dashboard_refresh")
    assert dashboard_refresh["status"] == "missing"
    assert dashboard_refresh["stale"] is True


def test_load_news_derives_analysis_statuses(seeded_dashboard_db) -> None:
    insert_raw_headlines(
        [
            {
                "id": "headline-pending-1",
                "source": "livemint",
                "url": "https://example.com/pending",
                "title": "RELIANCE pending headline",
                "body": "Awaiting work",
                "fetched_at": datetime.now(UTC).isoformat(),
            },
            {
                "id": "headline-filtered-1",
                "source": "moneycontrol",
                "url": "https://example.com/filtered",
                "title": "Macro headline without symbol",
                "body": "No watchlist impact",
                "fetched_at": datetime.now(UTC).isoformat(),
            },
        ]
    )
    insert_news_analysis_run(
        {
            "headline_id": "headline-filtered-1",
            "stage": "finbert_filter",
            "model": "finbert",
            "status": "rejected",
            "created_at": datetime.now(UTC),
            "input_payload": {"headline_id": "headline-filtered-1"},
            "output_payload": {"label": "neu", "signed_score": 0.0, "matched_symbols": [], "accepted": False},
        }
    )
    mark_headline_processed("headline-filtered-1")

    rows = load_news(seeded_dashboard_db)

    analyzed = next(row for row in rows if row["headline"]["id"] == "headline-rel-1")
    pending = next(row for row in rows if row["headline"]["id"] == "headline-pending-1")
    filtered = next(row for row in rows if row["headline"]["id"] == "headline-filtered-1")

    assert analyzed["status"] == "analyzed"
    assert pending["status"] == "pending"
    assert filtered["status"] == "filtered"
    assert pending["status_reason"] == "Raw headline ingested and waiting for ticker detection plus pipeline analysis."
    assert filtered["status_reason"] == "Filtered out because it did not match a tracked ticker."


def test_preferred_signal_symbol_uses_fresh_snapshot_first(seeded_dashboard_db) -> None:
    assert preferred_signal_symbol(seeded_dashboard_db) == "RELIANCE"
    assert preferred_signal_symbol(seeded_dashboard_db, "infy") == "INFY"


def test_load_news_balances_sources_in_small_window(seeded_dashboard_db) -> None:
    now = datetime.now(UTC).isoformat()
    insert_raw_headlines(
        [
            {
                "id": "headline-et-1",
                "source": "economictimes",
                "url": "https://example.com/et-1",
                "title": "RELIANCE in Economic Times",
                "body": "Economic Times markets story",
                "fetched_at": now,
            },
            {
                "id": "headline-bl-1",
                "source": "businessline",
                "url": "https://example.com/bl-1",
                "title": "RELIANCE in BusinessLine",
                "body": "BusinessLine markets story",
                "fetched_at": now,
            },
        ]
    )

    rows = load_news(seeded_dashboard_db, limit=4)
    sources = {row["headline"]["source"] for row in rows}

    assert "economictimes" in sources
    assert "businessline" in sources
