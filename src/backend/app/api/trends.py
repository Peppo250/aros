from uuid import UUID
from fastapi import HTTPException
from app.sources.registry import get_source
from fastapi import APIRouter
from fastapi import Depends
from sqlalchemy.orm import Session
from uuid import UUID

from app.database.db import get_db
from app.models.trend import TrendSignal
from app.services.trend_search import search_trends
from app.services.trend_retrieval import get_trends

router = APIRouter()


@router.post("/project/{project_id}")
def collect_trends(
    project_id: UUID,
    payload: dict,
    db: Session = Depends(get_db)
):
    topic = (payload or {}).get("topic")
    if not topic:
        raise HTTPException(status_code=400, detail="'topic' is required")
    return get_source("trends")(db, project_id, topic)


@router.get("/project/{project_id}")
def retrieve_trends(
    project_id: UUID,
    db: Session = Depends(get_db)
):
    return (
        db.query(TrendSignal)
        .filter(TrendSignal.project_id == project_id)
        .order_by(
            TrendSignal.relevance_score.desc(),
            TrendSignal.published_at.desc()
        )
        .all()
    )
