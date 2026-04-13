from __future__ import annotations

from functools import lru_cache
import hashlib
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.http import models as qdrant_models

from src.config import settings

DEFAULT_EMBEDDING_DIMENSIONS = 3072


def deterministic_embedding(text: str, dimensions: int = DEFAULT_EMBEDDING_DIMENSIONS) -> list[float]:
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    values = list(digest) * (dimensions // len(digest) + 1)
    return [round((byte / 255.0) * 2 - 1, 6) for byte in values[:dimensions]]


def _client_cache_key() -> tuple[str, str, str]:
    if settings.QDRANT_URL:
        return ("remote", settings.QDRANT_URL, settings.QDRANT_API_KEY or "")
    return ("local", str(settings.data_dir_path / "qdrant"), "")


@lru_cache(maxsize=8)
def _build_qdrant_client(kind: str, endpoint: str, api_key: str) -> QdrantClient:
    if kind == "remote":
        return QdrantClient(url=endpoint, api_key=api_key or None)
    path = Path(endpoint)
    path.mkdir(parents=True, exist_ok=True)
    return QdrantClient(path=str(path))


def get_qdrant_client() -> QdrantClient:
    return _build_qdrant_client(*_client_cache_key())


def _create_collection(client: QdrantClient, name: str, vector_size: int) -> None:
    client.create_collection(
        collection_name=name,
        vectors_config=qdrant_models.VectorParams(size=vector_size, distance=qdrant_models.Distance.COSINE),
    )


def _extract_vector_size(info: Any) -> int | None:
    vectors = getattr(getattr(getattr(info, "config", None), "params", None), "vectors", None)
    if isinstance(vectors, qdrant_models.VectorParams):
        return int(vectors.size)
    if isinstance(vectors, dict) and len(vectors) == 1:
        first = next(iter(vectors.values()))
        if isinstance(first, qdrant_models.VectorParams):
            return int(first.size)
    return None


def ensure_qdrant_collection(client: QdrantClient, name: str, vector_size: int) -> None:
    collections = client.get_collections().collections
    if not any(collection.name == name for collection in collections):
        _create_collection(client, name, vector_size)
        return

    existing_size = _extract_vector_size(client.get_collection(name))
    if existing_size == vector_size:
        return

    if settings.QDRANT_URL:
        raise RuntimeError(
            f"Qdrant collection {name!r} expects vector size {existing_size}, but the current embedding path "
            f"produced size {vector_size}. Recreate the collection or align the embedding configuration."
        )

    client.delete_collection(collection_name=name)
    _create_collection(client, name, vector_size)
