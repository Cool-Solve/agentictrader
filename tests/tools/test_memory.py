from __future__ import annotations

import pytest
from qdrant_client import QdrantClient

from src.config import settings
from src.tools import memory


def test_memory_upsert_and_recall_roundtrip(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", "")
    client = QdrantClient(location=":memory:")

    memory.upsert("news", "Reliance earnings beat", {"source": "news"}, qdrant_client=client)
    memory.upsert("debate", "Bull case on Reliance", {"source": "debate"}, qdrant_client=client)
    recalled = memory.recall("Reliance", filters=None, k=5, qdrant_client=client)

    assert len(recalled.value["matches"]) == 2
    assert {match["collection"] for match in recalled.value["matches"]} == {
        settings.QDRANT_COLLECTION_NEWS,
        settings.QDRANT_COLLECTION_DEBATES,
    }
