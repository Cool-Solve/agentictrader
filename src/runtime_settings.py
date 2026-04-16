from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from src.config import settings


class RuntimeSettings(BaseModel):
    debate_daily_limit: int = Field(default_factory=lambda: int(settings.DEBATE_DAILY_LIMIT), ge=1, le=1000)


def runtime_settings_path() -> Path:
    return settings.data_dir_path / "runtime_settings.json"


def _default_settings() -> RuntimeSettings:
    return RuntimeSettings()


def load_runtime_settings() -> tuple[RuntimeSettings, Literal["default", "override"]]:
    defaults = _default_settings()
    path = runtime_settings_path()
    if not path.exists():
        return defaults, "default"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return defaults, "default"
    if not isinstance(payload, dict):
        return defaults, "default"
    try:
        merged = {**defaults.model_dump(mode="json"), **payload}
        return RuntimeSettings.model_validate(merged), "override"
    except ValidationError:
        return defaults, "default"


def get_debate_daily_limit() -> int:
    runtime, _ = load_runtime_settings()
    return runtime.debate_daily_limit


def save_runtime_settings(*, debate_daily_limit: int) -> tuple[RuntimeSettings, Literal["default", "override"]]:
    runtime = RuntimeSettings(debate_daily_limit=debate_daily_limit)
    defaults = _default_settings()
    path = runtime_settings_path()

    if runtime.model_dump(mode="json") == defaults.model_dump(mode="json"):
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        return runtime, "default"

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(runtime.model_dump(mode="json"), indent=2) + "\n", encoding="utf-8")
    return runtime, "override"
