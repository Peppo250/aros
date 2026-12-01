import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "eval"))
import metrics as M  # noqa: E402


def test_prf_and_f2():
    r = M.prf(tp=6, fp=4, fn=2, beta=2)
    assert r["precision"] == pytest.approx(0.6) and r["recall"] == pytest.approx(0.75)
    # F2 = 5PR / (4P + R)
    assert r["f2"] == pytest.approx(5 * 0.6 * 0.75 / (4 * 0.6 + 0.75))
    assert M.prf(0, 0, 0)["f1"] == 0.0


def test_rouge_n_hand_computed():
    r = M.rouge_n("the cat sat on the mat", "the cat is on the mat", 1)
    # overlap: the x2, cat, on, mat = 5 of 6 tokens each side
    assert r["precision"] == pytest.approx(5 / 6) and r["recall"] == pytest.approx(5 / 6)
    r2 = M.rouge_n("the cat sat on the mat", "the cat is on the mat", 2)
    # bigrams overlap: "the cat", "on the", "the mat" = 3 of 5
    assert r2["precision"] == pytest.approx(3 / 5)


def test_rouge_l():
    r = M.rouge_l("a b c d e", "a x c y e")
    assert r["precision"] == pytest.approx(3 / 5) and r["f1"] == pytest.approx(3 / 5)
    assert M.rouge_l("", "a")["f1"] == 0.0


def test_bleu_identity_and_bounds():
    s = "graph neural networks learn node representations by message passing"
    assert M.bleu(s, [s]) == pytest.approx(1.0)
    assert M.bleu("completely unrelated words here today", [s]) < 0.1
    assert 0 < M.bleu("graph neural networks learn by message passing", [s]) < 1


def test_bleu_brevity_penalty():
    ref = "one two three four five six seven eight"
    short = M.bleu("one two three four", [ref])
    assert short < M.bleu("one two three four five six seven eight", [ref])
    assert short == pytest.approx(math.exp(1 - 8 / 4) * 1.0, rel=0.2)


def test_title_match():
    assert M.title_match("Graph Attention Networks", "Graph attention networks.")
    assert M.title_match("How Powerful are Graph Neural Networks?", "How powerful are graph neural networks")
    assert not M.title_match("Graph Attention Networks", "Attention Is All You Need")


def test_citation_precision_flags_hallucinations():
    text = ('As shown in "Semi-Supervised Classification with Graph Convolutional Networks" and '
            '"A Totally Invented Paper About Graphs", plus patent US10452382B2.')
    r = M.citation_precision(text, ["Semi-Supervised Classification with Graph Convolutional Networks"], ["US10452382B2"])
    assert r["cited"] == 3 and r["verified"] == 2
    assert r["unverified_examples"] == ["A Totally Invented Paper About Graphs"]


def test_apostrophes_are_not_quotes():
    text = ("The field's novelty is moderate, with seminal works like 'Advances and Open Problems in "
            "Federated Learning' and the authors' \"SCAFFOLD: Stochastic Controlled Averaging\" method.")
    titles = M.extract_citations(text)["titles"]
    assert titles == ["Advances and Open Problems in Federated Learning", "SCAFFOLD: Stochastic Controlled Averaging"]


def test_finding_id_citations():
    r = M.finding_id_citations("As S3-L1 and S7-Q2 show (but not S9-W4), ...", {"S3-L1", "S7-Q2"})
    assert r["cited"] == 3 and r["valid"] == 2 and r["invalid_examples"] == ["S9-W4"]
    assert M.finding_id_citations("no ids here", {"S1-W1"})["precision"] is None


def test_lowercase_quoted_terms_are_not_citations():
    assert M.extract_citations('we study "diffusion for image generation" here')["titles"] == []


def test_concept_coverage_aliases():
    r = M.concept_coverage("Uses FedAvg under non-IID data.", ["federated averaging|fedavg", "non-iid|heterogeneous", "privacy"])
    assert r["covered"] == 2 and r["recall"] == pytest.approx(2 / 3)


def test_support_scores_detects_unsupported_text():
    docs = ["Graph convolutional networks aggregate features from neighbouring nodes for node classification tasks."]
    grounded = "Graph convolutional networks aggregate features from neighbouring nodes for classification."
    invented = "Quantum blockchain marketing synergies will revolutionise every enterprise next quarter."
    assert M.support_scores(grounded, docs)["rouge2_precision"] > 0.6
    assert M.support_scores(invented, docs)["rouge2_precision"] == 0.0


def test_support_bleu_not_crushed_by_long_sources():
    # A faithful one-sentence paraphrase of a long abstract must not score ~0
    # because of BLEU's brevity penalty (regression: references were whole abstracts).
    abstract = ("Graph convolutional networks aggregate features from neighbouring nodes. " * 2 +
                "We evaluate on citation networks and knowledge graphs. Results show strong accuracy gains. " * 3)
    s = M.support_scores("Graph convolutional networks aggregate features from neighbouring nodes.", [abstract])
    assert s["bleu"] > 0.5


def test_percentile():
    assert M.percentile([1, 2, 3, 4], 0.5) == 2.5
    assert M.percentile([5], 0.95) == 5
    assert M.percentile([], 0.5) is None
