from __future__ import annotations

from contextlib import redirect_stdout
import io
import multiprocessing as mp
from types import SimpleNamespace
from typing import Any

import ast
import numpy as np
import pandas as pd

from src.signals.technical import _ema, _rsi

from .base import ToolError, ToolRegistry, ToolResult

_BLOCKED_NAMES = {"open", "exec", "eval", "compile", "__import__", "input", "globals", "locals", "vars"}
_BLOCKED_IMPORTS = {"os", "sys", "subprocess", "pathlib", "socket", "requests", "httpx", "urllib"}


def _validate_code(source: str) -> None:
    tree = ast.parse(source, mode="exec")
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = {alias.name.split(".")[0] for alias in node.names}
            if names & _BLOCKED_IMPORTS:
                raise ValueError("Import access is blocked in code_interpreter.")
            raise ValueError("Imports are blocked in code_interpreter.")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _BLOCKED_NAMES:
            raise ValueError(f"{node.func.id} is blocked in code_interpreter.")
        if isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            raise ValueError("Dunder attribute access is blocked in code_interpreter.")


def _worker(code: str, candles_payload: list[dict[str, Any]], queue: mp.Queue[Any]) -> None:
    buffer = io.StringIO()
    candles = pd.DataFrame(candles_payload)
    ta = SimpleNamespace(ema=_ema, rsi=_rsi)
    local_env = {"pd": pd, "np": np, "ta": ta, "candles": candles}
    safe_builtins = {
        "abs": abs,
        "min": min,
        "max": max,
        "sum": sum,
        "len": len,
        "range": range,
        "enumerate": enumerate,
        "round": round,
        "sorted": sorted,
        "print": print,
    }
    try:
        with redirect_stdout(buffer):
            exec(compile(code, "<code_interpreter>", "exec"), {"__builtins__": safe_builtins}, local_env)
        visible_locals = {
            key: value
            for key, value in local_env.items()
            if key not in {"pd", "np", "ta", "candles"} and not key.startswith("_")
        }
        queue.put({"stdout": buffer.getvalue(), "locals": {key: str(value) for key, value in visible_locals.items()}})
    except Exception as error:
        queue.put({"error": str(error), "stdout": buffer.getvalue()})


def code_interpreter(code: str, candles: pd.DataFrame | None = None) -> ToolResult:
    try:
        _validate_code(code)
    except Exception as error:
        return ToolError(
            name="code_interpreter",
            value=None,
            evidence=["Restricted local Python sandbox"],
            timestamp=datetime.now(UTC),
            fresh_for_seconds=0,
            error=str(error),
            provider="local",
        )
    frame = candles if candles is not None else pd.DataFrame(
        [
            {"timestamp": "2026-01-09T09:15:00+00:00", "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5, "volume": 1000}
        ]
    )
    context = mp.get_context("fork") if "fork" in mp.get_all_start_methods() else mp.get_context()
    queue: mp.Queue[Any] = context.Queue()
    process = context.Process(target=_worker, args=(code, frame.to_dict(orient="records"), queue))
    process.start()
    process.join(timeout=5)
    if process.is_alive():
        process.terminate()
        process.join()
        return ToolError(
            name="code_interpreter",
            value=None,
            evidence=["Execution exceeded 5-second wall clock"],
            timestamp=datetime.now(UTC),
            fresh_for_seconds=0,
            error="Execution timed out.",
            provider="local",
        )
    payload = queue.get() if not queue.empty() else {"error": "No output returned."}
    if "error" in payload:
        return ToolError(
            name="code_interpreter",
            value={"stdout": payload.get("stdout", "")},
            evidence=["Restricted local Python sandbox"],
            timestamp=datetime.now(UTC),
            fresh_for_seconds=0,
            error=str(payload["error"]),
            provider="local",
        )
    return ToolResult(
        name="code_interpreter",
        value=payload,
        evidence=["Restricted local Python sandbox"],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=60,
        provider="local",
    )


from datetime import UTC, datetime  # noqa: E402


def register_tools(registry: ToolRegistry) -> None:
    registry.register("code_interpreter", code_interpreter, {"code", "intelligence"}, cost_units=2)
