from uuid import UUID
from fastapi import HTTPException
from app.sources.registry import get_source
from fastapi import APIRouter
from fastapi import Depends
from sqlalchemy.orm import Session
from uuid import UUID

from app.database.db import get_db
from app.models.patent import Patent
from app.services.patent_search import search_patents
from app.services.patent_retrieval import get_patents

router = APIRouter()


@router.post("/project/{project_id}")
def collect_patents(
    project_id: UUID,
    payload: dict,
    db: Session = Depends(get_db)
):
    topic = (payload or {}).get("topic")
    if not topic:
        raise HTTPException(status_code=400, detail="'topic' is required")
    return get_source("patents")(db, project_id, topic)


@router.get("/project/{project_id}")
def retrieve_patents(
    project_id: UUID,
    db: Session = Depends(get_db)
):
    return get_patents(db, str(project_id))
