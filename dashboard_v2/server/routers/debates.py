from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from dashboard_v2.server.deps import get_db
from src.dashboard.queries import load_debate, load_debate_summaries

router = APIRouter()


class TriggerRequest(BaseModel):
    symbol: str


@router.get("/debates")
def get_debates(
    symbol: str | None = Query(None),
    trade_day: date | None = Query(None, description="Filter to a specific day (IST)"),
    limit: int = Query(50, ge=1, le=500),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    return load_debate_summaries(conn, symbol=symbol, trade_day=trade_day, limit=limit)


@router.get("/debates/{debate_id}")
def get_debate_detail(debate_id: str, conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    result = load_debate(conn, debate_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Debate {debate_id} not found")
    return result


@router.post("/debates/trigger")
def trigger_debate(body: TriggerRequest, conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    """Record a manual debate trigger event. The orchestrator picks this up on its next poll."""
    symbol = body.symbol.strip().upper()
    if not symbol:
        raise HTTPException(status_code=400, detail="Symbol is required")

    event_id = str(uuid4())
    now = datetime.now(UTC).isoformat()
    import json
    conn.execute(
        """INSERT INTO system_events (id, source, event_type, level, symbol, debate_id, trade_id, created_at, payload)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (event_id, "dashboard", "trigger", "info", symbol, None, None, now,
         json.dumps({"kind": "manual", "source": "dashboard_v2", "symbol": symbol})),
    )
    conn.commit()
    return {"ok": True, "symbol": symbol, "event_id": event_id, "message": f"Manual debate triggered for {symbol}"}
