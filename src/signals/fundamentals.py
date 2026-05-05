from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable

from src.config import settings
from src.data.providers import FundamentalsProvider, get_fundamentals_provider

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
    provider: FundamentalsProvider | None = None,
    metadata_provider: Callable[[str], dict[str, Any]] | None = None,
    now: datetime | None = None,
    ttl_seconds: int = CACHE_TTL_SECONDS,
) -> FundamentalsView:
    now = now or datetime.now(UTC)
    path = _cache_path(symbol)
    cached = _load_cache(path, now, ttl_seconds)
    if cached is not None:
        return cached

    fundamentals_provider = provider or get_fundamentals_provider()
    payload = fundamentals_provider.get_fundamentals(symbol)

    if metadata_provider is not None:
        overrides = metadata_provider(symbol)
        if isinstance(overrides, dict):
            if overrides.get("market_cap") is not None:
                payload["market_cap"] = _coerce_float(overrides.get("market_cap"))
            if overrides.get("sector"):
                payload["sector"] = str(overrides["sector"])

    view = FundamentalsView(
        symbol=symbol.upper(),
        generated_at=now.astimezone(UTC),
        market_cap=_coerce_float(payload.get("market_cap")),
        sector=str(payload.get("sector") or "unknown"),
        day_high=_coerce_float(payload.get("day_high")),
        day_low=_coerce_float(payload.get("day_low")),
        day_change_pct=round(_coerce_float(payload.get("day_change_pct")), 6),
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
