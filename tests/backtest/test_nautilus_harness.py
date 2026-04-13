from __future__ import annotations

import pytest

from src import config as config_module
from src.backtest.nautilus_harness import run_replay
from src.journal.sqlite_store import count_rows


def _require_settings(*names: str) -> None:
    missing = [name for name in names if not getattr(config_module.settings, name)]
    if missing:
        pytest.skip(f"Missing required env vars: {', '.join(missing)}")


def _require_active_llm() -> None:
    if not config_module.settings.llm_api_key:
        pytest.skip(f"Missing required env var: {config_module.settings.llm_api_key_name}")


@pytest.mark.asyncio
@pytest.mark.network
async def test_nautilus_harness_live_replay(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    _require_active_llm()
    _require_settings("UPSTOX_ACCESS_TOKEN")
    monkeypatch.setattr(config_module.settings, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config_module.settings, "CACHE_DIR", str(tmp_path / "cache"))

    summary = await run_replay(
        "RELIANCE",
        lookback_sessions=1,
        max_events=1,
        force_refresh=True,
        live_llm=True,
        tool_profile="smoke",
        data_dir=tmp_path,
    )

    assert summary.symbol == "RELIANCE"
    assert summary.source == "upstox"
    assert summary.force_refresh is True
    assert summary.live_llm is True
    assert summary.replay_events >= 1
    assert summary.debates_completed >= 1
    assert summary.decisions_completed >= 1
    assert count_rows("debates") == summary.debates_completed
    assert summary.final_equity > 0
    assert summary.engine in {"bounded_replay", "nautilus_trader"}
    assert summary.metrics["final_equity"] > 0
