from __future__ import annotations

from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from src.config import settings
from src.data.upstox_auth import build_authorize_url, exchange_code_for_access_token, read_access_token, write_access_token
from src.data.upstox_client import UpstoxClient


def test_build_authorize_url_uses_configured_app_details(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "UPSTOX_API_KEY", "client-123")
    monkeypatch.setattr(settings, "UPSTOX_REDIRECT_URI", "https://localhost/callback")

    url = build_authorize_url(state="phase-08")
    parsed = urlparse(url)
    params = parse_qs(parsed.query)

    assert parsed.scheme == "https"
    assert parsed.netloc == "api.upstox.com"
    assert parsed.path == "/v2/login/authorization/dialog"
    assert params["response_type"] == ["code"]
    assert params["client_id"] == ["client-123"]
    assert params["redirect_uri"] == ["https://localhost/callback"]
    assert params["state"] == ["phase-08"]


def test_exchange_code_for_access_token_formats_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "UPSTOX_API_KEY", "client-123")
    monkeypatch.setattr(settings, "UPSTOX_API_SECRET", "secret-456")
    monkeypatch.setattr(settings, "UPSTOX_REDIRECT_URI", "https://localhost/callback")

    def handler(request: httpx.Request) -> httpx.Response:
        body = request.content.decode()
        assert request.method == "POST"
        assert request.url.path == "/v2/login/authorization/token"
        assert "code=auth-code" in body
        assert "client_id=client-123" in body
        assert "client_secret=secret-456" in body
        assert "grant_type=authorization_code" in body
        return httpx.Response(200, json={"access_token": "fresh-token"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        token = exchange_code_for_access_token("auth-code", http_client=client)
    finally:
        client.close()

    assert token == "fresh-token"


def test_write_access_token_is_private_and_readable(tmp_path: Path) -> None:
    token_path = tmp_path / "upstox-token"
    written = write_access_token("token-123", path=token_path)

    assert written == token_path
    assert read_access_token(token_path) == "token-123"
    assert token_path.stat().st_mode & 0o777 == 0o600


def test_upstox_client_reloads_token_file_after_auth_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    token_path = tmp_path / "token.txt"
    write_access_token("expired-token", path=token_path)
    monkeypatch.setattr(settings, "UPSTOX_ACCESS_TOKEN_FILE", str(token_path))
    monkeypatch.setattr(settings, "UPSTOX_ACCESS_TOKEN", "")

    attempts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request.headers["Authorization"])
        if len(attempts) == 1:
            write_access_token("fresh-token", path=token_path)
            return httpx.Response(
                401,
                json={"status": "error", "errors": [{"errorCode": "UDAPI100050", "message": "Access token expired"}]},
            )
        return httpx.Response(200, json={"status": "success", "data": []})

    client = UpstoxClient(http_client=httpx.Client(base_url="https://api.upstox.com", transport=httpx.MockTransport(handler)))
    try:
        positions = client.get_positions()
    finally:
        client.close()

    assert positions == []
    assert attempts == ["Bearer expired-token", "Bearer fresh-token"]
