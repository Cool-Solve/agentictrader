from __future__ import annotations

import asyncio

from src.config import settings

from . import registry
from .base import ToolError


def _sample_kwargs() -> dict[str, dict[str, object]]:
    symbol = settings.watchlist_symbols[0] if settings.watchlist_symbols else "RELIANCE"
    return {
        "options_chain": {"symbol": symbol},
        "put_call_ratio": {"symbol": symbol},
        "fii_dii_flows": {},
        "delivery_percentage": {"symbol": symbol},
        "india_vix": {},
        "corporate_actions": {"watchlist": settings.watchlist_symbols[:3]},
        "sector_heatmap": {},
        "bulk_block_deals": {},
        "global_cues": {},
        "economic_calendar": {},
        "earnings_calendar": {"watchlist": settings.watchlist_symbols[:3]},
        "memory.upsert": {"kind": "debate", "text": "smoke memory", "payload": {"source": "smoke"}},
        "memory.recall": {"query": "smoke memory", "filters": {"source": "smoke"}},
        "chart_vision": {"symbol": symbol, "timeframe": "1d"},
        "quick_backtest": {"params": {"fast_ema": 9, "slow_ema": 21}, "symbol": symbol, "lookback_days": 30},
        "web_search": {"query": f"{symbol} latest market news"},
        "code_interpreter": {"code": "print(candles['close'].mean())"},
        "correlation_check": {"new_symbol": symbol, "current_positions": []},
        "position_heat": {"positions": [], "stop_losses": {}, "portfolio_equity": 100000.0},
        "reddit_sentiment": {"symbol": symbol},
        "google_trends": {"symbol": symbol},
    }


async def _main() -> None:
    registry.reset_state()
    kwargs_by_name = _sample_kwargs()
    for name in registry.list_tools():
        try:
            result = await registry.call(name, debate_id=name, **kwargs_by_name[name])
            if isinstance(result, ToolError):
                print(f"FAIL {name} error={result.error}")
                continue
            print(f"OK   {name} provider={result.provider} cache_hit={result.cache_hit}")
        except Exception as error:
            print(f"FAIL {name} error={error}")


if __name__ == "__main__":
    asyncio.run(_main())
