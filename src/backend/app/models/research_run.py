import uuid

from sqlalchemy import Column, DateTime, Float, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.sql import func

from app.database.db import Base


class ResearchRun(Base):

    __tablename__ = "research_runs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id = Column(UUID(as_uuid=True), nullable=False)
    status = Column(String, default="queued")
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Pipeline bookkeeping (added by init_db for existing databases)
    topic = Column(Text, nullable=True)
    error = Column(Text, nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    duration_ms = Column(Integer, nullable=True)
    quality = Column(JSONB, nullable=True)       # aggregated quality report
    config = Column(JSONB, nullable=True)        # models/sources used, for reproducibility


class ResearchRunStage(Base):
    """One row per pipeline stage per run: status, timing, output and quality."""

    __tablename__ = "research_run_stages"
    __table_args__ = (UniqueConstraint("run_id", "name", name="uq_run_stage"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    name = Column(String, nullable=False)
    # pending | running | done | degraded | skipped | failed
    status = Column(String, nullable=False, default="pending")
    attempts = Column(Integer, default=0)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    duration_ms = Column(Integer, nullable=True)
    output = Column(JSONB, nullable=True)
    quality_score = Column(Float, nullable=True)
    issues = Column(JSONB, nullable=True)
    error = Column(Text, nullable=True)
