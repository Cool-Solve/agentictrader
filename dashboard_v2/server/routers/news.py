from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, Query

from dashboard_v2.server.deps import get_db
from src.dashboard.queries import load_news_page, load_news_sources

router = APIRouter()


@router.get("/news")
def get_news(
    symbol: str | None = Query(None),
    source: str | None = Query(None),
    status: str | None = Query(None),
    q: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    all_items: bool = Query(False),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return load_news_page(
        conn,
        symbol=symbol,
        source=source,
        status_filter=status,
        query_text=q,
        page=page,
        page_size=page_size,
        all_items=all_items,
    )


@router.get("/news/sources")
def get_news_sources(
    symbol: str | None = Query(None),
    source: str | None = Query(None),
    status: str | None = Query(None),
    q: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    all_items: bool = Query(False),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    return load_news_sources(
        conn,
        symbol=symbol,
        source=source,
        status_filter=status,
        query_text=q,
        page=page,
        page_size=page_size,
        all_items=all_items,
    )
