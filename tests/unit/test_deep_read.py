"""Deep reading: sectioning, quote verification, findings, directions traceability."""
from types import SimpleNamespace

import pytest

from app.services import deep_read as dr

PAPER = """Graph Attention Networks
Abstract
We present graph attention networks (GATs), novel neural network architectures that operate on
graph-structured data, leveraging masked self-attentional layers.
1 Introduction
Convolutional neural networks have been successfully applied to tackle problems such as image
classification. Many interesting tasks involve data that can not be represented in a grid-like structure.
4 Experiments
Our models achieve state-of-the-art results across four established transductive and inductive graph
benchmarks: the Cora, Citeseer and Pubmed citation network datasets, as well as a protein-protein
interaction dataset (wherein test graphs remain unseen during training).
5 Conclusions
We have presented graph attention networks. A limitation of our current implementation is that it
relies on sparse matrix operations whose support is limited in current frameworks; we leave a
more efficient implementation to future work. Extending the model to incorporate edge features
remains an open problem.
References
[1] A. Author. Some paper. 2015.
"""


def test_split_sections_finds_key_sections_and_stops_at_references():
    secs = dr.split_sections(PAPER)
    assert "results" in secs and "conclusion" in secs
    assert "state-of-the-art" in secs["results"]
    assert "Some paper" not in " ".join(secs.values())


def test_cue_passages_catch_limitations_without_headings():
    cues = dr.cue_passages(PAPER)
    assert "limitation of our current implementation" in cues and "open problem" in cues


@pytest.mark.parametrize("quote,ok", [
    ("Our models achieve state-of-the-art results across four established transductive and inductive graph "
     "benchmarks", True),
    ("Our  models achieve STATE-OF-THE-ART results across four established", True),   # whitespace/case
    ("A limitation of our current implementation is that it relies on sparse matrix operations", True),
    ("GATs reduce training cost by 90% compared to GCNs on every benchmark we tried", False),  # invented
    ("short", False),
])
def test_quote_verification(quote, ok):
    assert dr.quote_verified(quote, dr._norm(PAPER)) is ok


def test_quote_verification_handles_pdf_ligatures():
    # PDFs often encode "fi" as the single ligature character; quotes must still verify.
    assert dr.quote_verified("signiﬁcant improvements were observed across all settings tested here",
                             dr._norm("significant improvements were observed across all settings tested here"))


def _reading(text=PAPER):
    return SimpleNamespace(ref="S3", full_text=text, sections={}, findings=None, read_by=None)


def test_apply_findings_ids_and_verification():
    r = _reading()
    res = dr.apply_findings(r, {
        "works": [{"claim": "SOTA on Cora/Citeseer/Pubmed/PPI",
                   "quote": "Our models achieve state-of-the-art results across four established transductive",
                   "section": "results"}],
        "limitations": [{"claim": "Depends on sparse ops",
                         "quote": "relies on sparse matrix operations whose support is limited in current frameworks"},
                        {"claim": "Invented", "quote": "the model completely fails on graphs with more than ten nodes"}],
        "open_questions": [{"claim": "Edge features", "quote": "Extending the model to incorporate edge features remains an open problem"}],
    }, "test-model")
    ids = {f["id"]: f["verified"] for f in r.findings}
    assert ids == {"S3-W1": True, "S3-L1": True, "S3-L2": False, "S3-Q1": True}
    assert res["items"] == 4 and res["verified"] == 3 and len(res["unverified"]) == 1


def test_parse_readings_shapes():
    assert set(dr.parse_readings({"readings": [{"ref": "S1"}, {"ref": "S2"}]})) == {"S1", "S2"}
    assert set(dr.parse_readings([{"ref": "S4"}])) == {"S4"}
    assert set(dr.parse_readings({"ref": "S5", "works": []})) == {"S5"}


FINDINGS = [
    (SimpleNamespace(ref="S1", title="P1", year=2020), {"id": "S1-W1", "kind": "works", "claim": "a", "verified": True}),
    (SimpleNamespace(ref="S1", title="P1", year=2020), {"id": "S1-L1", "kind": "limitation", "claim": "b", "verified": True}),
    (SimpleNamespace(ref="S2", title="P2", year=2021), {"id": "S2-L1", "kind": "limitation", "claim": "c", "verified": True}),
    (SimpleNamespace(ref="S3", title="P3", year=2022), {"id": "S3-Q1", "kind": "open_question", "claim": "d", "verified": True}),
]


def _direction(i, addresses, builds=()):
    return {"title": f"Direction {i}", "rationale": "x" * 130, "addresses": list(addresses),
            "builds_on": list(builds), "first_experiment": "y" * 70, "risks": "z"}


def test_directions_must_trace_to_verified_problems(monkeypatch):
    monkeypatch.setattr(dr, "verified_findings", lambda db, pid: FINDINGS)
    good = {"directions": [_direction(1, ["S1-L1", "S2-L1"], ["S1-W1"]), _direction(2, ["S3-Q1"]),
                           _direction(3, ["S2-L1"]), _direction(4, ["S1-L1"])],
            "questions_for_user": ["Do you have labelled data?", "What compute do you have?"]}
    cleaned, problems = dr.validate_directions(None, "p", good)
    assert problems == []
    assert cleaned["directions"][0]["papers"] == ["S1", "S2"]
    m = dr.directions_metrics(cleaned)
    assert m["traceability"] == 1.0 and m["multi_source"] == 1

    bad = {"directions": [_direction(1, ["S1-W1"]), _direction(2, ["S9-L4"])],
           "questions_for_user": ["Tell me your budget"]}
    _, problems = dr.validate_directions(None, "p", bad)
    text = " ".join(problems)
    assert "must address at least one verified limitation" in text      # a 'works' id is not a problem
    assert "unknown or non-problem ids ['S9-L4']" in text                  # invented id
    assert "at least 4 directions" in text and "ending with '?'" in text
