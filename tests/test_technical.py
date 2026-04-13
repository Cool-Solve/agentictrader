from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.signals.technical import compute_indicator_frame, score


def test_technical_score_matches_fixture_reference() -> None:
    candles = pd.read_csv(Path("tests/fixtures/candles_reliance_1m.csv"))

    view = score("RELIANCE", candles)

    assert view.rsi_14 == 96.480253
    assert view.atr_14 == 3.880078
    assert view.macd_state == "bull_cross"
    assert view.macd_cross_age_min == 34
    assert view.vwap_status == "above"
    assert view.ema_stack == "bullish"
    assert view.support == 1387.3
    assert view.resistance == 1442.1
    assert view.score == 0.6


def test_technical_macd_cross_detection_finds_expected_bar() -> None:
    candles = pd.read_csv(Path("tests/fixtures/candles_reliance_1m.csv"))

    indicator_frame = compute_indicator_frame(candles)
    crosses = indicator_frame.loc[indicator_frame["macd_cross"].notna(), ["timestamp", "macd_cross"]]

    assert len(crosses) >= 2
    assert crosses.iloc[-1]["timestamp"].isoformat() == "2026-01-09T09:40:00+00:00"
    assert crosses.iloc[-1]["macd_cross"] == "bull_cross"
