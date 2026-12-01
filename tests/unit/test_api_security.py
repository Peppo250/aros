import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    from app.main import app
    return TestClient(app)  # no `with`: skips lifespan (no real database needed)


def test_no_key_configured_means_open(client, monkeypatch):
    monkeypatch.delenv("AROS_API_KEY", raising=False)
    assert client.get("/research-runs/not-a-uuid").status_code == 422  # reached the route


def test_key_required_when_configured(client, monkeypatch):
    monkeypatch.setenv("AROS_API_KEY", "s3cret")
    assert client.get("/research-runs/not-a-uuid").status_code == 401
    assert client.get("/research-runs/not-a-uuid", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/research-runs/not-a-uuid", headers={"X-API-Key": "s3cret"}).status_code == 422


def test_public_paths_stay_open(client, monkeypatch):
    monkeypatch.setenv("AROS_API_KEY", "s3cret")
    assert client.get("/").status_code == 200
    assert client.get("/openapi.json").status_code == 200


def test_topic_validation(client, monkeypatch):
    monkeypatch.delenv("AROS_API_KEY", raising=False)
    assert client.post("/research/start", json={"topic": "  "}).status_code == 422
    assert client.post("/research/start", json={}).status_code == 422
    assert client.post("/research/start", json={"topic": "x" * 301}).status_code == 422


def test_queue_full_returns_429(client, monkeypatch):
    from app.pipeline import orchestrator
    monkeypatch.delenv("AROS_API_KEY", raising=False)
    monkeypatch.setenv("AROS_MAX_QUEUED", "0")
    monkeypatch.setattr(orchestrator, "active_count", lambda: 0)
    r = client.post("/research/start", json={"topic": "graph neural networks"})
    assert r.status_code == 429
