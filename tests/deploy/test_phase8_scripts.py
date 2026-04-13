from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from src.config import settings
from src.journal.sqlite_store import init_db, upsert_service_heartbeat

REPO_ROOT = Path("/Users/bala/agentic-trader")


def _write_executable(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)


def test_daily_2fa_refresh_script_prints_authorize_url(tmp_path: Path) -> None:
    env = os.environ.copy()
    env["UPSTOX_API_KEY"] = "client-123"
    env["UPSTOX_REDIRECT_URI"] = "https://localhost/callback"
    completed = subprocess.run(
        [sys.executable, "deploy/scripts/daily_2fa_refresh.py", "--skip-telegram", "--state", "phase-08"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )

    payload = json.loads(completed.stdout)
    assert payload["telegram_sent"] is False
    assert payload["token_written"] is False
    assert "client_id=client-123" in payload["authorize_url"]
    assert "state=phase-08" in payload["authorize_url"]


def test_canary_script_sets_live_canary_overrides() -> None:
    env = os.environ.copy()
    env["CANARY_DRY_RUN"] = "1"
    completed = subprocess.run(
        ["zsh", "deploy/scripts/canary.sh", "--once"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )

    assert "LIVE=true" in completed.stdout
    assert "CANARY=true" in completed.stdout
    assert "WATCHLIST=RELIANCE" in completed.stdout
    assert "MAX_POSITION_INR=500" in completed.stdout
    assert "--once" in completed.stdout


def test_health_check_script_passes_with_fresh_services(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data_dir = tmp_path / "data"
    monkeypatch.setattr(settings, "DATA_DIR", str(data_dir))
    init_db()
    upsert_service_heartbeat({"service": "orchestrator", "status": "ok", "payload": {"fresh_for_seconds": 300}})
    upsert_service_heartbeat({"service": "news_poller", "status": "ok", "payload": {"fresh_for_seconds": 300}})
    upsert_service_heartbeat({"service": "deep_pass_worker", "status": "ok", "payload": {"fresh_for_seconds": 300}})
    upsert_service_heartbeat({"service": "dashboard_refresh", "status": "ok", "payload": {"fresh_for_seconds": 300}})

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_executable(bin_dir / "launchctl", "#!/bin/zsh\nexit 0\n")
    _write_executable(bin_dir / "curl", "#!/bin/zsh\nexit 0\n")

    env = os.environ.copy()
    env["DATA_DIR"] = str(data_dir)
    env["TRADES_DB"] = str(data_dir / "trades.sqlite")
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    completed = subprocess.run(
        ["zsh", "deploy/scripts/health_check.sh"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )

    assert "passed" in completed.stdout


def test_health_check_script_alerts_on_stale_heartbeat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data_dir = tmp_path / "data"
    monkeypatch.setattr(settings, "DATA_DIR", str(data_dir))
    init_db()
    upsert_service_heartbeat({"service": "orchestrator", "status": "ok", "payload": {"fresh_for_seconds": 300}})
    upsert_service_heartbeat({"service": "news_poller", "status": "ok", "payload": {"fresh_for_seconds": 300}})
    upsert_service_heartbeat({"service": "deep_pass_worker", "status": "ok", "payload": {"fresh_for_seconds": 300}})
    upsert_service_heartbeat({"service": "dashboard_refresh", "status": "ok", "payload": {"fresh_for_seconds": 300}})
    connection = sqlite3.connect(data_dir / "trades.sqlite")
    connection.execute(
        "UPDATE service_heartbeats SET last_seen_at = '2020-01-01T00:00:00+00:00' WHERE service IN ('orchestrator', 'news_poller', 'deep_pass_worker', 'dashboard_refresh')"
    )
    connection.commit()
    connection.close()

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    curl_log = tmp_path / "curl.log"
    _write_executable(bin_dir / "launchctl", "#!/bin/zsh\nexit 0\n")
    _write_executable(bin_dir / "curl", f"#!/bin/zsh\necho \"$@\" >> {curl_log}\nexit 0\n")

    env = os.environ.copy()
    env["DATA_DIR"] = str(data_dir)
    env["TRADES_DB"] = str(data_dir / "trades.sqlite")
    env["TELEGRAM_BOT_TOKEN"] = "bot-token"
    env["TELEGRAM_CHAT_ID"] = "chat-id"
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    completed = subprocess.run(
        ["zsh", "deploy/scripts/health_check.sh"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        env=env,
    )

    assert completed.returncode == 1
    assert "heartbeat:orchestrator:stale" in completed.stdout
    assert curl_log.read_text(encoding="utf-8")
