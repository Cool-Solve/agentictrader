from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, Query

from dashboard_v2.server.deps import get_db
from src.dashboard.queries import load_lineage

router = APIRouter()


@router.get("/lineage")
def get_lineage(
    headline_id: str | None = Query(None),
    brief_id: str | None = Query(None),
    symbol: str | None = Query(None),
    debate_id: str | None = Query(None),
    trade_id: str | None = Query(None),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return load_lineage(
        conn,
        headline_id=headline_id,
        brief_id=brief_id,
        symbol=symbol,
        debate_id=debate_id,
        trade_id=trade_id,
    )
