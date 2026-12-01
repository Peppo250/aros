from app.pipeline.quality import (
    EvidenceSpec,
    SectionSpec,
    check_evidence,
    check_sections,
    evidence_confidence,
    topic_relevance,
)


def test_topic_relevance_word_boundaries_and_plurals():
    topic = "Edge AI Mesh Networks"
    assert topic_relevance("Mesh network routing for edge AI devices", topic) == 1.0
    assert topic_relevance("Painting with oil", topic) == 0.0
    assert topic_relevance("Federated learning on edge devices", topic) == 0.25


def test_topic_relevance_works_for_any_topic():
    assert topic_relevance("Solid-state battery electrolytes for EVs",
                           "solid-state battery electrolytes") == 1.0


def _sections(**over):
    base = {"summary": "A specific analysis citing PyTorch Geometric and the OGB benchmark in detail.",
            "risks": "Prior art from US1234 overlaps the routing claim; mitigation is narrowing scope.",
            "score": 72}
    base.update(over)
    return base


SPEC = SectionSpec(text_fields=["summary", "risks"], number_fields=["score"], min_chars=40)


def test_check_sections_passes_good_output():
    r = check_sections(_sections(), SPEC)
    assert r.passed and r.score == 100


def test_check_sections_flags_placeholders_missing_and_range():
    r = check_sections(_sections(summary="detailed analysis...", risks="", score=140), SPEC)
    codes = {i.code for i in r.errors}
    assert codes == {"placeholder", "missing_section", "score_range"}
    assert r.score < 60


def test_check_sections_flags_leaked_reasoning():
    r = check_sections(_sections(summary="<think>hmm</think> The answer is long enough to pass."), SPEC)
    assert any(i.code == "leak" for i in r.errors)


def test_grounding_requires_named_evidence():
    spec = SectionSpec(text_fields=["summary", "risks"], min_chars=10,
                       grounding_terms=["PyTorch Geometric", "OGB benchmark", "Neo4j GDS"], min_grounding=2)
    assert check_sections(_sections(), spec).passed
    ungrounded = _sections(summary="Generic statements about the field with nothing specific.",
                           risks="There may be some risks involved in general terms.")
    r = check_sections(ungrounded, spec)
    assert any(i.code == "ungrounded" for i in r.errors)


def test_evidence_gate_blocks_thin_evidence():
    r = check_evidence({"papers": 2, "citations": 1}, ["mesh networks"], "mesh networks", EvidenceSpec(min_total=8))
    assert not r.passed and r.errors[0].code == "insufficient_evidence"


def test_evidence_gate_warns_on_off_topic_and_empty_sources():
    texts = ["cooking recipes"] * 8 + ["edge ai mesh"] * 2
    r = check_evidence({"papers": 10, "datasets": 0}, texts, "edge ai mesh", EvidenceSpec(min_total=8))
    assert r.passed
    assert {i.code for i in r.issues} == {"low_relevance", "empty_source"}


def test_evidence_confidence_caps_thin_evidence():
    assert evidence_confidence({"a": 20, "b": 20}) == 1.0
    assert evidence_confidence({"a": 2, "b": 0, "c": 0}) < 0.25


def test_citing_unverified_findings_is_an_error():
    spec = SectionSpec(text_fields=["summary", "risks"], min_chars=40, valid_finding_ids={"S1-L1", "S2-W1"})
    ok = check_sections(_sections(summary="Builds on S2-W1 and fixes S1-L1, which the paper states clearly."), spec)
    assert ok.passed
    bad = check_sections(_sections(summary="Builds on S2-W1 but also S10-L1, a quote AROS could not verify."), spec)
    assert any(i.code == "invalid_reference" and "S10-L1" in i.message for i in bad.errors)


def test_canonical_work_filter_rejects_generic_highly_cited_papers():
    from app.pipeline.quality import is_on_topic_work
    topic = "graph neural networks"
    assert is_on_topic_work("Graph Attention Networks", "novel neural network architectures on graphs", topic)
    # LeCun et al. 1998: abstract mentions "graph transformer networks" and "neural networks"
    assert not is_on_topic_work("Gradient-based learning applied to document recognition",
                                "multilayer neural networks ... graph transformer networks", topic)
    # T5 for "federated learning": matches only the generic word
    assert not is_on_topic_work("Exploring the Limits of Transfer Learning with a Unified Text-to-Text Transformer",
                                "transfer learning ...", "federated learning")
    assert is_on_topic_work("Communication-Efficient Learning of Deep Networks from Decentralized Data",
                            "we advocate federated learning ...", "federated learning")


def test_copied_from_upstream_stage_is_an_error():
    upstream = ("The field of Edge AI Mesh Networks is characterized by a focus on decentralized, "
                "low-power, and secure communication systems with growing research activity.")
    spec = SectionSpec(text_fields=["summary", "risks"], min_chars=40, reference_texts=[upstream])
    r = check_sections(_sections(summary=upstream + " Extra sentence."), spec)
    assert any(i.code == "copied" and i.field == "summary" for i in r.errors)
    assert check_sections(_sections(), spec).passed


def test_duplicate_sections_are_errors():
    text = "Exactly the same long paragraph about mesh routing, repeated in two sections of the report."
    r = check_sections(_sections(summary=text, risks=text), SPEC)
    assert any(i.code == "duplicate" for i in r.errors)
