from __future__ import annotations

from typing import Any


def cached_system_prompt(prompt: str) -> list[dict[str, Any]]:
    return [
        {
            "type": "text",
            "text": prompt,
            "cache_control": {"type": "ephemeral"},
        }
    ]

