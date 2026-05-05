from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from dashboard_v2.server.deps import get_db
from src.dashboard.queries import load_portfolio

router = APIRouter()


@router.get("/portfolio")
def get_portfolio(conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return load_portfolio(conn)


class CashAdjustmentRequest(BaseModel):
    amount: float = Field(gt=0)
    type: Literal["deposit", "withdraw"]
    note: str = ""


@router.post("/portfolio/adjust-cash")
def adjust_cash(body: CashAdjustmentRequest, conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    signed_amount = body.amount if body.type == "deposit" else -body.amount
    now = datetime.now(UTC).isoformat()
    trade_id = str(uuid4())

    # Read current cash from the last trade record (same source PaperBroker uses)
    last_row = conn.execute("SELECT payload FROM trades ORDER BY timestamp DESC LIMIT 1").fetchone()
    current_cash = 100_000.0
    start_of_day_equity = 100_000.0
    halt_new_entries = False
    halted_reason = None
    if last_row is not None:
        last_payload = json.loads(last_row["payload"]) if isinstance(last_row["payload"], str) else last_row["payload"]
        current_cash = float(last_payload.get("cash_after", current_cash))
        start_of_day_equity = float(last_payload.get("portfolio_start_of_day_equity", start_of_day_equity))
        halt_new_entries = bool(last_payload.get("halt_new_entries", False))
        halted_reason = last_payload.get("halted_reason")

    new_cash = round(current_cash + signed_amount, 6)
    if new_cash < 0:
        from fastapi import HTTPException
        raise HTTPException(
            status_code=400,
            detail=f"Insufficient cash: have Rs {current_cash:.2f}, tried to withdraw Rs {body.amount:.2f}",
        )

    side = "DEPOSIT" if body.type == "deposit" else "WITHDRAW"
    trade_payload = {
        "id": trade_id,
        "symbol": "_CASH",
        "side": side,
        "quantity": 1,
        "price": round(body.amount, 6),
        "brokerage": 0.0,
        "fees": 0.0,
        "timestamp": now,
        "mode": "paper",
        "debate_id": None,
        "cash_after": new_cash,
        "portfolio_start_of_day_equity": round(start_of_day_equity, 6),
        "halt_new_entries": halt_new_entries,
        "halted_reason": halted_reason,
        "adjustment_amount": round(signed_amount, 6),
        "reason": body.note or f"dashboard_{body.type}",
    }

    # Write synthetic trade record (PaperBroker loads cash from this on restart)
    conn.execute(
        """INSERT INTO trades (id, symbol, side, quantity, price, brokerage, timestamp, mode, debate_id, payload)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (trade_id, "_CASH", side, 1, round(body.amount, 6), 0.0, now, "paper", None, json.dumps(trade_payload)),
    )

    # Read latest snapshot to derive equity and exposure values
    snap_row = conn.execute("SELECT * FROM portfolio_snapshots ORDER BY timestamp DESC LIMIT 1").fetchone()
    if snap_row is not None:
        old_equity = float(snap_row["equity"])
        old_cash = float(snap_row["cash"])
        new_equity = round(old_equity + signed_amount, 6)
        conn.execute(
            """INSERT INTO portfolio_snapshots
            (timestamp, cash, equity, realized_pnl, unrealized_pnl, day_pnl, open_positions, gross_exposure, net_exposure, payload)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                now, new_cash, new_equity,
                float(snap_row["realized_pnl"]), float(snap_row["unrealized_pnl"]),
                float(snap_row["day_pnl"]),
                int(snap_row["open_positions"]),
                float(snap_row["gross_exposure"]), float(snap_row["net_exposure"]),
                json.dumps({"reason": f"cash_{body.type}", "adjustment": signed_amount}),
            ),
        )

    # Audit log in system_events
    conn.execute(
        """INSERT INTO system_events (id, source, event_type, level, symbol, debate_id, trade_id, created_at, payload)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (str(uuid4()), "dashboard", "command", "info", None, None, trade_id, now,
         json.dumps({"command": "adjust_cash", "type": body.type, "amount": signed_amount, "new_cash": new_cash, "note": body.note})),
    )

    conn.commit()
    return {"ok": True, "type": body.type, "amount": body.amount, "new_cash": new_cash}
