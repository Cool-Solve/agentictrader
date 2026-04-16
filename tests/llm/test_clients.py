from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from google.genai import errors as genai_errors

from src.llm import clients
from src.llm.clients import (
    EmptyLLMResponseError,
    GeminiEmptyResponseError,
    LLMParseError,
    _extract_status_code,
    _has_text_content,
    _is_retryable,
    parse_llm_json,
)


def test_parse_llm_json_empty_raises_empty_response():
    with pytest.raises(GeminiEmptyResponseError):
        parse_llm_json("", context="unit")


def test_parse_llm_json_whitespace_and_fence_only_raises_empty():
    with pytest.raises(GeminiEmptyResponseError):
        parse_llm_json("```\n```", context="unit")


def test_parse_llm_json_invalid_raises_parse_error_with_preview():
    with pytest.raises(LLMParseError) as excinfo:
        parse_llm_json("not json", context="unit")
    assert excinfo.value.context == "unit"
    assert excinfo.value.raw_preview.startswith("not json")


def test_parse_llm_json_strips_code_fences():
    assert parse_llm_json("```json\n{\"a\": 1}\n```", context="unit") == {"a": 1}


def test_parse_llm_json_plain_json():
    assert parse_llm_json('{"b": 2}', context="unit") == {"b": 2}


def test_extract_status_code_from_genai_server_error():
    err = genai_errors.ServerError(
        504,
        {"error": {"code": 504, "status": "DEADLINE_EXCEEDED", "message": "deadline"}},
        None,
    )
    assert _extract_status_code(err) == 504


def test_extract_status_code_from_genai_client_error_429():
    err = genai_errors.ClientError(
        429,
        {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "quota"}},
        None,
    )
    assert _extract_status_code(err) == 429


def test_extract_status_code_from_message_deadline_exceeded():
    assert _extract_status_code(RuntimeError("boom DEADLINE_EXCEEDED happens")) == 504


def test_extract_status_code_returns_none_for_unrelated_error():
    assert _extract_status_code(ValueError("nothing")) is None


def test_is_retryable_treats_empty_response_as_retryable():
    retry, status = _is_retryable(GeminiEmptyResponseError("empty"))
    assert retry is True
    assert status is None


def test_is_retryable_accepts_504():
    err = genai_errors.ServerError(
        504,
        {"error": {"code": 504, "status": "DEADLINE_EXCEEDED", "message": "deadline"}},
        None,
    )
    retry, status = _is_retryable(err)
    assert retry is True
    assert status == 504


def test_is_retryable_rejects_nonretryable():
    retry, status = _is_retryable(ValueError("nope"))
    assert retry is False


def test_gemini_flash_fallback_invoked_on_exhausted_pro_504(monkeypatch):
    clients.reset_clients_for_tests()
    service = clients.get_gemini_pro()

    pro_model = "gemini-3.1-pro-preview"
    flash_model = "gemini-flash-latest"
    monkeypatch.setattr(clients.settings, "GEMINI_MODEL", pro_model, raising=False)
    monkeypatch.setattr(clients.settings, "GEMINI_FLASH_MODEL", flash_model, raising=False)

    server_error = genai_errors.ServerError(
        504,
        {"error": {"code": 504, "status": "DEADLINE_EXCEEDED", "message": "deadline"}},
        None,
    )
    flash_response = MagicMock()
    flash_response.text = '{"ok": true}'
    flash_response.usage_metadata = None

    call_log: list[str] = []

    def fake_generate(**payload):
        call_log.append(payload["model"])
        if payload["model"] == pro_model:
            raise server_error
        return flash_response

    fake_client = MagicMock()
    fake_client.models.generate_content.side_effect = fake_generate
    # Bypass the lazy property by stashing the fake client.
    service._client = fake_client

    # Short-circuit retry sleep to keep the test fast.
    monkeypatch.setattr(clients.time, "sleep", lambda _s: None)

    response = service.models.generate_content(contents="prompt")
    assert response is flash_response
    # Pro is attempted _MAX_RETRY_ATTEMPTS times, then Flash succeeds on the first try.
    assert call_log[-1] == flash_model
    assert call_log.count(pro_model) == clients._MAX_RETRY_ATTEMPTS
    assert call_log.count(flash_model) == 1
    clients.reset_clients_for_tests()


