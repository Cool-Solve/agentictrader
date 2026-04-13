from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from src.agents.state import TradeDecision
from src.config import settings
from src.llm.clients import get_primary_llm
from src.signals import TechnicalView
from src.tools.macro import economic_calendar
from src.tools.risk_lenses import correlation_check

from . import PortfolioSnapshot, RiskVeto, is_entry_action

IST = ZoneInfo("Asia/Kolkata")
LLM_PRICING_USD_PER_MILLION = {
    "anthropic": {"input": 3.0, "output": 15.0},
    "fireworks": {"input": 0.99, "output": 4.94},
}
USD_TO_INR = 85.0


def estimate_llm_spend_inr() -> float:
    usage = get_primary_llm().usage_counter.snapshot()
    pricing = LLM_PRICING_USD_PER_MILLION.get(settings.llm_provider, LLM_PRICING_USD_PER_MILLION["anthropic"])
    input_cost_usd = (usage["input_tokens"] / 1_000_000) * float(pricing["input"])
    output_cost_usd = (usage["output_tokens"] / 1_000_000) * float(pricing["output"])
    return round((input_cost_usd + output_cost_usd) * USD_TO_INR, 6)


def estimate_anthropic_spend_inr() -> float:
    return estimate_llm_spend_inr()


def _parse_scheduled_at(record: dict[str, Any]) -> datetime | None:
    raw = record.get("scheduled_at")
    if not raw:
        return None
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None


def _is_high_impact(record: dict[str, Any]) -> bool:
    text = str(record.get("impact") or record.get("importance") or "").strip().lower()
    return text in {"high", "high impact", "high-impact"}


def is_mean_reversion_entry(decision: TradeDecision, technical: TechnicalView | None) -> bool:
    if technical is None or not is_entry_action(decision.action):
        return False
    if decision.action == "BUY":
        return technical.rsi_14 <= 35 and technical.ema_stack != "bullish"
    if decision.action == "SHORT":
        return technical.rsi_14 >= 65 and technical.ema_stack != "bearish"
    return False


