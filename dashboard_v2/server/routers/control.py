"""Operator control endpoints: pause, resume, kill.

These currently write command events to the system_events table which the
orchestrator can pick up. In a future phase where the FastAPI server runs
in the same process as the orchestrator, these will call orchestrator
methods directly.
"""
from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from dashboard_v2.server.deps import get_db
from src.runtime_settings import load_runtime_settings, save_runtime_settings

router = APIRouter()


def _insert_command_event(conn: sqlite3.Connection, command: str) -> dict[str, Any]:
    event_id = str(uuid4())
    now = datetime.now(UTC).isoformat()
    conn.execute(
        """INSERT INTO system_events (id, source, event_type, level, symbol, debate_id, trade_id, created_at, payload)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (event_id, "dashboard", "command", "warning", None, None, None, now,
         f'{{"command": "{command}", "source": "dashboard_v2"}}'),
    )
    conn.commit()
    return {"ok": True, "command": command, "event_id": event_id}


class ControlSettingsUpdate(BaseModel):
    debate_daily_limit: int = Field(ge=1, le=1000)


def _control_settings_payload() -> dict[str, Any]:
    runtime, source = load_runtime_settings()
    return {
        "debate_daily_limit": runtime.debate_daily_limit,
        "source": source,
    }


@router.post("/control/pause")
def pause_trading(conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    result = _insert_command_event(conn, "pause")
    return result


@router.post("/control/resume")
def resume_trading(conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    result = _insert_command_event(conn, "resume")
    return result


@router.post("/control/kill")
def kill_trading(conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    result = _insert_command_event(conn, "kill")
    return result


@router.get("/control/settings")
def get_control_settings() -> dict[str, Any]:
    return _control_settings_payload()


@router.put("/control/settings")
def update_control_settings(body: ControlSettingsUpdate) -> dict[str, Any]:
    runtime, source = save_runtime_settings(debate_daily_limit=body.debate_daily_limit)
    return {
        "debate_daily_limit": runtime.debate_daily_limit,
        "source": source,
    }
