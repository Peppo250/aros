"""Deep reading of sources: what each paper shows works, what doesn't, and what is open."""
import uuid

from sqlalchemy import Column, DateTime, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.sql import func

from app.database.db import Base


class SourceReading(Base):
    """One source selected for full reading, its extracted sections and verified findings."""

    __tablename__ = "source_readings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    ref = Column(String, nullable=False)              # "S1".."Sn": stable handle used in findings ids
    source_type = Column(String)                      # paper | citation
    source_id = Column(UUID(as_uuid=True), nullable=True)
    title = Column(Text)
    year = Column(Integer, nullable=True)
    url = Column(Text, nullable=True)
    pdf_url = Column(Text, nullable=True)
    # full_text | abstract_only | failed
    status = Column(String, default="abstract_only")
    text_chars = Column(Integer, default=0)
    sections = Column(JSONB, nullable=True)           # {"limitations": "...", "conclusion": "...", ...}
    full_text = Column(Text, nullable=True)           # kept so quotes can be verified
    error = Column(Text, nullable=True)
    # [{"id": "S3-L1", "kind": "works|limitation|open_question", "claim", "quote", "section", "verified"}]
    findings = Column(JSONB, nullable=True)
    read_by = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class ResearchDirections(Base):
    """Directions traced to verified limitations / open questions, plus questions for the user."""

    __tablename__ = "research_directions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    topic = Column(String)
    # [{"id","title","rationale","addresses":[finding ids],"builds_on":[finding ids],"first_experiment","risks"}]
    directions = Column(JSONB, nullable=True)
    questions_for_user = Column(JSONB, nullable=True)
    quality = Column(JSONB, nullable=True)
    model_used = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
