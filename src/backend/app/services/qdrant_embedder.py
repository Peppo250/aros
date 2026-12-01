"""Backward-compatible single-chunk API; prefer vector_store.index_project (batched)."""
from qdrant_client.models import PointStruct

from app.llm.client import embed_texts
from app.services.vector_store import client, ensure_collection


def store_chunk(chunk):
    vector = embed_texts([chunk.content])[0]
    client().upsert(collection_name=ensure_collection(len(vector)), points=[PointStruct(
        id=str(chunk.id), vector=vector, payload={
            "paper_id": str(chunk.paper_id) if chunk.paper_id else None,
            "patent_id": str(chunk.patent_id) if chunk.patent_id else None,
            "chunk_id": str(chunk.id), "chunk_index": chunk.chunk_index, "content": chunk.content,
        })])
    return True
