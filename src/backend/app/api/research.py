import os
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database.db import get_db
from app.services.orchestrator import QueueFull, start_research_run

router = APIRouter()


class StartResearch(BaseModel):
    topic: str = Field(..., min_length=3, max_length=300)
    # server: AROS's configured model writes the dossier.
    # client: AROS collects evidence; the caller (e.g. an assistant via MCP) writes each stage.
    mode: Literal["server", "client"] | None = None


@router.post("/start")
def start_research(payload: StartResearch, db: Session = Depends(get_db)):
    topic = " ".join(payload.topic.split())
    if len(topic) < 3:
        raise HTTPException(status_code=400, detail="'topic' must be at least 3 characters")
    mode = payload.mode or os.getenv("AROS_DEFAULT_MODE", "server")
    try:
        return start_research_run(db, topic, mode=mode)
    except QueueFull as e:
        raise HTTPException(status_code=429, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Failed to start research run: {e}") from e