def _text_block(text: str) -> MagicMock:
    block = MagicMock()
    block.type = "text"
    block.text = text
    return block


def _tool_use_block() -> MagicMock:
    block = MagicMock()
    block.type = "tool_use"
    block.text = None
    return block


def _anthropic_response(*blocks: MagicMock, stop_reason: str = "end_turn") -> MagicMock:
    response = MagicMock()
    response.content = list(blocks)
    response.stop_reason = stop_reason
    response.usage = MagicMock(input_tokens=1, output_tokens=1)
    return response


def test_is_retryable_treats_empty_llm_response_as_retryable():
    retry, status = _is_retryable(EmptyLLMResponseError("empty"))
    assert retry is True
    assert status is None


def test_has_text_content_accepts_tool_use_only():
    assert _has_text_content(_anthropic_response(_tool_use_block())) is True


def test_has_text_content_rejects_empty_and_whitespace():
    assert _has_text_content(_anthropic_response()) is False
    assert _has_text_content(_anthropic_response(_text_block("   \n  "))) is False


def test_has_text_content_accepts_nonempty_text():
    assert _has_text_content(_anthropic_response(_text_block("hi"))) is True


def test_anthropic_messages_create_retries_on_empty_then_succeeds(monkeypatch):
    clients.reset_clients_for_tests()
    service = clients.get_primary_llm()

    empty_response = _anthropic_response()
    good_response = _anthropic_response(_text_block('{"ok": true}'))

    call_count = {"n": 0}

    def fake_create(**_kwargs):
        call_count["n"] += 1
        if call_count["n"] == 1:
            return empty_response
        return good_response

    fake_client = MagicMock()
    fake_client.messages.create.side_effect = fake_create
    service._client = fake_client

    monkeypatch.setattr(clients.time, "sleep", lambda _s: None)

    response = service.messages.create(messages=[{"role": "user", "content": "hi"}])
    assert response is good_response
    assert call_count["n"] == 2
    # Usage counter should only record the successful response, not the retried one.
    assert service.usage_counter.requests == 1
    clients.reset_clients_for_tests()


def test_anthropic_messages_create_raises_after_exhausted_empty_attempts(monkeypatch):
    clients.reset_clients_for_tests()
    service = clients.get_primary_llm()

    empty_response = _anthropic_response(stop_reason="max_tokens")

    fake_client = MagicMock()
    fake_client.messages.create.return_value = empty_response
    service._client = fake_client

    monkeypatch.setattr(clients.time, "sleep", lambda _s: None)

    with pytest.raises(EmptyLLMResponseError):
        service.messages.create(messages=[{"role": "user", "content": "hi"}])

    assert fake_client.messages.create.call_count == clients._EMPTY_RESPONSE_MAX_ATTEMPTS
    # No successful response means usage is never recorded.
    assert service.usage_counter.requests == 0
    clients.reset_clients_for_tests()


def test_anthropic_messages_create_accepts_tool_use_without_retry(monkeypatch):
    clients.reset_clients_for_tests()
    service = clients.get_primary_llm()

    tool_response = _anthropic_response(_tool_use_block(), stop_reason="tool_use")

    fake_client = MagicMock()
    fake_client.messages.create.return_value = tool_response
    service._client = fake_client

    monkeypatch.setattr(clients.time, "sleep", lambda _s: None)

    response = service.messages.create(messages=[{"role": "user", "content": "hi"}])
    assert response is tool_response
    assert fake_client.messages.create.call_count == 1
    clients.reset_clients_for_tests()
