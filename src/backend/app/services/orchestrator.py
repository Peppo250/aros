import logging
import os

import requests
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.pipeline import orchestrator as pipeline

log = logging.getLogger("aros.orchestrator")


class QueueFull(RuntimeError):
    pass


def start_research_run(db: Session, topic: str, mode: str = "server") -> dict:
    """Create a project + run and start the pipeline.

    AROS_ORCHESTRATOR=inprocess (default) runs the stage graph in this process
    (2 runs execute at once, the rest wait; AROS_MAX_QUEUED caps the backlog).
    AROS_ORCHESTRATOR=n8n posts to N8N_WEBHOOK_URL for an external workflow.
    """
    s = get_settings()
    max_queued = int(os.getenv("AROS_MAX_QUEUED", "10"))
    if s.orchestrator != "n8n" and pipeline.active_count() >= max_queued:
        raise QueueFull(f"{max_queued} runs already queued or running; try again later")
    run = pipeline.create_run(db, topic, mode=mode)
    if s.orchestrator == "n8n" and mode == "server":
        try:
            requests.post(s.n8n_webhook_url, timeout=5, json={
                "project_id": str(run.project_id), "run_id": str(run.id), "topic": topic})
        except Exception as e:  # noqa: BLE001
            log.error("Failed to trigger n8n webhook: %s", e)
            run.status, run.error = "failed", f"n8n webhook unreachable: {e}"
            db.commit()
    else:
        pipeline.launch(str(run.id))
    return {"run_id": str(run.id), "project_id": str(run.project_id), "status": run.status,
            "orchestrator": s.orchestrator, "mode": mode}
