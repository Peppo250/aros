"""AROS MCP server: tools against a fake AROS API, plus the HTTP transport and auth."""
import asyncio
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("mcp")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "mcp"))
import aros_mcp  # noqa: E402

RUN = "11111111-2222-3333-4444-555555555555"
STATUS_DONE = {"run_id": RUN, "topic": "graph neural networks", "status": "completed", "progress": 100,
               "quality": "pass", "error": None,
               "stages": [{"name": "papers", "status": "done"}, {"name": "report", "status": "done"}]}
RESULT = {"topic": "graph neural networks", "confidence_score": 0.8, "created_at": "2026-12-01",
          "sections": {"executive_summary": "GNNs learn on graphs.", "next_actions": "Benchmark on OGB."},
          "metadata": {"model_used": "anthropic:claude-sonnet-5-5"}}
QUALITY = {"status": "completed", "quality": {"grade": "pass", "score": 97, "evidence": {"counts": {"papers": 25}}},
           "stages": [{"name": "report", "status": "done", "quality_score": 100, "issues": [], "duration_ms": 9}]}
EVIDENCE = {"topic": "graph neural networks", "items": [
    {"type": "paper", "title": "Graph Attention Networks", "url": "https://arxiv.org/abs/1710.10903", "text": "x" * 900},
    {"type": "repository", "title": "pyg", "url": "https://github.com/pyg-team/pytorch_geometric", "text": "lib", "stars": 20000},
]}


class FakeApi:
    def __init__(self, status_sequence=None):
        self.calls = []
        self.statuses = list(status_sequence or [STATUS_DONE])

    async def __call__(self, method, path, *, params=None, body=None, timeout=60):
        self.calls.append((method, path, params, body))
        if path == "/research/start":
            return {"run_id": RUN, "status": "queued"}
        if path == f"/research-runs/{RUN}":
            return self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        if path.endswith("/result"):
            return RESULT
        if path.endswith("/quality"):
            return QUALITY
        if path.endswith("/evidence"):
            return EVIDENCE
        if path.endswith("/resume"):
            return {"run_id": RUN, "status": "queued", "resumed": True}
        if path.endswith("/synthesis/next"):
            return {"stage": "fusion", "system_prompt": "s", "user_prompt": "u",
                    "output_format": {"text_fields": ["executive_summary"]}}
        if "/synthesis/" in path and method == "POST":
            if not body["sections"].get("executive_summary"):
                raise aros_mcp.ArosRejected({"accepted": False, "problems": "- executive_summary: missing"})
            return {"accepted": True, "stage": "fusion", "next_stage": "gap"}
        if path == "/research-runs/":
            return [{"run_id": RUN, "topic": "graph neural networks", "status": "completed"}]
        raise aros_mcp.ArosError("not found")


@pytest.fixture
def server(monkeypatch):
    fake = FakeApi()
    monkeypatch.setattr(aros_mcp, "_api", fake)
    s = aros_mcp.build_server()
    s.fake = fake
    return s


def call(server, name, **args):
    result = asyncio.run(server.call_tool(name, args))
    text = "".join(getattr(c, "text", "") for c in result.content)
    return result, text


def test_all_tools_listed():
    names = {t.name for t in asyncio.run(aros_mcp.build_server().list_tools())}
    assert names == {"research_topic", "wait_for_research", "get_research_status", "get_research_report",
                     "get_research_evidence", "get_research_quality", "list_research", "resume_research",
                     "search", "fetch", "get_synthesis_task", "submit_synthesis", "get_research_directions"}


def test_research_topic_starts_run_without_blocking(server):
    result, text = call(server, "research_topic", topic="graph neural networks")
    assert not result.is_error
    assert RUN in text and "wait_for_research" in text
    # default writer is the assistant -> client mode (no AROS model or key needed)
    assert server.fake.calls[0] == ("POST", "/research/start", None,
                                    {"topic": "graph neural networks", "mode": "client"})


def test_writer_aros_uses_server_mode(server):
    call(server, "research_topic", topic="graph neural networks", writer="aros")
    assert server.fake.calls[0][3]["mode"] == "server"


def test_assistant_synthesis_loop(server):
    _, text = call(server, "get_synthesis_task", run_id=RUN)
    assert json.loads(text)["stage"] == "fusion"
    # a rejected submission comes back as data the model can act on, not as a tool error
    result, text = call(server, "submit_synthesis", run_id=RUN, stage="fusion", sections={"x": "y"})
    assert not result.is_error and json.loads(text)["accepted"] is False and "missing" in text
    _, text = call(server, "submit_synthesis", run_id=RUN, stage="fusion",
                   sections={"executive_summary": "ok"}, model="claude-sonnet-5-5")
    assert json.loads(text) == {"accepted": True, "stage": "fusion", "next_stage": "gap"}
    assert server.fake.calls[-1][3]["model"] == "claude-sonnet-5-5"


