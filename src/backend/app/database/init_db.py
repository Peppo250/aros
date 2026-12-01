import logging

from sqlalchemy import text

from app.database.db import Base, engine

from app.models.project import Project
from app.models.paper import Paper
from app.models.patent import Patent
from app.models.dataset import Dataset
from app.models.research_run import ResearchRun, ResearchRunStage
from app.models.document_chunk import DocumentChunk
from app.models.research_gap import ResearchGap
from app.models.github_repo import GithubRepo
from app.models.fusion_report import FusionReport
from app.models.trend import TrendSignal
from app.models.citation import CitationRecord
from app.models.fusion_report_v2 import FusionReportV2
from app.models.research_gap_v2 import ResearchGapReportV2
from app.models.novelty_report import NoveltyReport
from app.models.patent_opportunity import PatentOpportunity
from app.models.report_v1 import ReportV1
from app.models.source_reading import ResearchDirections, SourceReading  # noqa: F401
log = logging.getLogger("aros.db")


def init_db() -> None:
    """Create tables and apply additive column migrations. Idempotent."""
    Base.metadata.create_all(bind=engine)

    with engine.connect() as conn:
        columns_to_add = [
            ("relevance_score", "DOUBLE PRECISION"),
            ("novelty_contribution_score", "DOUBLE PRECISION"),
            ("commercial_impact_score", "DOUBLE PRECISION"),
            ("prior_art_overlap_score", "DOUBLE PRECISION"),
            ("validation_score", "DOUBLE PRECISION"),
            ("jurisdiction", "VARCHAR"),
            ("status", "VARCHAR"),
            ("patent_family", "TEXT"),
            ("citations_count", "INTEGER"),
            ("is_verified", "BOOLEAN"),
            ("verification_source", "VARCHAR"),
            ("verification_timestamp", "TIMESTAMP WITH TIME ZONE")
        ]
        for col_name, col_type in columns_to_add:
            try:
                conn.execute(text(f"ALTER TABLE patents ADD COLUMN IF NOT EXISTS {col_name} {col_type}"))
                conn.commit()
                pass
            except Exception as e:
                log.warning("Could not add patents.%s: %s", col_name, e)

        for col_name, col_type in [
            ("topic", "TEXT"), ("error", "TEXT"),
            ("started_at", "TIMESTAMP WITH TIME ZONE"), ("finished_at", "TIMESTAMP WITH TIME ZONE"),
            ("duration_ms", "INTEGER"), ("quality", "JSONB"), ("config", "JSONB"),
        ]:
            conn.execute(text(f"ALTER TABLE research_runs ADD COLUMN IF NOT EXISTS {col_name} {col_type}"))
            conn.commit()

        try:
            conn.execute(text("ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS patent_id UUID REFERENCES patents(id)"))
            conn.commit()
            pass
        except Exception as e:
            log.warning("Could not add document_chunks.patent_id: %s", e)

    log.info("Database initialized")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    init_db()
    print("Database initialized")
