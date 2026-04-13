from __future__ import annotations

import pytest

from src import config as config_module
from src.backtest.vectorbt_harness import sweep


@pytest.mark.network
def test_vectorbt_harness_live_sweep(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config_module.settings, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config_module.settings, "CACHE_DIR", str(tmp_path / "cache"))

    frame = sweep(
        "RELIANCE",
        lookback_days=120,
        force_refresh=True,
        param_grid={
            "rsi_entry_max": [35],
            "rsi_exit_min": [65],
            "macd_fast": [8, 12],
            "macd_slow": [21],
            "macd_signal": [5],
            "atr_stop_mult": [1.5],
            "atr_target_mult": [2.5],
        },
        data_dir=tmp_path,
    )

    assert not frame.empty
    assert {
        "symbol",
        "interval",
        "candles_count",
        "source",
        "force_refresh",
        "trade_count",
        "expectancy",
        "sharpe",
        "max_drawdown",
        "total_return",
        "win_rate",
        "time_under_water",
    }.issubset(frame.columns)
    assert set(frame["symbol"]) == {"RELIANCE"}
    assert set(frame["source"]) == {"upstox"}
    assert bool(frame["force_refresh"].all())
    assert int(frame["candles_count"].min()) > 0
