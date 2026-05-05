from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from src.data.upstox_client import Position
from src.signals.base import FundamentalsView, SentimentView, TechnicalView
from src.tools.base import ToolResult


class GlobalCue(BaseModel):
    last: float
    previous_close: float
    change_pct: float


class GlobalCues(BaseModel):
    cues: dict[str, GlobalCue] = Field(default_factory=dict)


class FiiDiiSnapshot(BaseModel):
    trade_date: str
    records: list[dict[str, Any]] = Field(default_factory=list)


class AnalystCase(BaseModel):
    thesis: str
    confidence: float = Field(ge=0.0, le=1.0)
    key_points: list[str] = Field(default_factory=list)


class ResearchSummary(BaseModel):
    summary: str
    catalysts: list[str] = Field(default_factory=list)
    watchouts: list[str] = Field(default_factory=list)


class RiskVerdict(BaseModel):
    allowed: bool
    summary: str
    reasons: list[str] = Field(default_factory=list)
    flagged_correlations: list[str] = Field(default_factory=list)
    portfolio_risk_pct: float | None = Field(default=None, ge=0.0)
    suggested_size_pct: float | None = Field(default=None, ge=0.0, le=1.0)


class DebateTurn(BaseModel):
    node: str
    message: str
    tool_names: list[str] = Field(default_factory=list)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    model: str
    parse_retries: int = 0


DebateStatus = Literal["running", "completed", "failed", "cancelled"]
MonitorDatapointName = Literal[
    "quote",
    "technical_1m",
    "technical_5m",
    "sentiment",
    "fundamentals",
    "india_vix",
    "put_call_ratio",
    "options_chain_snapshot",
    "delivery_percentage",
    "fii_dii_flows",
    "economic_calendar",
    "corporate_actions",
    "news_delta",
]


class MonitorDatapointRequest(BaseModel):
    name: MonitorDatapointName
    cadence_seconds: int | None = Field(default=None, ge=15, le=3600)
    note: str | None = None


class MonitorCondition(BaseModel):
    kind: Literal["numeric_gte", "numeric_lte", "field_equals", "field_not_equals", "new_brief"]
    datapoint: MonitorDatapointName
    field_path: str | None = None
    value: float | str | bool | None = None
    note: str | None = None


class MonitorPlan(BaseModel):
    objective: str
    duration_minutes: int = Field(default=15, ge=1, le=1440)
    base_cadence_seconds: int = Field(default=30, ge=15, le=3600)
    datapoints: list[MonitorDatapointRequest] = Field(default_factory=list)
    conditions: list[MonitorCondition] = Field(default_factory=list)
    note: str | None = None


class MonitorEvidencePoint(BaseModel):
    latest: Any
    first: Any | None = None
    min_value: float | None = None
    max_value: float | None = None
    sample_count: int = 0
    last_sampled_at: datetime | None = None


class MonitorEvidenceSummary(BaseModel):
    monitor_plan_id: str | None = None
    objective: str
    started_at: datetime
    ended_at: datetime
    status: Literal["condition_hit", "timeout", "cancelled", "replaced", "manual"]
    triggered_condition: MonitorCondition | None = None
    datapoints: dict[str, MonitorEvidencePoint] = Field(default_factory=dict)
    new_headline_ids: list[str] = Field(default_factory=list)
    total_samples: int = 0


class TradeDecision(BaseModel):
    action: Literal["BUY", "SELL", "SHORT", "COVER", "HOLD"]
    symbol: str
    quantity: int = Field(ge=0)
    entry_price: float = Field(ge=0.0)
    stop_loss: float = Field(ge=0.0)
    target: float = Field(ge=0.0)
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str
    dissenting_view: str
    debate_id: str
    monitor_plan: MonitorPlan | None = None


class PortfolioContext(BaseModel):
    total_equity: float
    start_of_day_equity: float
    day_pnl: float
    gross_exposure: float
    gross_exposure_pct: float
    cash_pct: float
    open_positions: int
    max_positions: int
    position_concentrations: dict[str, float] = Field(default_factory=dict)


class DebateInput(BaseModel):
    symbol: str
    technical: TechnicalView
    sentiment: SentimentView
    fundamentals: FundamentalsView
    positions: list[Position] = Field(default_factory=list)
    cash: float
    vix: float = Field(ge=0.0)
    fii_dii_today: FiiDiiSnapshot
    global_cues: GlobalCues
    triggered_by: Literal["news", "indicator", "risk_check", "manual", "monitor"]
    trigger_context: dict[str, Any] = Field(default_factory=dict)
    portfolio_context: PortfolioContext | None = None


class DebateState(DebateInput):
    debate_id: str = Field(default_factory=lambda: str(uuid4()))
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    status: DebateStatus = "running"
    failure_reason: str | None = None
    bull_case: str | None = None
    bear_case: str | None = None
    researcher_notes: str | None = None
    risk_verdict: RiskVerdict | None = None
    decision: TradeDecision | None = None
    transcript: list[DebateTurn] = Field(default_factory=list)
    tool_calls: list[ToolResult] = Field(default_factory=list)
    memory_synced_at: datetime | None = None
    memory_sync_last_attempt_at: datetime | None = None
    memory_sync_last_error: str | None = None
    memory_sync_attempts: int = 0

    @classmethod
    def from_input(
        cls,
        debate_input: DebateInput,
        *,
        debate_id: str | None = None,
        created_at: datetime | None = None,
    ) -> DebateState:
        payload = debate_input.model_dump(mode="python")
        if debate_id is not None:
            payload["debate_id"] = debate_id
        if created_at is not None:
            payload["created_at"] = created_at
        return cls.model_validate(payload)

    def transcript_summary(self) -> str:
        parts = [f"{turn.node}: {turn.message}" for turn in self.transcript]
        if self.decision is not None:
            parts.append(
                f"Final decision: {self.decision.action} {self.decision.symbol} qty={self.decision.quantity} "
                f"entry={self.decision.entry_price} stop={self.decision.stop_loss} target={self.decision.target}"
            )
            if self.decision.monitor_plan is not None:
                parts.append(f"Monitor objective: {self.decision.monitor_plan.objective}")
        return "\n".join(parts)
