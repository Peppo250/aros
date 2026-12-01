"""Regression tests for bugs found in the original pipeline."""
import datetime as dt
import importlib

import pytest


def test_analysis_services_import_and_have_no_bare_time_usage():
    # novelty / research_gap_v2 / patent_opportunity / report_v1 used time.time()
    # without importing time -> every run crashed at stage 9.
    import inspect
    for name in ("novelty", "research_gap_v2", "patent_opportunity", "report_v1", "fusion_v2"):
        mod = importlib.import_module(f"app.services.{name}")
        src = inspect.getsource(mod)
        if "time.time()" in src:
            assert "import time" in src, name
        assert "run_structured_stage" in src, f"{name} bypasses the quality-checked LLM path"


def test_patent_fields_mapped_from_provider_keys():
    # Providers emit title/abstract/publication_date; the route read patent_title/
    # patent_abstract/patent_date, so stored patents had no title, abstract or date.
    from app.sources.collectors import patent_row_fields
    provider_record = {
        "patent_number": "US1234567B2", "title": "Mesh routing for edge devices",
        "abstract": "A method for routing...", "publication_date": "2023-04-01",
        "source": "Google Patents", "url": "https://patents.google.com/patent/US1234567B2/en",
        "assignee": "Acme Corp", "inventor": "Jane Doe", "is_verified": True,
    }
    f = patent_row_fields(provider_record, "edge mesh")
    assert f["title"] == "Mesh routing for edge devices"
    assert f["abstract"] == "A method for routing..."
    assert f["publication_date"] == "2023-04-01"
    assert f["assignee"] == "Acme Corp" and f["inventors"] == "Jane Doe"


def test_patent_fields_still_accept_patentsview_shape():
    from app.sources.collectors import patent_row_fields
    f = patent_row_fields({
        "patent_id": "11223344", "patent_title": "T", "patent_abstract": "A", "patent_date": "2022-01-01",
        "assignees": [{"assignee_organization": "Org1"}, {"assignee_organization": "Org2"}],
        "inventors": [{"inventor_name_first": "A", "inventor_name_last": "B"}],
    }, "t")
    assert (f["title"], f["abstract"], f["publication_date"]) == ("T", "A", "2022-01-01")
    assert f["assignee"] == "Org1, Org2" and f["inventors"] == "A B"


def _arxiv_item(title, abstract, days_old):
    return {"title": title, "abstract": abstract, "authors": "x", "pdf_url": "u", "url": "u",
            "year": 2026, "published_at": dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days_old),
            "source": "arxiv"}


def test_trends_are_topic_agnostic(monkeypatch):
    # The old scorer required the words 'edge' and 'ai' in every trend.
    from app.sources import collectors
    items = [
        _arxiv_item("Solid-state battery electrolytes with sulfide interfaces", "battery electrolyte study", 3),
        _arxiv_item("Electrolyte additives for solid-state battery cycling", "solid-state battery", 40),
        _arxiv_item("Graph neural networks for chemistry", "unrelated", 1),
    ]
    monkeypatch.setattr(collectors, "arxiv_search", lambda *a, **k: items)
    trends = collectors.fetch_trends("solid-state battery electrolytes", 10)
    titles = [t["title"] for t in trends]
    assert len(trends) == 2 and "Graph neural networks for chemistry" not in titles
    assert trends[0]["trend_score"] > trends[1]["trend_score"]  # newer ranks higher


def test_dataset_queries_never_fall_back_to_generic_topic():
    from app.sources.collectors import _dataset_queries
    qs = _dataset_queries("Edge AI Mesh Networks")
    assert "artificial intelligence" not in qs
    assert all(len(q.split()) >= 2 for q in qs)


def test_patent_query_fallback_is_topic_agnostic():
    from app.services.patent_search import generate_expanded_queries_fallback
    qs = generate_expanded_queries_fallback("solid-state battery electrolytes")
    joined = " ".join(qs)
    assert "mesh" not in joined and "edge" not in joined
    assert qs[0] == "solid-state battery electrolytes"


def test_patent_validation_failure_does_not_auto_approve(monkeypatch):
    # Old behaviour: any LLM error -> every patent scored 8 (accepted).
    from app.services import patent_scoring

    def fail(*a, **k):
        raise ValueError("model returned prose")

    monkeypatch.setattr(patent_scoring, "generate_json", fail)
    assert patent_scoring.validate_patents_batch([{"patent_number": "US1", "title": "t"}], "topic") == {}


def test_example_json_removed_from_prompts():
    from app.services.analysis_common import strip_example_json
    prompt = 'Analyze X.\n\nYou MUST return a JSON object with the following fields:\n{\n  "score": 85,\n  "a": "reasoning..."\n}\n'
    out = strip_example_json(prompt)
    assert "85" not in out and "reasoning..." not in out and out.startswith("Analyze X.")


def test_graph_relationships_ignore_topic_words():
    from app.services.graph_builder import compute_relationships, get_keywords
    nodes = [
        {"label": "Paper", "id": "1", "text": "edge mesh routing protocol latency"},
        {"label": "Repository", "id": "2", "text": "edge mesh routing protocol latency simulator"},
        {"label": "Dataset", "id": "3", "text": "edge mesh images"},
    ]
    rels = compute_relationships(nodes, get_keywords("edge mesh"))
    assert [(r["a"], r["b"]) for r in rels] == [("1", "2")]


def test_context_trims_instead_of_dropping_later_evidence():
    # Regression: a block that overflowed the budget was dropped with every block after it,
    # so datasets and trends never reached the writer.
    from app.services.analysis_common import fit_context
    papers = "PAPERS:\n" + "\n".join(f"- paper {i} " + "x" * 80 for i in range(100))
    datasets = "DATASETS:\n- dataset A\n- dataset B"
    out = fit_context([papers, datasets], budget=3000)
    assert len(out) <= 3000
    assert "PAPERS:" in out and "truncated" in out
    out2 = fit_context([datasets, papers], budget=3000)
    assert "dataset A" in out2 and "dataset B" in out2  # earlier blocks kept whole
    assert "paper 0" in out2  # the overflowing block is trimmed, not dropped


@pytest.mark.parametrize("title,expected", [
    ("ResQ: Edge AI Mesh Networking for Disaster Triage", "ResQ"),
    ("Decentralized: a study of things", "Decentralized: a study of things"),  # generic head alone never counts
    ("Federated learning over wireless mesh backhaul networks", "Federated learning over wireless mesh"),
])
def test_grounding_term_extraction(title, expected):
    from app.services.analysis_common import _short_name
    assert _short_name(title) == expected


@pytest.mark.parametrize("states,expected", [
    ({"papers": "done", "github": "running"}, "papers_completed"),
    ({"papers": "done", "github": "failed", "patents": "done"}, "patents_completed"),
    ({"papers": "pending"}, "queued"),
])
def test_status_milestone(states, expected):
    from app.pipeline.orchestrator import _milestone
    assert _milestone(states) == expected
