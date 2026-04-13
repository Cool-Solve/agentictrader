from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import time
from typing import Any, Awaitable, Callable
from uuid import uuid4

from pydantic import BaseModel, Field

from src.config import settings
from src.journal.sqlite_store import insert_system_event, insert_tool_call, upsert_service_heartbeat


def _json_default(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return str(value)


def _cache_key(name: str, payload: dict[str, Any]) -> str:
    encoded = json.dumps({"name": name, "payload": payload}, sort_keys=True, default=_json_default)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class ToolResult(BaseModel):
    name: str
    value: Any
    evidence: list[str] = Field(default_factory=list)
    timestamp: datetime
    cost_units: int = 1
    fresh_for_seconds: int = 0
    cache_hit: bool = False
    provider: str | None = None


class ToolError(ToolResult):
    value: Any = None
    error: str


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class _ToolSpec:
    fn: Callable[..., Any]
    tags: set[str]
    cost_units: int


def read_disk_cache(category: str, key: str, ttl_seconds: int) -> dict[str, Any] | None:
    path = settings.cache_dir_path / category / f"{key}.json"
    if not path.exists():
        return None
    payload = json.loads(path.read_text())
    cached_at = datetime.fromisoformat(str(payload["cached_at"]).replace("Z", "+00:00"))
    if (datetime.now(UTC) - cached_at).total_seconds() > ttl_seconds:
        return None
    return payload["value"]


def write_disk_cache(category: str, key: str, value: dict[str, Any]) -> None:
    path = settings.cache_dir_path / category / f"{key}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {"cached_at": datetime.now(UTC).isoformat(), "value": value},
            indent=2,
            default=_json_default,
        )
    )


class ToolRegistry:
    def __init__(self, *, budget_default: int | None = None) -> None:
        self.budget_default = budget_default if budget_default is not None else settings.TOOL_BUDGET_DEFAULT
        self._tools: dict[str, _ToolSpec] = {}
        self._budget_usage: dict[str, int] = {}
        self._cache: dict[str, tuple[datetime, ToolResult]] = {}

    def register(self, name: str, fn: Callable[..., Any], tags: set[str], *, cost_units: int = 1) -> None:
        self._tools[name] = _ToolSpec(fn=fn, tags=set(tags), cost_units=cost_units)

    def list_tools(self, tag: str | None = None) -> list[str]:
        names = sorted(self._tools)
        if tag is None:
            return names
        return [name for name in names if tag in self._tools[name].tags]

    def reset_state(self) -> None:
        self._budget_usage.clear()
        self._cache.clear()

    def _budget_key(self, debate_id: str | None) -> str:
        return debate_id or "_default"

    def _get_cached_result(self, name: str, kwargs: dict[str, Any]) -> ToolResult | None:
        key = _cache_key(name, kwargs)
        cached = self._cache.get(key)
        if cached is None:
            return None
        expires_at, result = cached
        if expires_at <= datetime.now(UTC):
            self._cache.pop(key, None)
            return None
        return result

    def _remember_cached_result(self, name: str, kwargs: dict[str, Any], result: ToolResult) -> None:
        if result.fresh_for_seconds <= 0:
            return
        expires_at = result.timestamp + timedelta(seconds=result.fresh_for_seconds)
        self._cache[_cache_key(name, kwargs)] = (expires_at, result)

    async def _invoke(self, fn: Callable[..., Any], **kwargs: Any) -> Any:
        if asyncio.iscoroutinefunction(fn):
            return await fn(**kwargs)
        return await asyncio.to_thread(fn, **kwargs)

    async def call(self, name: str, debate_id: str | None = None, **kwargs: Any) -> ToolResult:
        if name not in self._tools:
            raise KeyError(f"Unknown tool: {name}")

        tool_id = str(uuid4())
        started_at = datetime.now(UTC)
        started_perf = time.perf_counter()
        spec = self._tools[name]
        cache_hit = self._get_cached_result(name, kwargs)
        charged_units = 0

        if cache_hit is not None:
            result = cache_hit.model_copy(deep=True, update={"cache_hit": True, "timestamp": started_at})
        else:
            budget_key = self._budget_key(debate_id)
            used_units = self._budget_usage.get(budget_key, 0)
            if used_units + spec.cost_units > self.budget_default:
                raise BudgetExceeded(
                    f"Calling {name} would exceed budget {self.budget_default} for debate {budget_key}."
                )

            try:
                raw_result = await self._invoke(spec.fn, **kwargs)
                if isinstance(raw_result, ToolResult):
                    result = raw_result
                else:
                    result = ToolResult(
                        name=name,
                        value=raw_result,
                        evidence=[],
                        timestamp=datetime.now(UTC),
                        cost_units=spec.cost_units,
                        fresh_for_seconds=0,
                    )
            except Exception as error:
                result = ToolError(
                    name=name,
                    value=None,
                    evidence=[f"{name} failed before producing a result"],
                    timestamp=datetime.now(UTC),
                    cost_units=spec.cost_units,
                    fresh_for_seconds=0,
                    error=str(error),
                )
            self._budget_usage[budget_key] = used_units + spec.cost_units
            charged_units = spec.cost_units
            self._remember_cached_result(name, kwargs, result)

        duration_ms = round((time.perf_counter() - started_perf) * 1000, 6)
        insert_tool_call(
            tool_id=tool_id,
            debate_id=debate_id,
            name=name,
            called_at=started_at,
            payload={
                "id": tool_id,
                "debate_id": debate_id,
                "name": name,
                "called_at": started_at.isoformat(),
                "inputs": kwargs,
                "outputs": result.model_dump(mode="json"),
                "duration_ms": duration_ms,
                "cache_hit": result.cache_hit,
                "charged_units": charged_units,
                "error": result.error if isinstance(result, ToolError) else None,
            },
        )
        heartbeat_payload = {
            "fresh_for_seconds": 180,
            "tool": name,
            "provider": result.provider,
            "cache_hit": result.cache_hit,
            "duration_ms": duration_ms,
            "debate_id": debate_id,
        }
        if isinstance(result, ToolError):
            insert_system_event(
                {
                    "source": "risk" if name in {"correlation_check", "position_heat"} else "debate_graph",
                    "event_type": "error",
                    "level": "error",
                    "debate_id": debate_id,
                    "payload": {
                        "tool": name,
                        "provider": result.provider,
                        "duration_ms": duration_ms,
                        "error": result.error,
                    },
                }
            )
            upsert_service_heartbeat(
                {
                    "service": "tool_registry",
                    "status": "degraded",
                    "last_seen_at": datetime.now(UTC),
                    "payload": {**heartbeat_payload, "error": result.error},
                }
            )
        else:
            status = "ok"
            if result.provider and any(flag in result.provider for flag in ("fallback", "degraded", "heuristic")):
                insert_system_event(
                    {
                        "source": "debate_graph",
                        "event_type": "fallback",
                        "level": "warning",
                        "debate_id": debate_id,
                        "payload": {
                            "tool": name,
                            "provider": result.provider,
                            "duration_ms": duration_ms,
                        },
                    }
                )
                status = "degraded"
            upsert_service_heartbeat(
                {
                    "service": "tool_registry",
                    "status": status,
                    "last_seen_at": datetime.now(UTC),
                    "payload": heartbeat_payload,
                }
            )
        return result


from datetime import timedelta  # noqa: E402
