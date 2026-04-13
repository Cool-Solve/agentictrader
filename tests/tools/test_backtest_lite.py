from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.tools.backtest_lite import quick_backtest


def test_quick_backtest_returns_expected_metric_shape() -> None:
    candles = pd.read_csv(Path("tests/fixtures/candles_reliance_1m.csv"))

    result = quick_backtest({"fast_ema": 5, "slow_ema": 12}, "RELIANCE", candles=candles)

    assert set(result.value) == {"expectancy", "win_rate", "max_dd", "n_trades"}
    assert result.value["n_trades"] >= 1.0
