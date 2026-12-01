from uuid import UUID
from fastapi import HTTPException
from app.sources.registry import get_source
from fastapi import APIRouter
from sqlalchemy.orm import Session
from fastapi import Depends

from app.database.db import get_db
from app.models.github_repo import GithubRepo
from app.services.github_search import (
    search_github
)

router = APIRouter()

@router.post("/search")
def github_search(
    payload: dict
):

    return search_github(
        payload["topic"]
    )

@router.post("/project/{project_id}")
def collect_repositories(
    project_id: UUID,
    payload: dict,
    db: Session = Depends(get_db)
):
    topic = (payload or {}).get("topic")
    if not topic:
        raise HTTPException(status_code=400, detail="'topic' is required")
    return get_source("github")(db, project_id, topic)

