from app.services.vector_store import search


def retrieve(query: str, limit: int = 10, project_id: str | None = None):
    return search(query, limit=limit, project_id=project_id)
