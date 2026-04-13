from __future__ import annotations

import pandas as pd
import pytest

from src.tools import risk_lenses
from src.tools.base import ToolError


def test_correlation_check_flags_highly_correlated_symbols(monkeypatch: pytest.MonkeyPatch) -> None:
    index = pd.date_range("2026-01-01", periods=5, freq="D")
    frame = pd.DataFrame(
        {
            ("Close", "RELIANCE.NS"): [100, 102, 104, 106, 108],
            ("Close", "INFY.NS"): [50, 51, 52, 53, 54],
            ("Close", "SBIN.NS"): [80, 78, 79, 77, 76],
        },
        index=index,
    )
    monkeypatch.setattr(risk_lenses.yf, "download", lambda *args, **kwargs: frame)

    result = risk_lenses.correlation_check("RELIANCE", [{"symbol": "INFY"}, {"symbol": "SBIN"}], lookback_days=5)

    assert "INFY" in result.value["flagged_symbols"]


def test_position_heat_requires_stop_losses() -> None:
    error_result = risk_lenses.position_heat(
        positions=[{"symbol": "RELIANCE", "quantity": 10, "last_price": 1500.0}],
        stop_losses={},
        portfolio_equity=100000.0,
    )
    ok_result = risk_lenses.position_heat(
        positions=[{"symbol": "RELIANCE", "quantity": 10, "last_price": 1500.0}],
        stop_losses={"RELIANCE": 1480.0},
        portfolio_equity=100000.0,
    )

    assert isinstance(error_result, ToolError)
    assert ok_result.value["total_at_risk"] == 200.0
    assert ok_result.value["portfolio_risk_pct"] == 0.2