def test_wait_stops_when_evidence_is_ready(monkeypatch):
    ready = {**STATUS_DONE, "status": "awaiting_synthesis", "progress": 64}
    monkeypatch.setattr(aros_mcp, "_api", FakeApi([ready]))
    _, text = call(aros_mcp.build_server(), "wait_for_research", run_id=RUN, max_wait_seconds=30)
    assert "get_synthesis_task" in json.loads(text)["next_step"]


def test_wait_returns_when_finished(server):
    _, text = call(server, "wait_for_research", run_id=RUN, max_wait_seconds=5)
    data = json.loads(text)
    assert data["finished"] is True and data["quality_grade"] == "pass"
    assert "get_research_report" in data["next_step"]


def test_wait_is_capped(monkeypatch):
    running = {**STATUS_DONE, "status": "fusion_completed", "progress": 70}
    monkeypatch.setattr(aros_mcp, "_api", FakeApi([running]))
    monkeypatch.setattr(aros_mcp, "MAX_WAIT_S", 0.2)
    s = aros_mcp.build_server()
    _, text = call(s, "wait_for_research", run_id=RUN, max_wait_seconds=999)
    assert json.loads(text)["finished"] is False


def test_report_is_markdown_with_grade_and_sources(server):
    result, text = call(server, "get_research_report", run_id=RUN)
    assert not result.is_error
    assert text.startswith("# Research dossier: graph neural networks")
    assert "Quality grade: **pass**" in text and "## Executive summary" in text
    assert "## Sources" in text and "https://arxiv.org/abs/1710.10903" in text


def test_evidence_filter_and_truncation(server):
    _, text = call(server, "get_research_evidence", run_id=RUN, source_type="paper")
    data = json.loads(text)
    assert data["total"] == 1 and len(data["items"][0]["text"]) == 400


def test_chatgpt_search_fetch_shape(server):
    _, text = call(server, "search", query="graph neural")
    results = json.loads(text)["results"]
    assert results[0]["id"] == f"report:{RUN}" and {"id", "title", "url"} <= set(results[0])
    _, text = call(server, "fetch", id=results[0]["id"])
    doc = json.loads(text)
    assert {"id", "title", "text", "url", "metadata"} <= set(doc)
    assert "Executive summary" in doc["text"]


def test_api_errors_reach_the_client_with_their_message(monkeypatch):
    """Over the real transport, an AROS failure is an isError result the model can read."""
    from starlette.testclient import TestClient

    async def down(*a, **k):
        raise aros_mcp.ArosError("AROS API unreachable at http://localhost:8000: ConnectError")
    monkeypatch.setattr(aros_mcp, "_api", down)
    monkeypatch.delenv("AROS_MCP_TOKEN", raising=False)
    app = aros_mcp.http_app(aros_mcp.build_server(), "127.0.0.1")
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        _rpc(client, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "test", "version": "1"}})
        r = _rpc(client, "tools/call", {"name": "get_research_status", "arguments": {"run_id": RUN}}, id_=3)
    result = r.json()["result"]
    assert result["isError"] is True
    assert "unreachable" in result["content"][0]["text"]


# ---------------------------------------------------------------- HTTP transport

def _rpc(client, method, params=None, id_=1, headers=None):
    h = {"accept": "application/json, text/event-stream", "content-type": "application/json",
         **(headers or {})}
    return client.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": id_, "method": method,
                                                "params": params or {}})


def test_http_transport_requires_token_and_lists_tools(monkeypatch):
    from starlette.testclient import TestClient
    monkeypatch.setenv("AROS_MCP_TOKEN", "t0k")
    monkeypatch.setattr(aros_mcp, "_api", FakeApi())
    app = aros_mcp.http_app(aros_mcp.build_server(), "127.0.0.1")
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        assert client.get("/healthz").status_code == 200
        assert _rpc(client, "tools/list").status_code == 401
        auth = {"authorization": "Bearer t0k"}
        init = _rpc(client, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                           "clientInfo": {"name": "test", "version": "1"}}, headers=auth)
        assert init.status_code == 200, init.text
        assert init.json()["result"]["serverInfo"]["name"] == "aros"
        listed = _rpc(client, "tools/list", id_=2, headers=auth)
        assert listed.status_code == 200, listed.text
        assert "research_topic" in {t["name"] for t in listed.json()["result"]["tools"]}
