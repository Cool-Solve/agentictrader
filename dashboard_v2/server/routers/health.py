from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from dashboard_v2.server.deps import get_db
from src.dashboard.queries import load_health
from src.data.upstox_auth import (
    build_authorize_url,
    exchange_code_for_access_token,
    token_file_path,
    verify_access_token,
    write_access_token,
)

router = APIRouter()


@router.get("/health")
def get_health(conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return load_health(conn)


@router.get("/health/gaps")
def get_news_backfill_gaps(
    conn: sqlite3.Connection = Depends(get_db),
    days: int = 7,
) -> dict[str, Any]:
    days = max(1, min(days, 30))
    since = (datetime.now(UTC) - timedelta(days=days)).isoformat()
    rows = conn.execute(
        """
        SELECT created_at, payload
        FROM system_events
        WHERE source = 'news_pipeline'
          AND event_type = 'news_backfill_gap'
          AND created_at >= ?
        ORDER BY created_at DESC
        LIMIT 200
        """,
        (since,),
    ).fetchall()
    gaps: list[dict[str, Any]] = []
    for row in rows:
        try:
            payload = json.loads(row["payload"]) if row["payload"] else {}
        except (TypeError, ValueError):
            payload = {}
        gaps.append(
            {
                "created_at": row["created_at"],
                "source": payload.get("source"),
                "gap_seconds": payload.get("gap_seconds"),
                "inserted": payload.get("inserted"),
                "strategy": payload.get("strategy"),
                "error": payload.get("error"),
            }
        )
    return {"gaps": gaps, "days": days}


class UpstoxAuthUrlResponse(BaseModel):
    authorize_url: str
    state: str
    token_file_path: str


class UpstoxTokenExchangeRequest(BaseModel):
    code: str | None = None
    redirect_url: str | None = None


class UpstoxTokenExchangeResponse(BaseModel):
    ok: bool
    token_path: str
    token_verified: bool
    verified_user_id: str | None = None
    auth_source: str
    event_id: str
    message: str


def _extract_auth_code(request: UpstoxTokenExchangeRequest) -> str:
    if request.code and request.code.strip():
        return request.code.strip()
    if request.redirect_url and request.redirect_url.strip():
        parsed = urlparse(request.redirect_url.strip())
        code_values = parse_qs(parsed.query).get("code") or []
        code = next((value.strip() for value in code_values if value and value.strip()), "")
        if code:
            return code
    raise HTTPException(status_code=400, detail="Provide an Upstox authorization code or the full redirect URL.")


def _record_dashboard_event(conn: sqlite3.Connection, *, event_type: str, level: str, payload: dict[str, Any]) -> str:
    event_id = str(uuid4())
    conn.execute(
        """INSERT INTO system_events (id, source, event_type, level, symbol, debate_id, trade_id, created_at, payload)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            event_id,
            "dashboard",
            event_type,
            level,
            None,
            None,
            None,
            datetime.now(UTC).isoformat(),
            json.dumps(payload),
        ),
    )
    conn.commit()
    return event_id


@router.get("/health/upstox/authorize", response_model=UpstoxAuthUrlResponse)
def get_upstox_authorize_url() -> UpstoxAuthUrlResponse:
    state = f"dashboard-v2-{uuid4().hex[:12]}"
    try:
        authorize_url = build_authorize_url(state=state)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return UpstoxAuthUrlResponse(
        authorize_url=authorize_url,
        state=state,
        token_file_path=str(token_file_path()),
    )


@router.post("/health/upstox/exchange", response_model=UpstoxTokenExchangeResponse)
def exchange_upstox_token(
    request: UpstoxTokenExchangeRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> UpstoxTokenExchangeResponse:
    code = _extract_auth_code(request)
    try:
        token = exchange_code_for_access_token(code)
        path = write_access_token(token)
        profile = verify_access_token(token)
    except Exception as error:
        event_id = _record_dashboard_event(
            conn,
            event_type="error",
            level="error",
            payload={"reason": "upstox_reauth_failed", "message": str(error)},
        )
        raise HTTPException(status_code=400, detail=f"{str(error)} [event_id={event_id}]") from error

    verified_user_id = str(profile.get("data", {}).get("user_id") or "") or None
    event_id = _record_dashboard_event(
        conn,
        event_type="alert",
        level="info",
        payload={
            "reason": "upstox_reauth_succeeded",
            "message": "Upstox token refreshed from dashboard.",
            "token_path": str(path),
            "verified_user_id": verified_user_id,
            "source": "dashboard_v2",
        },
    )
    return UpstoxTokenExchangeResponse(
        ok=True,
        token_path=str(path),
        token_verified=True,
        verified_user_id=verified_user_id,
        auth_source="token_file",
        event_id=event_id,
        message="Token updated. The trader should recover on its next Upstox probe.",
    )
