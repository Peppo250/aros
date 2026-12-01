"""Qdrant vector index, sized to whatever embedding model is configured.

If an existing collection has a different vector size (e.g. switching
nomic-embed-text 768d -> qwen3-embedding 1024d), a sibling collection with the
size appended is used, so changing AROS_EMBEDDINGS never corrupts the index.
"""
from __future__ import annotations

import logging
import threading

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, FieldCondition, Filter, MatchValue, PointStruct, VectorParams
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.llm.client import embed_texts, embedding_model_label
from app.models.document_chunk import DocumentChunk
from app.models.paper import Paper
from app.models.patent import Patent
from app.services.chunker import chunk_text

log = logging.getLogger("aros.vectors")
_client: QdrantClient | None = None
_collections: dict[int, str] = {}
_lock = threading.Lock()


class VectorStoreUnavailable(RuntimeError):
    pass


def client() -> QdrantClient:
    global _client
    if _client is None:
        s = get_settings()
        # check_compatibility=False: hosted Qdrant versions move independently of this client;
        # only stable REST operations (collections, upsert, query) are used.
        if s.qdrant_url:  # hosted (Qdrant Cloud) or any URL-addressed deployment
            _client = QdrantClient(url=s.qdrant_url, api_key=s.qdrant_api_key, timeout=20,
                                   check_compatibility=False)
        else:
            _client = QdrantClient(host=s.qdrant_host, port=s.qdrant_port, api_key=s.qdrant_api_key,
                                   https=False, timeout=10, check_compatibility=False)
    return _client


def ping() -> None:
    try:
        client().get_collections()
    except Exception as e:  # noqa: BLE001
        raise VectorStoreUnavailable(f"Qdrant unreachable: {e}") from e


def ensure_collection(dim: int) -> str:
    with _lock:
        if dim in _collections:
            return _collections[dim]
        base = get_settings().qdrant_collection
        c = client()
        try:
            names = {col.name for col in c.get_collections().collections}
        except Exception as e:  # noqa: BLE001
            raise VectorStoreUnavailable(f"Qdrant unreachable: {e}") from e
        name = base
        if base in names and c.get_collection(base).config.params.vectors.size != dim:
            name = f"{base}_{dim}d"
        if name not in names:
            c.create_collection(name, vectors_config=VectorParams(size=dim, distance=Distance.COSINE))
            log.info("created Qdrant collection %s (%dd)", name, dim)
        _collections[dim] = name
        return name


def _ensure_chunks(db: Session, project_id) -> int:
    """Chunk title+abstract text for project papers/patents that have no chunks yet."""
    created = 0
    papers = db.query(Paper).filter(Paper.project_id == project_id).all()
    patents = db.query(Patent).filter(Patent.project_id == project_id).all()
    have_papers = {pid for (pid,) in db.query(DocumentChunk.paper_id)
                   .filter(DocumentChunk.paper_id.in_([p.id for p in papers])).distinct()} if papers else set()
    have_patents = {pid for (pid,) in db.query(DocumentChunk.patent_id)
                    .filter(DocumentChunk.patent_id.in_([p.id for p in patents])).distinct()} if patents else set()
    for p in papers:
        if p.id not in have_papers and (p.abstract or p.title):
            for i, c in enumerate(chunk_text(f"{p.title}\n\n{p.abstract or ''}", 1500)):
                db.add(DocumentChunk(paper_id=p.id, chunk_index=i, content=c, embedded=False))
                created += 1
    for pat in patents:
        if pat.id not in have_patents and (pat.abstract or pat.title):
            for i, c in enumerate(chunk_text(f"{pat.title}\n\n{pat.abstract or ''}", 1500)):
                db.add(DocumentChunk(patent_id=pat.id, chunk_index=i, content=c, embedded=False))
                created += 1
    db.commit()
    return created


def index_project(db: Session, project_id, batch_size: int = 32) -> dict:
    ping()
    created = _ensure_chunks(db, project_id)
    chunks = (
        db.query(DocumentChunk)
        .filter(DocumentChunk.embedded == False,  # noqa: E712
                or_(DocumentChunk.paper_id.in_(db.query(Paper.id).filter(Paper.project_id == project_id)),
                    DocumentChunk.patent_id.in_(db.query(Patent.id).filter(Patent.project_id == project_id))))
        .all()
    )
    embedded, collection = 0, None
    for i in range(0, len(chunks), batch_size):
        batch = chunks[i:i + batch_size]
        vectors = embed_texts([c.content for c in batch], batch_size=batch_size)
        collection = collection or ensure_collection(len(vectors[0]))
        client().upsert(collection_name=collection, points=[
            PointStruct(id=str(c.id), vector=v, payload={
                "project_id": str(project_id),
                "paper_id": str(c.paper_id) if c.paper_id else None,
                "patent_id": str(c.patent_id) if c.patent_id else None,
                "chunk_id": str(c.id), "chunk_index": c.chunk_index, "content": c.content,
            }) for c, v in zip(batch, vectors)
        ])
        for c in batch:
            c.embedded = True
        db.commit()  # persist per batch so a crash never redoes finished work
        embedded += len(batch)
    return {"chunks_created": created, "embedded": embedded, "collection": collection,
            "embedding_model": embedding_model_label()}


def search(query: str, limit: int = 10, project_id: str | None = None):
    vector = embed_texts([query])[0]
    flt = (Filter(must=[FieldCondition(key="project_id", match=MatchValue(value=str(project_id)))])
           if project_id else None)
    return client().query_points(collection_name=ensure_collection(len(vector)), query=vector,
                                 limit=limit, query_filter=flt).points
