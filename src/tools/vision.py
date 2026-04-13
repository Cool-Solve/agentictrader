from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
import hashlib
import io
from typing import Any

import matplotlib
import mplfinance as mpf
import pandas as pd

from src.config import settings
from src.data.upstox_client import UpstoxClient
from src.signals.technical import score as technical_score

from .base import ToolRegistry, ToolResult, read_disk_cache, write_disk_cache

matplotlib.use("Agg")


def _load_candles(symbol: str, timeframe: str, bars: int = 200) -> pd.DataFrame:
    client = UpstoxClient()
    try:
        end = date.today()
        start = end - timedelta(days=max(5, bars))
        frame = client.get_candles(symbol, timeframe, start, end)
        return frame.tail(bars)
    finally:
        client.close()


def _render_chart_png(candles: pd.DataFrame) -> bytes:
    frame = candles.copy()
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
    frame = frame.set_index("timestamp")[["open", "high", "low", "close", "volume"]]
    buffer = io.BytesIO()
    mpf.plot(frame, type="candle", volume=True, style="yahoo", savefig=dict(fname=buffer, dpi=110, format="png"))
    return buffer.getvalue()


def _analyze_with_gemini(symbol: str, timeframe: str, image_bytes: bytes, candles: pd.DataFrame) -> dict[str, Any]:
    from google.genai import types
    from src.llm.clients import get_gemini_pro

    prompt = (
        f"Analyze this {timeframe} candlestick chart for {symbol}. "
        "Return strict JSON with keys patterns, support, resistance, recent_character_change, bias."
    )
    response = get_gemini_pro().models.generate_content(
        model=settings.GEMINI_VISION_MODEL,
        contents=[
            types.Content(
                role="user",
                parts=[
                    types.Part.from_text(text=prompt),
                    types.Part.from_bytes(data=image_bytes, mime_type="image/png"),
                ],
            )
        ],
        config={"temperature": 0.1},
    )
    text = getattr(response, "text", "") or ""
    if not text.strip():
        raise RuntimeError("Gemini returned empty chart-vision output.")
    import json

    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        stripped = "\n".join(lines[1:-1]).strip()
    return json.loads(stripped)


def _heuristic_analysis(symbol: str, timeframe: str, candles: pd.DataFrame) -> dict[str, Any]:
    technical = technical_score(symbol, candles)
    return {
        "patterns": [technical.ema_stack],
        "support": technical.support,
        "resistance": technical.resistance,
        "recent_character_change": technical.macd_state,
        "bias": technical.score,
        "timeframe": timeframe,
    }


def chart_vision(
    symbol: str,
    timeframe: str = "1m",
    *,
    candles: pd.DataFrame | None = None,
    analyzer: Any | None = None,
) -> ToolResult:
    candle_frame = candles if candles is not None else _load_candles(symbol, timeframe)
    hash_input = candle_frame[["timestamp", "close"]].to_json(date_format="iso")
    key = hashlib.sha256(f"{symbol}:{timeframe}:{hash_input}".encode("utf-8")).hexdigest()
    cached = read_disk_cache("vision", key, 90)
    if cached is not None:
        return ToolResult.model_validate(cached)

    image_bytes = _render_chart_png(candle_frame)
    provider = "gemini" if settings.GOOGLE_API_KEY else "heuristic"
    try:
        analysis = (
            analyzer(symbol, timeframe, image_bytes, candle_frame)
            if analyzer is not None
            else (
                _analyze_with_gemini(symbol, timeframe, image_bytes, candle_frame)
                if settings.GOOGLE_API_KEY
                else _heuristic_analysis(symbol, timeframe, candle_frame)
            )
        )
    except Exception:
        analysis = _heuristic_analysis(symbol, timeframe, candle_frame)
        provider = "heuristic"
    result = ToolResult(
        name="chart_vision",
        value=analysis,
        evidence=[f"Rendered {len(candle_frame)} candles for {symbol} {timeframe} via {provider}"],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=90,
        provider=provider,
    )
    write_disk_cache("vision", key, result.model_dump(mode="json"))
    return result


def register_tools(registry: ToolRegistry) -> None:
    registry.register("chart_vision", chart_vision, {"vision", "intelligence"}, cost_units=2)
