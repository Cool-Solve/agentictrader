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

from dashboard_v2.server.deps import get_db
from src.dashboard.queries import load_overview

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