class RiskEngine:
    def __init__(
        self,
        *,
        max_positions: int = 5,
        max_daily_loss_pct: float = 0.02,
        monthly_budget_inr: float = 3500.0,
        max_position_inr: float | None = None,
        correlation_threshold: float = 0.7,
        vix_regime_limit: float = 20.0,
        correlation_checker: Any = correlation_check,
        calendar_fetcher: Any = economic_calendar,
        spend_provider: Any = estimate_llm_spend_inr,
        now_provider: Any = None,
    ) -> None:
        self.max_positions = max_positions
        self.max_daily_loss_pct = max_daily_loss_pct
        self.monthly_budget_inr = monthly_budget_inr
        configured_position_cap = settings.MAX_POSITION_INR if max_position_inr is None else max_position_inr
        self.max_position_inr = max(0.0, float(configured_position_cap))
        self.correlation_threshold = correlation_threshold
        self.vix_regime_limit = vix_regime_limit
        self.correlation_checker = correlation_checker
        self.calendar_fetcher = calendar_fetcher
        self.spend_provider = spend_provider
        self.now_provider = now_provider or (lambda: datetime.now(UTC))

    def _entry_only(self, decision: TradeDecision) -> bool:
        return is_entry_action(decision.action) and decision.quantity > 0

    def _projected_position_value(self, decision: TradeDecision, portfolio: PortfolioSnapshot) -> float:
        existing = portfolio.find_position(decision.symbol)
        current_quantity = 0
        if existing is not None:
            if decision.action == "BUY" and existing.side == "LONG":
                current_quantity = existing.quantity
            elif decision.action == "SHORT" and existing.side == "SHORT":
                current_quantity = existing.quantity
        return round(abs((current_quantity + decision.quantity) * decision.entry_price), 6)

    def check(
        self,
        decision: TradeDecision,
        portfolio: PortfolioSnapshot,
        *,
        technical: TechnicalView | None = None,
        now: datetime | None = None,
        vix: float | None = None,
    ) -> RiskVeto | None:
        if decision.action == "HOLD" or decision.quantity <= 0:
            return None

        if portfolio.halt_new_entries and self._entry_only(decision):
            if portfolio.halted_reason == "budget_exhausted":
                return RiskVeto(reason="Monthly LLM budget is exhausted.", rule="budget_exhausted")
            return RiskVeto(reason="Daily drawdown kill-switch is active.", rule="max_daily_loss")

        if portfolio.start_of_day_equity > 0:
            drawdown = (portfolio.start_of_day_equity - portfolio.current_equity) / portfolio.start_of_day_equity
            if drawdown >= self.max_daily_loss_pct and self._entry_only(decision):
                return RiskVeto(
                    reason=(
                        f"Current equity drawdown {drawdown:.2%} breached the "
                        f"{self.max_daily_loss_pct:.2%} daily loss cap."
                    ),
                    rule="max_daily_loss",
                )

        if self._entry_only(decision):
            existing = portfolio.find_position(decision.symbol)
            if existing is None and portfolio.open_positions_count() >= self.max_positions:
                return RiskVeto(reason=f"Open positions already at cap ({self.max_positions}).", rule="max_positions")

        if self._entry_only(decision) and self.max_position_inr > 0:
            projected_value = self._projected_position_value(decision, portfolio)
            if projected_value > self.max_position_inr:
                return RiskVeto(
                    reason=(
                        f"Projected position value ₹{projected_value:.2f} exceeds the "
                        f"₹{self.max_position_inr:.0f} cap."
                    ),
                    rule="max_position_value",
                )

        if self._entry_only(decision) and decision.stop_loss <= 0:
            return RiskVeto(reason="Every new entry must include a stop loss.", rule="stop_loss_missing")

        monthly_spend = max(float(portfolio.monthly_anthropic_inr), float(self.spend_provider()))
        if self._entry_only(decision) and monthly_spend > self.monthly_budget_inr:
            return RiskVeto(
                reason=f"Estimated LLM spend ₹{monthly_spend:.2f} exceeds the ₹{self.monthly_budget_inr:.0f} cap.",
                rule="budget_exhausted",
            )

        if self._entry_only(decision) and portfolio.positions:
            result = self.correlation_checker(decision.symbol, portfolio.positions)
            correlations = dict(result.value.get("correlations", {})) if hasattr(result, "value") else {}
            flagged = [
                symbol
                for symbol, value in correlations.items()
                if float(value) > self.correlation_threshold
            ]
            if flagged:
                worst = max(float(correlations[symbol]) for symbol in flagged)
                return RiskVeto(
                    reason=f"Candidate trade correlates too closely with {', '.join(flagged)} (worst={worst:.2f}).",
                    rule="correlation_cap",
                )

        current_time = now or self.now_provider()
        if self._entry_only(decision):
            calendar_result = self.calendar_fetcher(days_ahead=1)
            records = list(calendar_result.value.get("records", [])) if hasattr(calendar_result, "value") else []
            for record in records:
                if not _is_high_impact(record):
                    continue
                scheduled_at = _parse_scheduled_at(record)
                if scheduled_at is None:
                    continue
                delta_seconds = abs((scheduled_at.astimezone(IST) - current_time.astimezone(IST)).total_seconds())
                if delta_seconds <= 15 * 60:
                    event_name = str(record.get("event") or "High-impact event")
                    return RiskVeto(
                        reason=f"{event_name} falls inside the 15-minute event blackout window.",
                        rule="event_window",
                    )

        if vix is not None:
            veto = self.check_vix_regime(decision, technical, vix)
            if veto is not None:
                return veto

        return None

    def check_vix_regime(self, decision: TradeDecision, technical: TechnicalView | None, vix: float) -> RiskVeto | None:
        if self._entry_only(decision) and is_mean_reversion_entry(decision, technical) and vix > self.vix_regime_limit:
            return RiskVeto(
                reason=f"India VIX {vix:.2f} is above the mean-reversion entry limit {self.vix_regime_limit:.2f}.",
                rule="vix_regime",
            )
        return None
