from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends

from dashboard_v2.server.deps import get_db
from src.dashboard.queries import load_health

router = APIRouter()


@router.get("/health")
def get_health(conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return load_health(conn)
