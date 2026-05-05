from __future__ import annotations

from datetime import UTC, datetime
from importlib import import_module
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

ENTRY_ACTIONS = {"BUY", "SHORT"}
EXIT_ACTIONS = {"SELL", "COVER"}


def is_entry_action(action: str) -> bool:
    return action.upper() in ENTRY_ACTIONS


def is_exit_action(action: str) -> bool:
    return action.upper() in EXIT_ACTIONS


class Fill(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    symbol: str
    side: Literal["BUY", "SELL", "SHORT", "COVER"]
    quantity: int = Field(gt=0)
    price: float = Field(ge=0.0)
    brokerage: float = Field(default=0.0, ge=0.0)
    fees: float = Field(default=0.0, ge=0.0)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    mode: Literal["paper", "sandbox", "live"]
    debate_id: str
    order_id: str | None = None
    status: str = "filled"
    payload: dict[str, Any] = Field(default_factory=dict)


class ExecutionPosition(BaseModel):
    symbol: str
    side: Literal["LONG", "SHORT"]
    quantity: int = Field(gt=0)
    average_price: float = Field(ge=0.0)
    last_price: float | None = Field(default=None, ge=0.0)
    stop_loss: float | None = Field(default=None, ge=0.0)
    target: float | None = Field(default=None, ge=0.0)
    opened_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    debate_id: str | None = None
    realized_pnl: float = 0.0
    unrealized_pnl: float = 0.0
    payload: dict[str, Any] = Field(default_factory=dict)
    exit_policy: str = "hard_target"
    time_exit_minutes: float | None = None
    trail_armed_at: datetime | None = None
    active_trailing_stop: float | None = Field(default=None, ge=0.0)
    trailing_reference_at: datetime | None = None
    highest_price_since_entry: float | None = Field(default=None, ge=0.0)
    lowest_price_since_entry: float | None = Field(default=None, ge=0.0)

    def signed_quantity(self) -> int:
        return self.quantity if self.side == "LONG" else -self.quantity

    def market_value(self) -> float:
        reference_price = self.last_price if self.last_price is not None else self.average_price
        signed_quantity = self.quantity if self.side == "LONG" else -self.quantity
        return round(reference_price * signed_quantity, 6)


class PortfolioSnapshot(BaseModel):
    cash: float
    positions: list[ExecutionPosition] = Field(default_factory=list)
    current_equity: float
    start_of_day_equity: float
    realized_pnl_day: float = 0.0
    unrealized_pnl: float = 0.0
    halt_new_entries: bool = False
    halted_reason: str | None = None
    monthly_anthropic_inr: float = 0.0
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def open_positions_count(self) -> int:
        return len([position for position in self.positions if position.quantity > 0])

    def find_position(self, symbol: str) -> ExecutionPosition | None:
        normalized = symbol.upper()
        for position in self.positions:
            if position.symbol.upper() == normalized:
                return position
        return None


class RiskVeto(BaseModel):
    reason: str
    rule: Literal[
        "max_daily_loss",
        "max_positions",
        "max_position_value",
        "stop_loss_missing",
        "correlation_cap",
        "budget_exhausted",
        "event_window",
        "vix_regime",
        "paused_by_operator",
        "manual_kill",
    ]

_LAZY_EXPORTS = {
    "ExecutionOrchestrator": ("src.execution.orchestrator", "ExecutionOrchestrator"),
    "ExecutionResult": ("src.execution.orchestrator", "ExecutionResult"),
    "Trigger": ("src.execution.orchestrator", "Trigger"),
    "PaperBroker": ("src.execution.paper", "PaperBroker"),
    "RiskEngine": ("src.execution.risk", "RiskEngine"),
    "UpstoxBroker": ("src.execution.upstox_live", "UpstoxBroker"),
}


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    value = getattr(import_module(module_name), attr_name)
    globals()[name] = value
    return value

__all__ = [
    "ENTRY_ACTIONS",
    "EXIT_ACTIONS",
    "ExecutionOrchestrator",
    "ExecutionPosition",
    "ExecutionResult",
    "Fill",
    "PaperBroker",
    "PortfolioSnapshot",
    "RiskEngine",
    "RiskVeto",
    "Trigger",
    "UpstoxBroker",
    "is_entry_action",
    "is_exit_action",
]
