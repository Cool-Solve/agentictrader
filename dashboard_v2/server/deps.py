from __future__ import annotations

import sqlite3
from collections.abc import Generator
from contextlib import closing

from src.dashboard.queries import connect


def get_db() -> Generator[sqlite3.Connection, None, None]:
    """FastAPI dependency that yields a SQLite connection and closes it after the request."""
    with closing(connect()) as conn:
        yield conn
