from __future__ import annotations

import asyncio
import logging
from typing import Callable, Iterable

from src.config import settings
from src.data.providers import TickCacheStore, get_tick_cache
from src.data.upstox_client import Tick, UpstoxClient

LOGGER = logging.getLogger(__name__)


class DashboardTickSupervisor:
    """Lightweight always-on Upstox WS consumer for the dashboard read path.

    Unlike `LiveMarketSupervisor`, this does NOT touch orchestrator, broker,
    or trading state. It subscribes to the Upstox market-data WebSocket for a
    set of symbols and writes every tick into the shared `TickCacheStore`.

    The dashboard's `UpstoxWsQuoteProvider` reads from that cache, giving the
    UI real-time LTP without hitting the Upstox REST quota bucket.

    Safe to start at FastAPI startup; cancelling `stop()` cleanly terminates
    the underlying stream task.
    """

    def __init__(
        self,
        *,
        symbols_provider: Callable[[], Iterable[str]],
        cache: TickCacheStore | None = None,
        reconnect_delay: float = 5.0,
    ) -> None:
        self._symbols_provider = symbols_provider
        self._cache = cache or get_tick_cache()
        self._reconnect_delay = float(reconnect_delay)
        self._task: asyncio.Task[None] | None = None
        self._stopping = asyncio.Event()

    def start(self) -> None:
        if self._task is not None:
            return
        self._stopping.clear()
        loop = asyncio.get_event_loop()
        self._task = loop.create_task(self._run(), name="dashboard-tick-supervisor")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._stopping.set()
        self._task.cancel()
        try:
            await self._task
        except (asyncio.CancelledError, Exception):
            pass
        finally:
            self._task = None

    async def _run(self) -> None:
        symbols = [s.upper() for s in self._symbols_provider() if s]
        if not symbols:
            LOGGER.info("DashboardTickSupervisor: no symbols configured; idle.")
            return
        while not self._stopping.is_set():
            client = UpstoxClient()
            try:
                await self._consume(client, symbols)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                LOGGER.warning(
                    "DashboardTickSupervisor stream error; reconnecting in %.1fs: %s",
                    self._reconnect_delay,
                    error,
                )
            finally:
                try:
                    client.close()
                except Exception:
                    pass
            if self._stopping.is_set():
                return
            try:
                await asyncio.wait_for(self._stopping.wait(), timeout=self._reconnect_delay)
                return
            except asyncio.TimeoutError:
                continue

    async def _consume(self, client: UpstoxClient, symbols: list[str]) -> None:
        instrument_to_symbol: dict[str, str] = {}
        for sym in symbols:
            try:
                instrument_to_symbol[client.resolve_instrument_token(sym)] = sym
            except Exception:
                instrument_to_symbol[sym] = sym

        async for tick in client.stream_ticks(symbols):
            if self._stopping.is_set():
                return
            display_symbol = instrument_to_symbol.get(
                tick.instrument_key,
                instrument_to_symbol.get(tick.symbol, tick.symbol),
            )
            self._cache.set(display_symbol, tick)


_supervisor: DashboardTickSupervisor | None = None


def get_dashboard_tick_supervisor() -> DashboardTickSupervisor | None:
    return _supervisor


def start_dashboard_tick_supervisor(
    *,
    symbols_provider: Callable[[], Iterable[str]],
) -> DashboardTickSupervisor | None:
    """Spin up the dashboard tick supervisor if the feature flag is on and a token exists."""
    global _supervisor
    if not settings.DASHBOARD_TICK_SUPERVISOR_ENABLED:
        return None
    from src.data.upstox_auth import resolve_live_access_token

    if not resolve_live_access_token():
        LOGGER.info("DashboardTickSupervisor: no Upstox token; WS feed disabled.")
        return None
    if _supervisor is not None:
        return _supervisor
    _supervisor = DashboardTickSupervisor(symbols_provider=symbols_provider)
    _supervisor.start()
    return _supervisor


async def stop_dashboard_tick_supervisor() -> None:
    global _supervisor
    if _supervisor is None:
        return
    try:
        await _supervisor.stop()
    finally:
        _supervisor = None


def _is_tick_type_available() -> bool:  # pragma: no cover - defensive probe
    return isinstance(Tick, type)
