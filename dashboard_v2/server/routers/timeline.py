from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, Query

from dashboard_v2.server.deps import get_db
from src.dashboard.queries import load_timeline

router = APIRouter()


@router.get("/timeline")
def get_timeline(
    symbol: str | None = Query(None),
    event_type: str | None = Query(None),
    level: str | None = Query(None),
    debate_id: str | None = Query(None),
    limit: int = Query(100, ge=1, le=1000),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    return load_timeline(conn, symbol=symbol, event_type=event_type, level=level, debate_id=debate_id, limit=limit)
