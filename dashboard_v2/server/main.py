from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from src.config import settings

from dashboard_v2.server.realtime import EventBus
from dashboard_v2.server.routers import (
    control,
    debates,
    events,
    health,
    lineage,
    news,
    overview,
    portfolio,
    queue,
    quotes,
    signals,
    stock,
    timeline,
    tools,
    watchlist,
)
from dashboard_v2.server.routers.watchlist import get_effective_watchlist
from src.execution.dashboard_tick_supervisor import (
    start_dashboard_tick_supervisor,
    stop_dashboard_tick_supervisor,
)

FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    bus = EventBus(poll_seconds=2.0)
    app.state.event_bus = bus
    bus.start()
    tick_supervisor = start_dashboard_tick_supervisor(
        symbols_provider=get_effective_watchlist,
    )
    app.state.tick_supervisor = tick_supervisor
    try:
        yield
    finally:
        await stop_dashboard_tick_supervisor()
        bus.stop()


def create_app() -> FastAPI:
    app = FastAPI(title="Agentic Trader Dashboard v2", version="0.1.0", lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            f"http://127.0.0.1:{settings.DASHBOARD_V2_PORT}",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(overview.router, prefix="/api", tags=["overview"])
    app.include_router(watchlist.router, prefix="/api", tags=["watchlist"])
    app.include_router(quotes.router, prefix="/api", tags=["quotes"])
    app.include_router(stock.router, prefix="/api", tags=["stock"])
    app.include_router(signals.router, prefix="/api", tags=["signals"])
    app.include_router(portfolio.router, prefix="/api", tags=["portfolio"])
    app.include_router(news.router, prefix="/api", tags=["news"])
    app.include_router(debates.router, prefix="/api", tags=["debates"])
    app.include_router(lineage.router, prefix="/api", tags=["lineage"])
    app.include_router(timeline.router, prefix="/api", tags=["timeline"])
    app.include_router(health.router, prefix="/api", tags=["health"])
    app.include_router(tools.router, prefix="/api", tags=["tools"])
    app.include_router(control.router, prefix="/api", tags=["control"])
    app.include_router(queue.router, prefix="/api", tags=["queue"])
    app.include_router(events.router, prefix="/api", tags=["events"])

    if FRONTEND_DIST.is_dir():
        app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")

    return app


app = create_app()
