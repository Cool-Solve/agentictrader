from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from src.config import settings
from src.tools import vision


def test_chart_vision_uses_cache_between_calls(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "CACHE_DIR", str(tmp_path / "cache"))
    candles = pd.read_csv(Path("tests/fixtures/candles_reliance_1m.csv"))
    response = json.loads(Path("tests/tools/fixtures/chart_vision_response.json").read_text())
    calls = {"count": 0}

    def analyzer(symbol, timeframe, image_bytes, candle_frame):
        calls["count"] += 1
        return response

    first = vision.chart_vision("RELIANCE", timeframe="1m", candles=candles, analyzer=analyzer)
    second = vision.chart_vision("RELIANCE", timeframe="1m", candles=candles, analyzer=analyzer)

    assert calls["count"] == 1
    assert first.value["support"] == 1387.3
    assert second.value == first.value
