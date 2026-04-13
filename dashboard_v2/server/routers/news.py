from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, Query

from dashboard_v2.server.deps import get_db
from src.dashboard.queries import load_news, load_news_sources

router = APIRouter()


@router.get("/news")
def get_news(
    symbol: str | None = Query(None),
    limit: int = Query(50, ge=1, le=500),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    return load_news(conn, symbol=symbol, limit=limit)


@router.get("/news/sources")
def get_news_sources(conn: sqlite3.Connection = Depends(get_db)) -> list[dict[str, Any]]:
    return load_news_sources(conn)
