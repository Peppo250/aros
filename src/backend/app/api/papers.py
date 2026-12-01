from uuid import UUID
from fastapi import HTTPException
from app.sources.registry import get_source
from fastapi import APIRouter
from fastapi import Depends

from sqlalchemy.orm import Session

from app.database.db import get_db
from app.models.paper import Paper
from app.schemas.paper import PaperCreate
from app.schemas.paper_bulk import (
    PaperBulkCreate,
    PaperItem
)

router = APIRouter()


@router.post("/project/{project_id}")
def collect_papers(project_id: UUID, payload: dict, db: Session = Depends(get_db)):
    """Search arXiv + OpenAlex for the topic and store ranked, de-duplicated papers."""
    topic = (payload or {}).get("topic")
    if not topic:
        raise HTTPException(status_code=400, detail="'topic' is required")
    return get_source("papers")(db, project_id, topic)


@router.post("/")
def create_paper(
    paper: PaperCreate,
    db: Session = Depends(get_db)
):

    new_paper = Paper(
        project_id=paper.project_id,
        title=paper.title,
        authors=paper.authors,
        abstract=paper.abstract,
        pdf_url=paper.pdf_url,
        source=paper.source,
        year=paper.year
    )

    db.add(new_paper)
    db.commit()
    db.refresh(new_paper)

    return {
        "id": str(new_paper.id)
    }


@router.post("/bulk")
def create_papers_bulk(
    payload: PaperBulkCreate,
    db: Session = Depends(get_db)
):
    created = 0
    skipped = 0

    for paper in payload.papers:

        existing = (
            db.query(Paper)
            .filter(
                Paper.project_id == payload.project_id,
                Paper.pdf_url == paper.pdf_url
            )
            .first()
        )

        if existing:
            skipped += 1
            continue

        new_paper = Paper(
            project_id=payload.project_id,
            title=paper.title,
            authors=paper.authors,
            abstract=paper.abstract,
            pdf_url=paper.pdf_url,
            source=paper.source,
            year=paper.year
        )

        db.add(new_paper)

        created += 1

    db.commit()

    return {
        "inserted": created,
        "skipped": skipped
    }

@router.get("/")
def get_all_papers(
    db: Session = Depends(get_db)
):
    return db.query(Paper).all()