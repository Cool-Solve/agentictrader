from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends

from dashboard_v2.server.deps import get_db
from src.dashboard.queries import load_tool_metrics

router = APIRouter()


@router.get("/tools")
def get_tools(conn: sqlite3.Connection = Depends(get_db)) -> list[dict[str, Any]]:
    return load_tool_metrics(conn)
