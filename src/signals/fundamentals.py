from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from src.config import settings
from src.data.upstox_client import UpstoxClient

from .base import FundamentalsView

CACHE_TTL_SECONDS = 3600


def _cache_path(symbol: str) -> Path:
    safe_symbol = symbol.upper().replace("|", "_").replace("/", "_")
    return settings.cache_dir_path / "fundamentals" / f"{safe_symbol}.json"


def _load_cache(path: Path, now: datetime, ttl_seconds: int) -> FundamentalsView | None:
    if not path.exists():
        return None
    payload = json.loads(path.read_text())
    cached_at = datetime.fromisoformat(str(payload["generated_at"]).replace("Z", "+00:00"))
    if (now - cached_at).total_seconds() > ttl_seconds:
        return None
    return FundamentalsView.model_validate(payload)


def _write_cache(path: Path, view: FundamentalsView) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(view.model_dump_json(indent=2))


def _default_metadata_provider(symbol: str) -> dict[str, Any]:
    import yfinance as yf

    ticker_symbol = symbol.split("|")[-1]
    if "." not in ticker_symbol:
        ticker_symbol = f"{ticker_symbol}.NS"
    ticker = yf.Ticker(ticker_symbol)
    info = getattr(ticker, "info", {}) or {}
    return {
        "market_cap": float(info.get("marketCap") or 0.0),
        "sector": str(info.get("sectorDisp") or info.get("sector") or "unknown"),
    }


def _coerce_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def fetch(
    symbol: str,
    *,
    client: UpstoxClient | None = None,
    metadata_provider: Callable[[str], dict[str, Any]] | None = None,
    now: datetime | None = None,
    ttl_seconds: int = CACHE_TTL_SECONDS,
) -> FundamentalsView:
    now = now or datetime.now(UTC)
    path = _cache_path(symbol)
    cached = _load_cache(path, now, ttl_seconds)
    if cached is not None:
        return cached

    owns_client = client is None
    upstox = client or UpstoxClient()
    metadata_provider = metadata_provider or _default_metadata_provider

    try:
        quote = upstox.get_full_market_quote(symbol)
        try:
            ohlc_quote = upstox.get_ohlc_quote(symbol)
        except Exception:
            ohlc_quote = {}
    finally:
        if owns_client:
            upstox.close()

    metadata = metadata_provider(symbol)
    ohlc = {}
    if isinstance(ohlc_quote, dict):
        ohlc.update(ohlc_quote.get("ohlc", {}) if isinstance(ohlc_quote.get("ohlc"), dict) else {})
    if isinstance(quote.get("ohlc"), dict):
        ohlc.update(quote.get("ohlc", {}))

    last_price = _coerce_float(
        quote.get("last_price") or quote.get("ltp") or quote.get("lastPrice") or ohlc.get("close"),
    )
    previous_close = _coerce_float(
        ohlc.get("close") or quote.get("previous_close") or quote.get("prev_close") or quote.get("cp"),
        last_price,
    )

    view = FundamentalsView(
        symbol=symbol.upper(),
        generated_at=now.astimezone(UTC),
        market_cap=_coerce_float(metadata.get("market_cap")),
        sector=str(metadata.get("sector") or "unknown"),
        day_high=_coerce_float(ohlc.get("high") or quote.get("high") or quote.get("dayHigh")),
        day_low=_coerce_float(ohlc.get("low") or quote.get("low") or quote.get("dayLow")),
        day_change_pct=round(((last_price - previous_close) / previous_close) * 100 if previous_close else 0.0, 6),
    )
    _write_cache(path, view)
    return view


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Fetch lightweight fundamentals for a symbol.")
    parser.add_argument("--symbol", required=True, help="Ticker symbol or Upstox instrument key.")
    return parser.parse_args()


def _main() -> None:
    args = _parse_args()
    view = fetch(args.symbol)
    print(view.model_dump_json(indent=2))


if __name__ == "__main__":
    _main()
