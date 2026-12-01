"""Claim-level support: sentence kinds, exact number checks, support via cited findings."""
import pytest

from app.pipeline import claims as CL
from app.pipeline.quality import SectionSpec, check_sections

VOCAB = ["federated", "averaging", "heterogeneity", "clients", "privacy", "leakage", "noise", "graph",
         "diffusion", "guidance", "benchmark", "partition", "accuracy", "local", "updates", "drift"]


def fake_embed(texts):
    """Bag-of-words vectors over a small vocabulary: similar wording -> high cosine."""
    out = []
    for t in texts:
        toks = CL.tokens(t)
        out.append([float(sum(1 for x in toks if x.startswith(w[:6]))) + 1e-6 for w in VOCAB])
    return out


def test_sentences_keep_abbreviations_together():
    s = CL.sentences("Remedies flagged in the read papers (e.g. error compensation) are not shown here. "
                     "Short one. Results from Smith et al. hold across many client counts.")
    assert s == ["Remedies flagged in the read papers (e.g. error compensation) are not shown here.",
                 "Results from Smith et al. hold across many client counts."]


def test_numbers_normalise_and_skip_finding_ids():
    assert CL.numbers("FATE 6,110 stars; overlap 3.70 (S12-L1)") == {"6110", "3.7"}


@pytest.mark.parametrize("sentence,kind", [
    ("The graph has 78 nodes and 441 relationships.", "meta"),
    ("Implementations are abundant (FATE 6,110 stars; FedML 4,070).", "meta"),
    ("Several papers are abstract-only, and CNN-Mesh (S12) is off-topic.", "meta"),
    ("Overall novelty is low to moderate with narrow, publishable gaps.", "assessment"),
    ("A dedicated patent search is needed before any IP conclusion.", "assessment"),
    ("Heterogeneity erases the gains from local updates in practice (S8-L1).", "claim"),
    ("Over-smoothing remains an active concern in deep message passing.", "claim"),
])
def test_classify(sentence, kind):
    assert CL.classify(sentence) == kind


def test_meta_numbers_must_be_supplied():
    rep = CL.check_support({"kg": "The graph has 78 nodes and 441 relationships overall. "
                                  "The graph has 90 nodes and 441 relationships overall."},
                           pool=["x"], findings={}, facts={"78", "441"}, embed=fake_embed, threshold=0.7)
    meta = rep.of("meta")
    assert [v.supported for v in meta] == [True, False]
    assert "90" in meta[1].reason


def test_claim_supported_by_its_cited_findings_together():
    findings = {"S1-L1": "heterogeneity across clients causes drift",
                "S2-L1": "privacy leakage despite noise"}
    text = "Clients suffer from heterogeneity and drift, and from privacy leakage despite noise (S1-L1, S2-L1)."
    rep = CL.check_support({"s": text}, pool=["diffusion guidance benchmark"], findings=findings, facts=set(),
                           embed=fake_embed, threshold=0.8)
    v = rep.of("claim")[0]
    assert v.supported and v.reason == "cited findings together"


def test_unbacked_claim_is_unsupported():
    rep = CL.check_support({"s": "Diffusion guidance dominates every benchmark in this area today."},
                           pool=["federated averaging with heterogeneity across clients"], findings={},
                           facts=set(), embed=fake_embed, threshold=0.8)
    assert rep.claim_support == 0.0 and rep.summary()["unsupported_claims"]


def test_check_sections_runs_claim_checker_hook():
    spec = SectionSpec(text_fields=["a"], min_chars=10,
                       claim_checker=lambda secs: ([("error", "unsupported_claims", "cite it", "a")],
                                                   {"claim_support": {"claim_support": 0.5}}))
    q = check_sections({"a": "A sufficiently long section body for the test."}, spec)
    assert [i.code for i in q.errors] == ["unsupported_claims"]
    assert q.metrics["claim_support"]["claim_support"] == 0.5


def test_claim_check_off_for_uncalibrated_embedder(monkeypatch):
    from app.core.config import reset_settings
    from app.services import evidence as EV
    monkeypatch.setenv("AROS_EMBEDDINGS", "openai:text-embedding-3-small")
    monkeypatch.delenv("AROS_CLAIM_SUPPORT_THRESHOLD", raising=False)
    reset_settings()
    try:
        assert EV.claim_threshold() is None and not EV.claim_check_applies("fusion")
        monkeypatch.setenv("AROS_CLAIM_SUPPORT_THRESHOLD", "0.62")
        reset_settings()
        assert EV.claim_check_applies("fusion") and not EV.claim_check_applies("gap")
    finally:
        reset_settings()


def test_citation_lists_and_dossier_statements():
    findings = {"S4-L3": "benchmarks lack rigor", "S15-L2": "small benchmark datasets"}
    rep = CL.check_support({"g": "Benchmark rigor: S4-L3 and S15-L2. Weak evidence spans S4-L3 and S9-L1 here."},
                           pool=["unrelated text about diffusion"], findings=findings, facts=set(),
                           embed=fake_embed, threshold=0.99)
    first, second = rep.of("claim")
    assert first.supported and first.reason == "citation list"
    assert not second.supported          # cites an unverified id (S9-L1): no shortcut
    assert CL.classify("Gaps are tied to verified findings.") == "meta"
    assert CL.classify("Patent conclusions are weak because the evidence has none or few.") == "meta"
