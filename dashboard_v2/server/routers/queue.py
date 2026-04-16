from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, Query

from dashboard_v2.server.deps import get_db
from src.dashboard.queries import load_pending_queue

router = APIRouter()


@router.get("/queue")
def get_queue(
    status: str | None = Query(None, description="Filter by status"),
    symbol: str | None = Query(None, description="Filter by symbol"),
    limit: int = Query(50, ge=1, le=200),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return load_pending_queue(conn, status_filter=status, symbol=symbol, limit=limit)
