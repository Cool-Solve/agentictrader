from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from typing import Any

from src.agents.state import TradeDecision
from src.config import settings
from src.journal.sqlite_store import (
    delete_position,
    fetch_last_trade,
    init_db,
    insert_trade,
    list_positions,
    upsert_position,
)

from uuid import uuid4

from . import ExecutionPosition, Fill, PortfolioSnapshot


class PaperBroker:
    def __init__(
        self,
        *,
        start_cash: float = 100_000.0,
        time_provider: Any = None,
    ) -> None:
        self._time_provider = time_provider or (lambda: datetime.now(UTC))
        self._default_start_cash = float(start_cash)
        self._cash = float(start_cash)
        self._positions: dict[str, ExecutionPosition] = {}
        self._start_of_day_equity = float(start_cash)
        self._halt_new_entries = False
        self._halted_reason: str | None = None
        self._load_state()

    @property
    def mode(self) -> str:
        return "paper"

    def _connect(self) -> sqlite3.Connection:
        init_db()
        connection = sqlite3.connect(settings.trades_db_path)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA journal_mode=WAL;")
            connection.execute("PRAGMA synchronous=NORMAL;")
            connection.execute("PRAGMA busy_timeout=5000;")
        except sqlite3.DatabaseError:
            pass
        return connection

    def _load_state(self) -> None:
        init_db()
        self._positions = {}
        for payload in list_positions():
            position = ExecutionPosition.model_validate(payload)
            self._positions[position.symbol.upper()] = position

        last_trade = fetch_last_trade()
        if last_trade is not None:
            payload = dict(last_trade)
            self._cash = float(payload.get("cash_after", self._cash))
            self._start_of_day_equity = float(payload.get("portfolio_start_of_day_equity", self._start_of_day_equity))
            self._halt_new_entries = bool(payload.get("halt_new_entries", self._halt_new_entries))
            self._halted_reason = payload.get("halted_reason", self._halted_reason)

        if not self._positions and last_trade is None:
            self._cash = self._default_start_cash
            self._start_of_day_equity = self._default_start_cash

    def sync_cash(self) -> None:
        """Re-read cash from the last trade record in the DB.

        Call this periodically so that external writes (e.g. dashboard cash
        deposits/withdrawals) are picked up by the in-memory broker.
        """
        last_trade = fetch_last_trade()
        if last_trade is not None:
            self._cash = float(last_trade.get("cash_after", self._cash))

    def _slippage_fraction(self, symbol: str) -> float:
        return 0.0005 if symbol.upper() in settings.watchlist_symbols else 0.001

    def _slippage_sign(self, side: str) -> int:
        return 1 if side in {"BUY", "COVER"} else -1

    def _fill_price(self, decision: TradeDecision) -> float:
        fraction = self._slippage_fraction(decision.symbol)
        sign = self._slippage_sign(decision.action)
        return round(decision.entry_price * (1 + (sign * fraction)), 6)

    def costs(self, side: str, quantity: int, price: float) -> dict[str, float]:
        turnover = abs(quantity * price)
        brokerage = 20.0
        exchange_txn = turnover * 0.0000345
        sebi_charges = turnover * 0.000001
        gst = 0.18 * (brokerage + exchange_txn)
        stamp_duty = turnover * 0.00003 if side in {"BUY", "SHORT"} else 0.0
        stt = turnover * (0.001 if side in {"SELL", "COVER"} else 0.00025)
        fees = round(exchange_txn + sebi_charges + gst + stamp_duty + stt, 6)
        return {"brokerage": brokerage, "fees": fees, "turnover": round(turnover, 6)}

    def _position_payload(self, position: ExecutionPosition) -> dict[str, Any]:
        return position.model_dump(mode="json")

    def _persist_position(self, position: ExecutionPosition | None, *, symbol: str) -> None:
        if position is None:
            delete_position(symbol)
            return
        upsert_position(
            symbol=symbol,
            quantity=position.signed_quantity(),
            average_price=position.average_price,
            payload=self._position_payload(position),
            updated_at=position.updated_at,
        )

    def _persist_fill(self, fill: Fill, *, cash_after: float) -> None:
        payload = fill.model_dump(mode="json")
        payload["cash_after"] = round(cash_after, 6)
        payload["portfolio_start_of_day_equity"] = round(self._start_of_day_equity, 6)
        payload["halt_new_entries"] = self._halt_new_entries
        payload["halted_reason"] = self._halted_reason
        insert_trade(payload)

    def _unrealized_pnl(self, position: ExecutionPosition) -> float:
        reference_price = position.last_price if position.last_price is not None else position.average_price
        if position.side == "LONG":
            return round((reference_price - position.average_price) * position.quantity, 6)
        return round((position.average_price - reference_price) * position.quantity, 6)

    def _snapshot_unrealized_pnl(self) -> float:
        return round(sum(self._unrealized_pnl(position) for position in self._positions.values()), 6)

    def snapshot(self) -> PortfolioSnapshot:
        positions = list(self._positions.values())
        current_equity = round(self._cash + sum(position.market_value() for position in positions), 6)
        unrealized = self._snapshot_unrealized_pnl()
        realized = round(current_equity - self._start_of_day_equity - unrealized, 6)
        return PortfolioSnapshot(
            cash=round(self._cash, 6),
            positions=positions,
            current_equity=current_equity,
            start_of_day_equity=round(self._start_of_day_equity, 6),
            realized_pnl_day=realized,
            unrealized_pnl=unrealized,
            halt_new_entries=self._halt_new_entries,
            halted_reason=self._halted_reason,
        )

    def set_halt_new_entries(self, halted: bool, reason: str | None = None) -> None:
        self._halt_new_entries = halted
        self._halted_reason = reason

    def mark_to_market(self, symbol: str, last_price: float) -> PortfolioSnapshot:
        position = self._positions.get(symbol.upper())
        if position is not None:
            position.last_price = float(last_price)
            position.updated_at = self._time_provider()
            position.unrealized_pnl = self._unrealized_pnl(position)
            if position.highest_price_since_entry is None or last_price > position.highest_price_since_entry:
                position.highest_price_since_entry = last_price
            if position.lowest_price_since_entry is None or last_price < position.lowest_price_since_entry:
                position.lowest_price_since_entry = last_price
            self._persist_position(position, symbol=position.symbol)
        return self.snapshot()

    def _apply_entry(self, decision: TradeDecision, fill: Fill) -> None:
        symbol = decision.symbol.upper()
        position = self._positions.get(symbol)
        costs = self.costs(fill.side, fill.quantity, fill.price)
        total_outflow = costs["fees"] + costs["brokerage"]
        if fill.side == "BUY":
            self._cash -= (fill.quantity * fill.price) + total_outflow
            if position is None:
                position = ExecutionPosition(
                    symbol=symbol,
                    side="LONG",
                    quantity=fill.quantity,
                    average_price=fill.price,
                    last_price=fill.price,
                    stop_loss=decision.stop_loss,
                    target=decision.target,
                    opened_at=fill.timestamp,
                    updated_at=fill.timestamp,
                    debate_id=decision.debate_id,
                    highest_price_since_entry=fill.price,
                    lowest_price_since_entry=fill.price,
                )
            else:
                if position.side != "LONG":
                    raise RuntimeError(f"Cannot BUY while a SHORT paper position exists for {symbol}.")
                total_qty = position.quantity + fill.quantity
                position.average_price = round(
                    ((position.average_price * position.quantity) + (fill.price * fill.quantity)) / total_qty,
                    6,
                )
                position.quantity = total_qty
                position.last_price = fill.price
                position.stop_loss = decision.stop_loss
                position.target = decision.target
                position.updated_at = fill.timestamp
            self._positions[symbol] = position
        elif fill.side == "SHORT":
            self._cash += (fill.quantity * fill.price) - total_outflow
            if position is None:
                position = ExecutionPosition(
                    symbol=symbol,
                    side="SHORT",
                    quantity=fill.quantity,
                    average_price=fill.price,
                    last_price=fill.price,
                    stop_loss=decision.stop_loss,
                    target=decision.target,
                    opened_at=fill.timestamp,
                    updated_at=fill.timestamp,
                    debate_id=decision.debate_id,
                    highest_price_since_entry=fill.price,
                    lowest_price_since_entry=fill.price,
                )
            else:
                if position.side != "SHORT":
                    raise RuntimeError(f"Cannot SHORT while a LONG paper position exists for {symbol}.")
                total_qty = position.quantity + fill.quantity
                position.average_price = round(
                    ((position.average_price * position.quantity) + (fill.price * fill.quantity)) / total_qty,
                    6,
                )
                position.quantity = total_qty
                position.last_price = fill.price
                position.stop_loss = decision.stop_loss
                position.target = decision.target
                position.updated_at = fill.timestamp
            self._positions[symbol] = position
        else:
            raise RuntimeError(f"Unsupported entry side {fill.side}.")
        self._persist_position(position, symbol=symbol)

    def _apply_exit(self, decision: TradeDecision, fill: Fill) -> None:
        symbol = decision.symbol.upper()
        position = self._positions.get(symbol)
        if position is None:
            raise RuntimeError(f"No paper position exists for {symbol}.")
        if fill.quantity > position.quantity:
            raise RuntimeError(f"Exit quantity {fill.quantity} exceeds open position {position.quantity} for {symbol}.")

        costs = self.costs(fill.side, fill.quantity, fill.price)
        total_outflow = costs["fees"] + costs["brokerage"]
        realized_move = (
            (fill.price - position.average_price) * fill.quantity
            if position.side == "LONG"
            else (position.average_price - fill.price) * fill.quantity
        )
        position.realized_pnl = round(position.realized_pnl + realized_move - total_outflow, 6)
        remaining = position.quantity - fill.quantity

        if fill.side == "SELL":
            if position.side != "LONG":
                raise RuntimeError(f"Cannot SELL a SHORT paper position for {symbol}.")
            self._cash += (fill.quantity * fill.price) - total_outflow
        elif fill.side == "COVER":
            if position.side != "SHORT":
                raise RuntimeError(f"Cannot COVER a LONG paper position for {symbol}.")
            self._cash -= (fill.quantity * fill.price) + total_outflow
        else:
            raise RuntimeError(f"Unsupported exit side {fill.side}.")

        if remaining <= 0:
            self._positions.pop(symbol, None)
            self._persist_position(None, symbol=symbol)
            return

        position.quantity = remaining
        position.last_price = fill.price
        position.updated_at = fill.timestamp
        position.unrealized_pnl = self._unrealized_pnl(position)
        self._positions[symbol] = position
        self._persist_position(position, symbol=symbol)

    def place(self, decision: TradeDecision) -> Fill:
        if decision.action == "HOLD" or decision.quantity <= 0:
            raise RuntimeError("PaperBroker.place only accepts executable TradeDecision values.")

        timestamp = self._time_provider()
        fill_price = self._fill_price(decision)
        costs = self.costs(decision.action, decision.quantity, fill_price)
        fill = Fill(
            symbol=decision.symbol.upper(),
            side=decision.action,
            quantity=decision.quantity,
            price=fill_price,
            brokerage=costs["brokerage"],
            fees=costs["fees"],
            timestamp=timestamp,
            mode="paper",
            debate_id=decision.debate_id,
            payload={
                "entry_price": decision.entry_price,
                "stop_loss": decision.stop_loss,
                "target": decision.target,
                "confidence": decision.confidence,
            },
        )

        if decision.action in {"BUY", "SHORT"}:
            self._apply_entry(decision, fill)
        else:
            self._apply_exit(decision, fill)

        self._persist_fill(fill, cash_after=self._cash)
        return fill

    def adjust_cash(self, amount: float, *, reason: str = "manual_adjustment", event_id: str | None = None) -> float:
        """Add or remove cash from the portfolio.

        Args:
            amount: Positive to deposit, negative to withdraw.
            reason: Human-readable reason for the adjustment.
            event_id: Optional system_event id that triggered this adjustment.

        Returns:
            The new cash balance after the adjustment.

        Raises:
            ValueError: If a withdrawal would make cash negative.
        """
        if amount < 0 and (self._cash + amount) < 0:
            raise ValueError(f"Insufficient cash: have {self._cash:.2f}, tried to withdraw {abs(amount):.2f}")

        self._cash = round(self._cash + amount, 6)
        side = "DEPOSIT" if amount >= 0 else "WITHDRAW"
        now = self._time_provider()
        payload: dict[str, Any] = {
            "id": str(uuid4()),
            "symbol": "_CASH",
            "side": side,
            "quantity": 1,
            "price": round(abs(amount), 6),
            "brokerage": 0.0,
            "fees": 0.0,
            "timestamp": now.isoformat(),
            "mode": "paper",
            "debate_id": None,
            "cash_after": round(self._cash, 6),
            "portfolio_start_of_day_equity": round(self._start_of_day_equity, 6),
            "halt_new_entries": self._halt_new_entries,
            "halted_reason": self._halted_reason,
            "adjustment_amount": round(amount, 6),
            "reason": reason,
            "event_id": event_id,
        }
        insert_trade(payload)
        return self._cash

    def flatten_all(self, reason: str = "flatten_all") -> list[Fill]:
        fills: list[Fill] = []
        for symbol in sorted(list(self._positions)):
            position = self._positions[symbol]
            price = position.last_price if position.last_price is not None else position.average_price
            decision = TradeDecision(
                action="SELL" if position.side == "LONG" else "COVER",
                symbol=position.symbol,
                quantity=position.quantity,
                entry_price=price,
                stop_loss=position.stop_loss or 0.0,
                target=position.target or 0.0,
                confidence=1.0,
                reasoning=reason,
                dissenting_view="system flatten",
                debate_id=position.debate_id or "system",
            )
            fills.append(self.place(decision))
        return fills

