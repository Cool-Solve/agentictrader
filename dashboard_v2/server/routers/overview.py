from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends

from dashboard_v2.server.deps import get_db
from src.dashboard.queries import load_overview

router = APIRouter()


@router.get("/overview")
def get_overview(conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return load_overview(conn)
