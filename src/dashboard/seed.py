from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from src.journal.sqlite_store import (
    insert_news_analysis_run,
    insert_news_brief,
    insert_portfolio_snapshot,
    insert_raw_headlines,
    insert_system_event,
    insert_tool_call,
    insert_trade,
    upsert_debate,
    upsert_position,
    upsert_service_heartbeat,
    upsert_signal_snapshot,
)


def _ts(trade_day: date, hour: int, minute: int) -> datetime:
    return datetime(trade_day.year, trade_day.month, trade_day.day, hour, minute, tzinfo=UTC)


def seed_dashboard_demo_day(*, trade_day: date = date(2026, 4, 13)) -> dict[str, Any]:
    now = datetime.now(UTC)
    insert_raw_headlines(
        [
            {
                "id": "headline-rel-1",
                "source": "livemint",
                "url": "https://example.com/reliance-q4",
                "title": "Reliance jumps after strong quarterly earnings beat",
                "body": "Reliance shares rose after profit beat street estimates.",
                "fetched_at": _ts(trade_day, 3, 31).isoformat(),
            },
            {
                "id": "headline-hdfc-1",
                "source": "marketaux",
                "url": "https://example.com/hdfc-regulatory",
                "title": "HDFCBANK faces regulatory caution on unsecured growth",
                "body": "Broker desk flags tighter oversight concerns for HDFCBANK.",
                "fetched_at": _ts(trade_day, 4, 2).isoformat(),
            },
        ]
    )

    insert_news_analysis_run(
        {
            "headline_id": "headline-rel-1",
            "stage": "finbert_filter",
            "model": "ProsusAI/finbert",
            "status": "accepted",
            "created_at": _ts(trade_day, 3, 32),
            "latency_ms": 42.0,
            "input_payload": {"headline_id": "headline-rel-1"},
            "output_payload": {"label": "pos", "signed_score": 0.91, "matched_symbols": ["RELIANCE"], "accepted": True},
        }
    )
    insert_news_analysis_run(
        {
            "headline_id": "headline-rel-1",
            "stage": "gemini_deep_pass",
            "model": "gemini-3.1-pro-preview",
            "status": "accepted",
            "created_at": _ts(trade_day, 3, 33),
            "latency_ms": 820.0,
            "input_payload": {"headline_id": "headline-rel-1"},
            "output_payload": {"trace": {"provider": "gemini", "model": "gemini-3.1-pro-preview"}, "brief": {"headline_id": "headline-rel-1"}},
        }
    )
    insert_news_analysis_run(
        {
            "headline_id": "headline-hdfc-1",
            "stage": "finbert_filter",
            "model": "ProsusAI/finbert",
            "status": "accepted",
            "created_at": _ts(trade_day, 4, 3),
            "latency_ms": 35.0,
            "input_payload": {"headline_id": "headline-hdfc-1"},
            "output_payload": {"label": "neg", "signed_score": -0.82, "matched_symbols": ["HDFCBANK"], "accepted": True},
        }
    )
    insert_news_analysis_run(
        {
            "headline_id": "headline-hdfc-1",
            "stage": "gemini_deep_pass",
            "model": "groq",
            "status": "accepted",
            "created_at": _ts(trade_day, 4, 4),
            "latency_ms": 910.0,
            "input_payload": {"headline_id": "headline-hdfc-1"},
            "output_payload": {"trace": {"provider": "groq", "model": "llama-3.3-70b-versatile"}, "brief": {"headline_id": "headline-hdfc-1"}},
        }
    )

    insert_news_brief(
        {
            "headline_id": "headline-rel-1",
            "tickers": ["RELIANCE"],
            "event_type": "earnings",
            "direction": "bullish",
            "magnitude": 4,
            "time_sensitivity": "intraday",
            "rationale": "Earnings beat plus upbeat management commentary.",
            "counter_considerations": "Follow-through may fade if the index weakens.",
            "generated_at": _ts(trade_day, 3, 34).isoformat(),
        }
    )
    insert_news_brief(
        {
            "headline_id": "headline-hdfc-1",
            "tickers": ["HDFCBANK"],
            "event_type": "regulatory",
            "direction": "bearish",
            "magnitude": 3,
            "time_sensitivity": "intraday",
            "rationale": "Potential regulatory pressure on unsecured growth.",
            "counter_considerations": "No formal order yet, only desk chatter.",
            "generated_at": _ts(trade_day, 4, 5).isoformat(),
        }
    )

    reliance_debate = {
        "debate_id": "debate-rel-1",
        "created_at": _ts(trade_day, 3, 36).isoformat(),
        "symbol": "RELIANCE",
        "triggered_by": "news",
        "technical": {"score": 0.72, "macd_state": "bull_cross"},
        "sentiment": {"score": 0.66, "most_recent_brief_id": "headline-rel-1"},
        "fundamentals": {"sector": "Energy", "day_change_pct": 1.8},
        "bull_case": "Momentum plus earnings beat.",
        "bear_case": "Gap-up may fade into resistance.",
        "researcher_notes": "Options chain supportive and no immediate macro overhang.",
        "risk_verdict": {"allowed": True, "summary": "Starter size acceptable."},
        "decision": {
            "action": "BUY",
            "symbol": "RELIANCE",
            "quantity": 10,
            "entry_price": 2510.0,
            "stop_loss": 2470.0,
            "target": 2575.0,
            "confidence": 0.76,
            "reasoning": "Earnings follow-through with manageable risk.",
            "dissenting_view": "Gap risk if index reverses.",
            "debate_id": "debate-rel-1",
        },
        "transcript": [
            {"node": "analyst_bull", "message": "Earnings beat likely reprices expectations.", "tool_names": ["put_call_ratio"], "timestamp": _ts(trade_day, 3, 36).isoformat(), "model": "claude-sonnet-4-6"},
            {"node": "analyst_bear", "message": "Watch gap fade risk near first resistance.", "tool_names": ["delivery_percentage"], "timestamp": _ts(trade_day, 3, 37).isoformat(), "model": "claude-sonnet-4-6"},
            {"node": "portfolio_manager", "message": "Proceed with starter size.", "tool_names": [], "timestamp": _ts(trade_day, 3, 38).isoformat(), "model": "claude-sonnet-4-6"},
        ],
        "tool_calls": [],
    }
    hdfc_debate = {
        "debate_id": "debate-hdfc-1",
        "created_at": _ts(trade_day, 4, 7).isoformat(),
        "symbol": "HDFCBANK",
        "triggered_by": "news",
        "technical": {"score": -0.24, "macd_state": "neutral"},
        "sentiment": {"score": -0.51, "most_recent_brief_id": "headline-hdfc-1"},
        "fundamentals": {"sector": "Financials", "day_change_pct": -0.9},
        "risk_verdict": {"allowed": False, "summary": "Correlation and macro backdrop too noisy."},
        "decision": {
            "action": "BUY",
            "symbol": "HDFCBANK",
            "quantity": 8,
            "entry_price": 1650.0,
            "stop_loss": 1622.0,
            "target": 1695.0,
            "confidence": 0.41,
            "reasoning": "Mean-reversion try but conviction low.",
            "dissenting_view": "Regulatory risk not priced.",
            "debate_id": "debate-hdfc-1",
        },
        "transcript": [
            {"node": "risk_manager", "message": "Veto on risk grounds.", "tool_names": ["correlation_check"], "timestamp": _ts(trade_day, 4, 8).isoformat(), "model": "claude-sonnet-4-6"},
        ],
        "tool_calls": [],
    }
    upsert_debate(debate_id="debate-rel-1", symbol="RELIANCE", created_at=_ts(trade_day, 3, 36), payload=reliance_debate)
    upsert_debate(debate_id="debate-hdfc-1", symbol="HDFCBANK", created_at=_ts(trade_day, 4, 7), payload=hdfc_debate)

    insert_tool_call(
        tool_id="tool-rel-1",
        debate_id="debate-rel-1",
        name="put_call_ratio",
        called_at=_ts(trade_day, 3, 36),
        payload={
            "id": "tool-rel-1",
            "debate_id": "debate-rel-1",
            "name": "put_call_ratio",
            "called_at": _ts(trade_day, 3, 36).isoformat(),
            "inputs": {"symbol": "RELIANCE"},
            "outputs": {"provider": "nselib", "value": {"pcr": 0.86}},
            "duration_ms": 120.0,
            "cache_hit": False,
            "charged_units": 1,
            "error": None,
        },
    )
    insert_tool_call(
        tool_id="tool-hdfc-1",
        debate_id="debate-hdfc-1",
        name="correlation_check",
        called_at=_ts(trade_day, 4, 8),
        payload={
            "id": "tool-hdfc-1",
            "debate_id": "debate-hdfc-1",
            "name": "correlation_check",
            "called_at": _ts(trade_day, 4, 8).isoformat(),
            "inputs": {"symbol": "HDFCBANK"},
            "outputs": {"provider": "pytrends-degraded", "value": {"correlation": 0.74}},
            "duration_ms": 410.0,
            "cache_hit": False,
            "charged_units": 1,
            "error": "provider timeout",
        },
    )

    insert_trade(
        {
            "id": "trade-rel-entry",
            "symbol": "RELIANCE",
            "side": "BUY",
            "quantity": 10,
            "price": 2511.26,
            "brokerage": 20.0,
            "timestamp": _ts(trade_day, 3, 39).isoformat(),
            "mode": "paper",
            "debate_id": "debate-rel-1",
            "cash_after": 74900.0,
            "portfolio_start_of_day_equity": 100000.0,
            "halt_new_entries": False,
            "halted_reason": None,
        }
    )
    insert_trade(
        {
            "id": "trade-rel-exit",
            "symbol": "RELIANCE",
            "side": "SELL",
            "quantity": 10,
            "price": 2574.10,
            "brokerage": 20.0,
            "timestamp": _ts(trade_day, 5, 10).isoformat(),
            "mode": "paper",
            "debate_id": "debate-rel-1",
            "cash_after": 100510.0,
            "portfolio_start_of_day_equity": 100000.0,
            "halt_new_entries": False,
            "halted_reason": None,
        }
    )
    insert_trade(
        {
            "id": "trade-infy-entry",
            "symbol": "INFY",
            "side": "BUY",
            "quantity": 5,
            "price": 1505.0,
            "brokerage": 20.0,
            "timestamp": _ts(trade_day, 5, 20).isoformat(),
            "mode": "paper",
            "debate_id": "debate-infy-1",
            "cash_after": 92945.0,
            "portfolio_start_of_day_equity": 100000.0,
            "halt_new_entries": False,
            "halted_reason": None,
        }
    )

    upsert_position(
        symbol="INFY",
        quantity=5,
        average_price=1505.0,
        updated_at=_ts(trade_day, 5, 21),
        payload={
            "symbol": "INFY",
            "side": "LONG",
            "quantity": 5,
            "average_price": 1505.0,
            "last_price": 1518.5,
            "stop_loss": 1480.0,
            "target": 1545.0,
            "opened_at": _ts(trade_day, 5, 20).isoformat(),
            "updated_at": _ts(trade_day, 5, 21).isoformat(),
            "debate_id": "debate-infy-1",
            "realized_pnl": 0.0,
            "unrealized_pnl": 67.5,
            "payload": {"sector": "IT"},
        },
    )

    insert_portfolio_snapshot(
        {
            "timestamp": _ts(trade_day, 3, 30),
            "cash": 100000.0,
            "equity": 100000.0,
            "realized_pnl": 0.0,
            "unrealized_pnl": 0.0,
            "day_pnl": 0.0,
            "open_positions": 0,
            "gross_exposure": 0.0,
            "net_exposure": 0.0,
            "payload": {"reason": "open"},
        }
    )
    insert_portfolio_snapshot(
        {
            "timestamp": _ts(trade_day, 3, 40),
            "cash": 74900.0,
            "equity": 100080.0,
            "realized_pnl": 0.0,
            "unrealized_pnl": 80.0,
            "day_pnl": 80.0,
            "open_positions": 1,
            "gross_exposure": 25180.0,
            "net_exposure": 25180.0,
            "payload": {"reason": "post_fill"},
        }
    )
    insert_portfolio_snapshot(
        {
            "timestamp": _ts(trade_day, 5, 25),
            "cash": 92945.0,
            "equity": 100577.5,
            "realized_pnl": 510.0,
            "unrealized_pnl": 67.5,
            "day_pnl": 577.5,
            "open_positions": 1,
            "gross_exposure": 7592.5,
            "net_exposure": 7592.5,
            "payload": {"reason": "run_once"},
        }
    )

    upsert_signal_snapshot(
        {
            "symbol": "RELIANCE",
            "generated_at": _ts(trade_day, 3, 35),
            "technical": {"score": 0.72, "macd_state": "bull_cross", "rsi_14": 64.0},
            "sentiment": {"score": 0.66, "most_recent_brief_id": "headline-rel-1"},
            "fundamentals": {"sector": "Energy", "day_change_pct": 1.8},
            "event_type": "news",
            "last_price": 2510.0,
            "position_qty": 0,
            "last_brief_id": "headline-rel-1",
            "last_debate_id": "debate-rel-1",
            "trigger_state": "triggered",
            "payload": {"freshness": "fresh"},
        }
    )
    upsert_signal_snapshot(
        {
            "symbol": "HDFCBANK",
            "generated_at": _ts(trade_day, 4, 6),
            "technical": {"score": -0.24, "macd_state": "neutral", "rsi_14": 42.0},
            "sentiment": {"score": -0.51, "most_recent_brief_id": "headline-hdfc-1"},
            "fundamentals": {"sector": "Financials", "day_change_pct": -0.9},
            "event_type": "news",
            "last_price": 1650.0,
            "position_qty": 0,
            "last_brief_id": "headline-hdfc-1",
            "last_debate_id": "debate-hdfc-1",
            "trigger_state": "vetoed",
            "payload": {"freshness": "fresh"},
        }
    )
    upsert_signal_snapshot(
        {
            "symbol": "INFY",
            "generated_at": _ts(trade_day, 5, 22),
            "technical": {"score": 0.31, "macd_state": "bull_cross", "rsi_14": 58.0},
            "sentiment": {"score": 0.0, "most_recent_brief_id": None},
            "fundamentals": {"sector": "IT", "day_change_pct": 0.6},
            "event_type": "indicator",
            "last_price": 1518.5,
            "position_qty": 5,
            "last_brief_id": None,
            "last_debate_id": "debate-infy-1",
            "trigger_state": "open_position",
            "payload": {"freshness": "fresh"},
        }
    )

    events = [
        {"event_type": "trigger", "level": "info", "symbol": "RELIANCE", "debate_id": None, "trade_id": None, "created_at": _ts(trade_day, 3, 35), "payload": {"kind": "news", "headline_id": "headline-rel-1"}},
        {"event_type": "debate_started", "level": "info", "symbol": "RELIANCE", "debate_id": "debate-rel-1", "trade_id": None, "created_at": _ts(trade_day, 3, 36), "payload": {"kind": "news"}},
        {"event_type": "debate_completed", "level": "info", "symbol": "RELIANCE", "debate_id": "debate-rel-1", "trade_id": None, "created_at": _ts(trade_day, 3, 38), "payload": {"decision": "BUY"}},
        {"event_type": "fill", "level": "info", "symbol": "RELIANCE", "debate_id": "debate-rel-1", "trade_id": "trade-rel-entry", "created_at": _ts(trade_day, 3, 39), "payload": {"mode": "paper"}},
        {"event_type": "exit", "level": "info", "symbol": "RELIANCE", "debate_id": "debate-rel-1", "trade_id": "trade-rel-exit", "created_at": _ts(trade_day, 5, 10), "payload": {"reason": "target"}},
        {"event_type": "trigger", "level": "info", "symbol": "HDFCBANK", "debate_id": None, "trade_id": None, "created_at": _ts(trade_day, 4, 6), "payload": {"kind": "news", "headline_id": "headline-hdfc-1"}},
        {"event_type": "risk_veto", "level": "warning", "symbol": "HDFCBANK", "debate_id": "debate-hdfc-1", "trade_id": None, "created_at": _ts(trade_day, 4, 8), "payload": {"rule": "correlation_cap", "reason": "Correlation too high"}},
        {"event_type": "fallback", "level": "warning", "symbol": None, "debate_id": "debate-hdfc-1", "trade_id": None, "created_at": _ts(trade_day, 4, 8), "payload": {"tool": "correlation_check", "provider": "pytrends-degraded"}},
        {"event_type": "error", "level": "error", "symbol": None, "debate_id": "debate-hdfc-1", "trade_id": None, "created_at": _ts(trade_day, 4, 9), "payload": {"message": "provider timeout"}},
        {"event_type": "command", "level": "warning", "symbol": None, "debate_id": None, "trade_id": None, "created_at": _ts(trade_day, 6, 0), "payload": {"action": "pause", "source": "telegram"}},
        {"event_type": "command", "level": "info", "symbol": None, "debate_id": None, "trade_id": None, "created_at": _ts(trade_day, 6, 5), "payload": {"action": "resume", "source": "telegram"}},
        {"event_type": "kill_switch", "level": "warning", "symbol": None, "debate_id": None, "trade_id": None, "created_at": _ts(trade_day, 6, 15), "payload": {"action": "kill", "source": "telegram"}},
    ]
    for event in events:
        insert_system_event({"source": "orchestrator", **event})

    stale_seen_at = now - timedelta(minutes=15)
    fresh_seen_at = now - timedelta(seconds=30)
    upsert_service_heartbeat({"service": "orchestrator", "status": "ok", "last_seen_at": fresh_seen_at, "payload": {"fresh_for_seconds": 600, "halt_new_entries": False, "halted_reason": None, "paused": False}})
    upsert_service_heartbeat({"service": "news_poller", "status": "ok", "last_seen_at": fresh_seen_at, "payload": {"fresh_for_seconds": 600, "headline_id": "headline-hdfc-1"}})
    upsert_service_heartbeat({"service": "deep_pass_worker", "status": "ok", "last_seen_at": fresh_seen_at, "payload": {"fresh_for_seconds": 600, "briefs_generated": 2}})
    upsert_service_heartbeat({"service": "debate_graph", "status": "ok", "last_seen_at": fresh_seen_at, "payload": {"fresh_for_seconds": 600, "last_debate_id": "debate-hdfc-1"}})
    upsert_service_heartbeat({"service": "tool_registry", "status": "degraded", "last_seen_at": fresh_seen_at, "payload": {"fresh_for_seconds": 600, "tool": "correlation_check", "error": "provider timeout"}})
    upsert_service_heartbeat({"service": "telegram_bot", "status": "ok", "last_seen_at": fresh_seen_at, "payload": {"fresh_for_seconds": 600, "configured": True}})
    upsert_service_heartbeat({"service": "dashboard_refresh", "status": "degraded", "last_seen_at": stale_seen_at, "payload": {"fresh_for_seconds": 300, "reason": "stale fixture"}})

    return {"trade_day": trade_day.isoformat(), "headline_ids": ["headline-rel-1", "headline-hdfc-1"]}
