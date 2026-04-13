"""Launch the Dashboard v2 API server.

Usage:
    uv run python -m dashboard_v2
"""
from __future__ import annotations

import uvicorn

from src.config import settings


def main() -> None:
    uvicorn.run(
        "dashboard_v2.server.main:app",
        host=settings.DASHBOARD_V2_HOST,
        port=settings.DASHBOARD_V2_PORT,
        reload=True,
        log_level="info",
    )


if __name__ == "__main__":
    main()
