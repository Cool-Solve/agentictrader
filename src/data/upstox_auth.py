from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from src.config import settings

UPSTOX_AUTHORIZE_URL = "https://api.upstox.com/v2/login/authorization/dialog"
UPSTOX_TOKEN_URL = "https://api.upstox.com/v2/login/authorization/token"
DEFAULT_TOKEN_FILE_MODE = 0o600


def token_file_path(path: str | Path | None = None) -> Path:
    if path is not None:
        return Path(path).expanduser()
    return settings.upstox_access_token_file_path


def read_access_token(path: str | Path | None = None) -> str:
    candidate = token_file_path(path)
    if not candidate.exists():
        return ""
    return candidate.read_text(encoding="utf-8").strip()


def resolve_live_access_token() -> str:
    file_token = read_access_token()
    if file_token:
        return file_token
    return settings.UPSTOX_ACCESS_TOKEN.strip()


def resolve_live_access_token_source() -> str:
    """Return a label describing where the live access token was resolved from."""
    if read_access_token():
        return "token_file"
    return "env_var"


def write_access_token(token: str, path: str | Path | None = None) -> Path:
    normalized = token.strip()
    if not normalized:
        raise ValueError("Upstox access token cannot be empty.")

    destination = token_file_path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temp_path = tempfile.mkstemp(prefix=f".{destination.name}.", dir=str(destination.parent))
    try:
        with os.fdopen(file_descriptor, "w", encoding="utf-8") as handle:
            handle.write(f"{normalized}\n")
            handle.flush()
            os.fchmod(handle.fileno(), DEFAULT_TOKEN_FILE_MODE)
        os.replace(temp_path, destination)
        os.chmod(destination, DEFAULT_TOKEN_FILE_MODE)
    except Exception:
        try:
            os.unlink(temp_path)
        except FileNotFoundError:
            pass
        raise
    return destination


def build_authorize_url(*, state: str | None = None) -> str:
    if not settings.UPSTOX_API_KEY or not settings.UPSTOX_REDIRECT_URI:
        raise ValueError("UPSTOX_API_KEY and UPSTOX_REDIRECT_URI are required to build the authorize URL.")

    params = {
        "response_type": "code",
        "client_id": settings.UPSTOX_API_KEY,
        "redirect_uri": settings.UPSTOX_REDIRECT_URI,
    }
    if state:
        params["state"] = state
    return f"{UPSTOX_AUTHORIZE_URL}?{urlencode(params)}"


def verify_access_token(
    token: str,
    *,
    http_client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Verify an Upstox access token by fetching the user profile."""
    normalized = token.strip()
    if not normalized:
        raise ValueError("Access token cannot be empty.")
    owns_client = http_client is None
    client = http_client or httpx.Client(timeout=15.0)
    try:
        response = client.get(
            "https://api.upstox.com/v2/user/profile",
            headers={"Authorization": f"Bearer {normalized}", "Accept": "application/json"},
        )
        response.raise_for_status()
        return response.json()
    finally:
        if owns_client:
            client.close()


def exchange_code_for_token(
    code: str,
    *,
    http_client: httpx.Client | None = None,
) -> dict[str, Any]:
    normalized = code.strip()
    if not normalized:
        raise ValueError("Authorization code cannot be empty.")
    if not settings.UPSTOX_API_KEY or not settings.UPSTOX_API_SECRET or not settings.UPSTOX_REDIRECT_URI:
        raise ValueError(
            "UPSTOX_API_KEY, UPSTOX_API_SECRET, and UPSTOX_REDIRECT_URI are required for token exchange."
        )

    owns_client = http_client is None
    client = http_client or httpx.Client(timeout=20.0)
    try:
        response = client.post(
            UPSTOX_TOKEN_URL,
            data={
                "code": normalized,
                "client_id": settings.UPSTOX_API_KEY,
                "client_secret": settings.UPSTOX_API_SECRET,
                "redirect_uri": settings.UPSTOX_REDIRECT_URI,
                "grant_type": "authorization_code",
            },
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError("Upstox token exchange returned a non-object payload.")
        return payload
    finally:
        if owns_client:
            client.close()


def exchange_code_for_access_token(
    code: str,
    *,
    http_client: httpx.Client | None = None,
) -> str:
    payload = exchange_code_for_token(code, http_client=http_client)
    token = str(payload.get("access_token") or "").strip()
    if not token:
        raise ValueError("Upstox token exchange response did not include an access_token.")
    return token
