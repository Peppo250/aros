from uuid import UUID
from fastapi import HTTPException
from app.sources.registry import get_source
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from uuid import UUID

from app.database.db import get_db
from app.models.citation import CitationRecord
from app.services.citation_search import search_citations
from app.services.citation_retrieval import get_citations

router = APIRouter()


@router.post("/project/{project_id}")
def collect_citations(
    project_id: UUID,
    payload: dict,
    db: Session = Depends(get_db)
):
    topic = (payload or {}).get("topic")
    if not topic:
        raise HTTPException(status_code=400, detail="'topic' is required")
    return get_source("citations")(db, project_id, topic)


@router.get("/project/{project_id}")
def retrieve_citations(
    project_id: UUID,
    db: Session = Depends(get_db)
):
    return get_citations(db, str(project_id))
