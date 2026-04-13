from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Request
from sse_starlette.sse import EventSourceResponse

router = APIRouter()


async def _event_generator(request: Request):
    """Yields SSE events from the EventBus."""
    bus = request.app.state.event_bus
    queue = bus.subscribe()
    try:
        while True:
            if await request.is_disconnected():
                break
            try:
                event: dict[str, Any] = await asyncio.wait_for(queue.get(), timeout=15.0)
                yield {
                    "event": event["event"],
                    "data": json.dumps(event["data"], default=str),
                }
            except asyncio.TimeoutError:
                # Send keepalive comment to prevent connection timeout
                yield {"comment": "keepalive"}
    finally:
        bus.unsubscribe(queue)


@router.get("/events/stream")
async def event_stream(request: Request):
    return EventSourceResponse(_event_generator(request))
