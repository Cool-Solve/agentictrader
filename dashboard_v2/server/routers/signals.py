from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends

from dashboard_v2.server.deps import get_db
from src.dashboard.queries import load_signal_details

router = APIRouter()


@router.get("/signals/{symbol}")
def get_signals(symbol: str, conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return load_signal_details(conn, symbol)
