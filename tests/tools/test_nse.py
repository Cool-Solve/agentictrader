from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.config import settings
from src.tools import nse


def _load_options_fixture() -> dict[str, object]:
    return json.loads(Path("tests/tools/fixtures/options_chain.json").read_text())


def test_nse_primary_path_normalizes_option_chain(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(nse, "_primary_options_chain", lambda symbol: _load_options_fixture())
    monkeypatch.setattr(nse, "_fallback_options_chain", lambda symbol: {"unused": True})

    result = nse.options_chain("RELIANCE")

    assert result.provider == "nselib"
    assert result.value["symbol"] == "RELIANCE"
    assert result.value["total_call_oi"] == 280.0
    assert result.value["total_put_oi"] == 260.0
    assert result.value["put_call_ratio"] == 0.928571


def test_nse_fallback_path_is_used_when_primary_raises(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(nse, "_primary_options_chain", lambda symbol: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr(nse, "_fallback_options_chain", lambda symbol: _load_options_fixture())

    result = nse.options_chain("RELIANCE")

    assert result.provider == "jugaad-data"
    assert result.value["legs"] == 4
