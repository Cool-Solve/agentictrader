from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field


class KpiCard(BaseModel):
    label: str
    value: str
    subtitle: str | None = None
    link_target: str | None = None


class HeartbeatStatusView(BaseModel):
    service: str
    status: str
    last_seen_at: datetime
    stale: bool
    fresh_for_seconds: int
    payload: dict[str, Any] = Field(default_factory=dict)


class NewsSourceStatusView(BaseModel):
    source: str
    kind: str
    service: str | None = None
    status: str
    stale: bool = False
    check_interval_seconds: int
    last_checked_at: datetime | None = None
    next_check_at: datetime | None = None
    last_successful_ingest_at: datetime | None = None
    headline_count: int = 0
    message: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class WatchlistRowView(BaseModel):
    symbol: str
    generated_at: datetime | None = None
    technical_score: float | None = None
    sentiment_score: float | None = None
    sector: str | None = None
    last_price: float | None = None
    position_qty: int = 0
    last_brief_id: str | None = None
    last_debate_id: str | None = None
    last_event_type: str | None = None
    freshness_state: str = "unknown"
    trigger_state: str | None = None
    halted_reason: str | None = None
    pending_action_id: str | None = None
    pending_action_status: str | None = None
    pending_action_mode: str | None = None
    next_check_at: datetime | None = None
    monitor_plan_id: str | None = None
    monitor_status: str | None = None
    monitor_objective: str | None = None
    monitor_next_check_at: datetime | None = None
    monitor_expires_at: datetime | None = None
    signals_link: str | None = None
    news_link: str | None = None
    lineage_link: str | None = None
    timeline_link: str | None = None
    debate_link: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class SignalSnapshotView(BaseModel):
    symbol: str
    generated_at: datetime
    technical: dict[str, Any] | None = None
    sentiment: dict[str, Any] | None = None
    fundamentals: dict[str, Any] | None = None
    last_brief_id: str | None = None
    last_debate_id: str | None = None
    trigger_state: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class ToolMetricView(BaseModel):
    name: str
    calls: int
    error_count: int
    cache_hits: int
    avg_duration_ms: float
    providers: list[str] = Field(default_factory=list)


class DebateSummaryView(BaseModel):
    debate_id: str
    symbol: str
    created_at: datetime
    decision_action: str | None = None
    confidence: float | None = None
    reasoning: str | None = None
    transcript_count: int = 0
    payload: dict[str, Any] = Field(default_factory=dict)


class PaperTransactionRowView(BaseModel):
    id: str
    timestamp: datetime
    symbol: str
    side: str
    transaction_type: str
    quantity: int
    price: float
    gross_value: float
    brokerage: float = 0.0
    fees: float = 0.0
    charges: float = 0.0
    net_cash_effect: float
    cash_after: float | None = None
    status: str = "filled"
    mode: str = "paper"
    debate_id: str | None = None
    reason: str | None = None
    reason_source: str | None = None


class UpstoxConnectionStatusView(BaseModel):
    status: str
    connected: bool
    stale: bool
    last_checked_at: datetime | None = None
    fresh_for_seconds: int = 0
    auth_source: str | None = None
    transport: str | None = None
    endpoint: str | None = None
    failure_kind: str | None = None
    message: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class ManualDebateRunView(BaseModel):
    request_id: str
    symbol: str
    requested_at: datetime
    updated_at: datetime
    status: str
    debate_id: str | None = None
    decision_action: str | None = None
    decision_label: str | None = None
    confidence: float | None = None
    reasoning: str | None = None
    transcript_count: int = 0
    note: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


def parse_datetime(value: Any) -> datetime | None:
    if value in {None, ""}:
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC)
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(UTC)
