from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Callable

from pydantic import BaseModel, Field

from src.config import settings
from src.data.providers import get_tick_cache
from src.data.upstox_client import Tick, UpstoxClient
from src.journal.sqlite_store import insert_system_event, upsert_service_heartbeat

if TYPE_CHECKING:
    from .orchestrator import ExecutionOrchestrator


TickSink = Callable[[str, Tick], None]


def _default_tick_sink(symbol: str, tick: Tick) -> None:
    get_tick_cache().set(symbol, tick)


class MarketDataSupervisorResult(BaseModel):
    started_at: datetime
    ended_at: datetime
    symbols: list[str] = Field(default_factory=list)
    ticks_processed: int = 0
    stale_triggered: bool = False
    stale_for_seconds: float = 0.0
    fills_flattened: int = 0


class LiveMarketSupervisor:
    def __init__(
        self,
        orchestrator: "ExecutionOrchestrator",
        *,
        symbols: list[str],
        tick_stream_factory: Any | None = None,
        stale_after_seconds: float = settings.UPSTOX_STREAM_STALE_AFTER_SECONDS,
        idle_check_seconds: float = settings.UPSTOX_STREAM_IDLE_CHECK_SECONDS,
        now_provider: Any | None = None,
        tick_sink: TickSink | None = _default_tick_sink,
    ) -> None:
        self.orchestrator = orchestrator
        self.symbols = [symbol.upper() for symbol in symbols]
        self.tick_stream_factory = tick_stream_factory
        self.stale_after_seconds = float(stale_after_seconds)
        self.idle_check_seconds = float(idle_check_seconds)
        self.now_provider = now_provider or (lambda: datetime.now(UTC))
        self._instrument_map: dict[str, str] | None = None
        self._tick_sink: TickSink | None = tick_sink

    def _now(self) -> datetime:
        return self.now_provider()

    async def _client_tick_stream(self):
        client = UpstoxClient()
        try:
            async for tick in client.stream_ticks(self.symbols):
                yield tick
        finally:
            client.close()

    def _tick_stream(self):
        if self.tick_stream_factory is not None:
            return self.tick_stream_factory(self.symbols)
        return self._client_tick_stream()

    def _resolve_symbol(self, tick: Tick) -> str:
        raw_symbol = str(getattr(tick, "symbol", "") or "").upper()
        if raw_symbol in self.symbols:
            return raw_symbol
        instrument_key = str(getattr(tick, "instrument_key", raw_symbol) or "")
        if self._instrument_map is None:
            self._instrument_map = {}
            client = UpstoxClient()
            try:
                for symbol in self.symbols:
                    try:
                        self._instrument_map[client.resolve_instrument_token(symbol)] = symbol
                    except Exception:
                        continue
            finally:
                client.close()
        return self._instrument_map.get(instrument_key, raw_symbol)

    def _record_heartbeat(self, *, status: str, last_tick_at: datetime | None, ticks_processed: int, reason: str | None = None) -> None:
        payload: dict[str, Any] = {
            "fresh_for_seconds": max(1, int(self.stale_after_seconds)),
            "symbols": self.symbols,
            "ticks_processed": ticks_processed,
        }
        if last_tick_at is not None:
            payload["last_tick_at"] = last_tick_at.isoformat()
        if reason:
            payload["reason"] = reason
        upsert_service_heartbeat(
            {
                "service": "market_data_stream",
                "status": status,
                "last_seen_at": self._now(),
                "payload": payload,
            }
        )

    async def run(self, *, max_runtime_seconds: float | None = None) -> MarketDataSupervisorResult:
        started_at = self._now()
        last_tick_at: datetime | None = None
        ticks_processed = 0
        stream = self._tick_stream()
        iterator = stream.__aiter__()

        try:
            while True:
                if max_runtime_seconds is not None:
                    elapsed = (self._now() - started_at).total_seconds()
                    if elapsed >= max_runtime_seconds:
                        break
                    timeout = min(self.idle_check_seconds, max(0.1, max_runtime_seconds - elapsed))
                else:
                    timeout = self.idle_check_seconds

                try:
                    tick: Tick = await asyncio.wait_for(anext(iterator), timeout=timeout)
                except StopAsyncIteration:
                    break
                except TimeoutError:
                    if last_tick_at is None:
                        continue
                    stale_for = (self._now() - last_tick_at).total_seconds()
                    if stale_for < self.stale_after_seconds:
                        continue
                    self._record_heartbeat(
                        status="degraded",
                        last_tick_at=last_tick_at,
                        ticks_processed=ticks_processed,
                        reason="network_partition",
                    )
                    insert_system_event(
                        {
                            "source": "broker",
                            "event_type": "fallback",
                            "level": "warning",
                            "payload": {
                                "kind": "network_partition",
                                "symbols": self.symbols,
                                "stale_for_seconds": round(stale_for, 6),
                            },
                        }
                    )
                    fills = await self.orchestrator.handle_market_data_partition(
                        stale_for_seconds=stale_for,
                        source="market_data_stream",
                    )
                    ended_at = self._now()
                    return MarketDataSupervisorResult(
                        started_at=started_at,
                        ended_at=ended_at,
                        symbols=self.symbols,
                        ticks_processed=ticks_processed,
                        stale_triggered=True,
                        stale_for_seconds=round(stale_for, 6),
                        fills_flattened=len(fills),
                    )

                resolved_symbol = self._resolve_symbol(tick)
                self.orchestrator.broker.mark_to_market(resolved_symbol, tick.last_price)
                if self._tick_sink is not None:
                    try:
                        self._tick_sink(resolved_symbol, tick)
                    except Exception:  # defensive: sink must never break the trading loop
                        pass
                last_tick_at = self._now()
                ticks_processed += 1
                self._record_heartbeat(status="ok", last_tick_at=last_tick_at, ticks_processed=ticks_processed)
        finally:
            close = getattr(stream, "aclose", None)
            if callable(close):
                await close()

        ended_at = self._now()
        return MarketDataSupervisorResult(
            started_at=started_at,
            ended_at=ended_at,
            symbols=self.symbols,
            ticks_processed=ticks_processed,
            stale_triggered=False,
            stale_for_seconds=0.0,
            fills_flattened=0,
        )
