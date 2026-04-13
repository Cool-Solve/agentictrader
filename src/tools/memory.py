from __future__ import annotations

from datetime import UTC, datetime
import hashlib
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.http import models as qdrant_models

from src.config import settings
from src.vector_store import deterministic_embedding, ensure_qdrant_collection, get_qdrant_client

from .base import ToolRegistry, ToolResult


def _embed_text(text: str) -> list[float]:
    if not settings.GOOGLE_API_KEY:
        return deterministic_embedding(text)
    from src.llm.clients import get_gemini_pro

    response = get_gemini_pro().models.embed_content(contents=text)
    embeddings = getattr(response, "embeddings", None) or []
    if embeddings and getattr(embeddings[0], "values", None):
        return [float(value) for value in embeddings[0].values]
    return deterministic_embedding(text)


def _collection_for_kind(kind: str) -> str:
    normalized = kind.lower()
    if normalized in {"news", "brief", "news_brief"}:
        return settings.QDRANT_COLLECTION_NEWS
    return settings.QDRANT_COLLECTION_DEBATES


def upsert(
    kind: str,
    text: str,
    payload: dict[str, Any],
    *,
    qdrant_client: QdrantClient | None = None,
) -> ToolResult:
    client = qdrant_client or get_qdrant_client()
    vector = _embed_text(text)
    collection = _collection_for_kind(kind)
    ensure_qdrant_collection(client, collection, len(vector))
    point_id = int(hashlib.sha256(f"{kind}:{text}".encode("utf-8")).hexdigest()[:16], 16)
    client.upsert(
        collection_name=collection,
        points=[
            qdrant_models.PointStruct(
                id=point_id,
                vector=vector,
                payload={"kind": kind, "text": text, **payload},
            )
        ],
    )
    return ToolResult(
        name="memory.upsert",
        value={"collection": collection, "point_id": point_id},
        evidence=[f"Upserted memory item into Qdrant collection {collection}"],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=0,
        provider="qdrant",
    )


def recall(
    query: str,
    filters: dict[str, Any] | None = None,
    k: int = 5,
    *,
    qdrant_client: QdrantClient | None = None,
) -> ToolResult:
    client = qdrant_client or get_qdrant_client()
    vector = _embed_text(query)
    results: list[dict[str, Any]] = []
    for collection in [settings.QDRANT_COLLECTION_NEWS, settings.QDRANT_COLLECTION_DEBATES]:
        try:
            ensure_qdrant_collection(client, collection, len(vector))
            response = client.query_points(
                collection_name=collection,
                query=vector,
                limit=k,
                with_payload=True,
            )
        except Exception:
            continue
        points = getattr(response, "points", response)
        for point in points:
            payload = getattr(point, "payload", {}) or {}
            if filters and any(payload.get(key) != value for key, value in filters.items()):
                continue
            results.append(
                {
                    "collection": collection,
                    "score": float(getattr(point, "score", 0.0) or 0.0),
                    "payload": payload,
                }
            )
    results.sort(key=lambda item: item["score"], reverse=True)
    return ToolResult(
        name="memory.recall",
        value={"matches": results[:k]},
        evidence=[f"Qdrant similarity search across {settings.QDRANT_COLLECTION_NEWS} and {settings.QDRANT_COLLECTION_DEBATES}"],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=30,
        provider="qdrant",
    )


def register_tools(registry: ToolRegistry) -> None:
    registry.register("memory.upsert", upsert, {"memory"})
    registry.register("memory.recall", recall, {"memory"})
