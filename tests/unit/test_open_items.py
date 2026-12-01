"""Dataset precision, stemming, open-access landing pages, citation-graph foundations, semantic metric."""
import sys
from pathlib import Path

import pytest

from app.pipeline.quality import stem, topic_relevance
from app.services import deep_read as dr
from app.sources import collectors as C

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "eval"))
import metrics as M  # noqa: E402


# ---------------------------------------------------------------- stemming

@pytest.mark.parametrize("word,expected", [
    ("networks", "network"), ("images", "image"), ("processes", "process"), ("studies", "study"),
    ("learning", "learn"), ("learned", "learn"), ("graphics", "graphic"), ("analysis", "analysis"),
])
def test_stem(word, expected):
    assert stem(word) == expected


def test_relevance_no_longer_prefix_matches():
    assert topic_relevance("graphics rendering benchmark", "graph neural networks") == 0.0
    assert topic_relevance("message passing on graphs with neural networks", "graph neural networks") == 1.0
    # hyphenated topic terms also count when their parts appear
    assert topic_relevance("retrieval augmented generation", "retrieval-augmented generation") == 1.0


# ---------------------------------------------------------------- datasets

def _ds(id_, desc="", downloads=0, likes=0, tags=()):
    return {"id": id_, "description": desc, "downloads": downloads, "likes": likes, "tags": list(tags)}


def test_dataset_filter_rejects_name_only_and_self_referencing_cards():
    items = [
        _ds("FelixOtt/gnss_federated_learning", "Federated Few-Shot Learning for Distributed Interference "
            "Classification in GNSS Data across clients", downloads=140),
        _ds("6HustleLove9/Federated_Learning", "", downloads=3),                       # empty card
        _ds("T/pwc747__paper__P01__high__federated_learning",
            "Northwind Product Reviews Corpus combining customer profiles with store reviews. Derived from "
            "T/pwc747__paper__P03__federated_learning. See https://huggingface.co/datasets/T/x_federated_learning",
            downloads=31),                                                              # self-reference only
        _ds("org/random-federated-learning-thing", "Customer churn tables for retail forecasting.",
            downloads=500, likes=3),                                                    # name says FL, card doesn't
    ]
    kept = [d["id"] for d in C._filter_datasets(items, "federated learning")]
    assert kept == ["FelixOtt/gnss_federated_learning"]


def test_dataset_filter_requires_all_keywords_on_short_topics():
    items = [_ds("a/quantum-nn", "Financial market dataset for evolutionary quantum neural networks", 48),
             _ds("b/gnn-bridge", "Dataset for graph neural networks for bridge swap link prediction", 45)]
    assert [d["id"] for d in C._filter_datasets(items, "graph neural networks")] == ["b/gnn-bridge"]


# ---------------------------------------------------------------- open-access landing pages

ARTICLE = ("<html><head><meta name=\"citation_pdf_url\" content=\"https://pub.example/a.pdf\"></head><body>"
           "<nav>menu</nav><article>" + "<p>Results show the method works well on all benchmarks.</p>" * 120
           + "<h2>Conclusion</h2><p>We conclude.</p><h2>References</h2><p>[1] A. B.</p></article>"
           "<script>var x=1</script></body></html>")


def test_meta_pdf_tag_is_found_either_attribute_order():
    assert dr._META_PDF.search(ARTICLE).group(1) == "https://pub.example/a.pdf"
    flipped = '<meta content="https://p/x.pdf" name="citation_pdf_url">'
    m = dr._META_PDF.search(flipped)
    assert (m.group(1) or m.group(2)) == "https://p/x.pdf"


def test_html_article_text_strips_chrome():
    text = dr.html_article_text(ARTICLE)
    assert "Results show the method works" in text and "References" in text
    assert "var x" not in text and "menu" not in text


# ---------------------------------------------------------------- citation-graph foundations

def test_openalex_foundations_prefers_field_specific_works(monkeypatch):
    seeds = [{"raw_data": {"id": f"https://openalex.org/W{i}"}} for i in range(1, 9)]
    refs = {"results": [
        {"id": f"https://openalex.org/W{i}", "referenced_works": [
            "https://openalex.org/WREALM", "https://openalex.org/WDPR", "https://openalex.org/WBERT",
            *(["https://openalex.org/WRARE"] if i == 1 else [])]}
        for i in range(1, 9)]}
    meta = {"results": [
        {"id": "https://openalex.org/WREALM", "title": "REALM: Retrieval-Augmented Language Model Pre-Training",
         "cited_by_count": 2000, "publication_year": 2020},
        {"id": "https://openalex.org/WDPR", "title": "Dense Passage Retrieval for Open-Domain Question Answering",
         "cited_by_count": 4000, "publication_year": 2020},
        {"id": "https://openalex.org/WBERT", "title": "BERT", "cited_by_count": 120000, "publication_year": 2019},
    ]}
    calls = []

    def fake_get_json(url, params=None, **kw):
        calls.append(params)
        return refs if "referenced_works" in params["select"] else meta

    monkeypatch.setattr(C, "get_json", fake_get_json)
    out = C.openalex_foundations(seeds, k=2)
    assert [o["paper_title"][:5] for o in out] == ["REALM", "Dense"]          # BERT is co-cited but generic
    assert all(o["source"] == "openalex_foundations" for o in out)
    assert "WRARE" not in calls[1]["filter"]                                    # cited by only one seed


def test_foundations_need_enough_seeds(monkeypatch):
    monkeypatch.setattr(C, "get_json", lambda *a, **k: pytest.fail("should not call the API"))
    assert C.openalex_foundations([{"raw_data": {"id": "https://openalex.org/W1"}}]) == []


# ---------------------------------------------------------------- semantic metric helpers

def test_max_similarities_and_threshold():
    sims = M.max_similarities([[1.0, 0.0], [0.0, 1.0]], [[1.0, 0.1], [0.2, 0.2]])
    assert sims[0] > 0.99 and 0.7 < sims[1] < 0.72
    cal = M.best_threshold(pos=[0.9, 0.85, 0.8, 0.6], neg=[0.5, 0.55, 0.65, 0.3])
    assert cal["auc"] > 0.8 and 0.6 <= cal["threshold"] <= 0.8


def test_foundations_rank_by_topic_affinity_with_seed_relative_bar(monkeypatch):
    seeds = [{"raw_data": {"id": f"https://openalex.org/W{i}"}} for i in range(1, 9)]
    refs = {"results": [
        {"id": f"https://openalex.org/W{i}", "cited_by_count": 100,
         "referenced_works": ["https://openalex.org/WREALM", "https://openalex.org/WBERT",
                              "https://openalex.org/WNQ", "https://openalex.org/WREALM2"]}
        for i in range(1, 9)]}
    meta = {"results": [
        {"id": "https://openalex.org/WREALM", "title": "REALM: Retrieval-Augmented LM Pre-Training", "cited_by_count": 1000},
        {"id": "https://openalex.org/WREALM2", "title": "REALM: Retrieval-Augmented LM Pre-Training", "cited_by_count": 900},
        {"id": "https://openalex.org/WBERT", "title": "BERT", "cited_by_count": 100000},
        {"id": "https://openalex.org/WNQ", "title": "Natural Questions", "cited_by_count": 6000},
    ]}
    # on-topic citers: seeds have affinity 0.4 -> bar 0.2. REALM 0.3 kept, BERT 0.016 and NQ 0.1 dropped.
    citers = {"WREALM": 300, "WREALM2": 250, "WBERT": 1600, "WNQ": 600, **{f"W{i}": 40 for i in range(1, 9)}}

    def fake_get_json(url, params=None, **kw):
        f = params["filter"]
        if params.get("group_by") == "referenced_works":       # one grouped count call
            return {"group_by": [{"key": f"https://openalex.org/{k}", "count": v} for k, v in citers.items()]}
        if f.startswith("cites:"):
            pytest.fail("single counts should not be needed")
        return refs if "referenced_works" in params["select"] else meta

    monkeypatch.setattr(C, "get_json", fake_get_json)
    out = C.openalex_foundations(seeds, "retrieval-augmented generation")
    assert [o["paper_title"][:5] for o in out] == ["REALM"]          # duplicate record removed
    assert out[0]["raw_data"]["affinity_bar"] == 0.2


def test_foundations_resolve_seeds_without_openalex_ids(monkeypatch):
    seeds = [{"paper_title": f"Paper {i}", "raw_data": {"externalIds": {"DOI": f"10.1000/p{i}"}}} for i in range(4)]
    seen = []

    def fake_get_json(url, params=None, **kw):
        f = params["filter"]
        if params.get("group_by"):
            return {"group_by": []}
        if f.startswith("doi:"):
            seen.append(f)
            return {"results": [{"id": "https://openalex.org/W" + f[-1]}]}
        return {"results": []}                                   # no references -> no candidates

    monkeypatch.setattr(C, "get_json", fake_get_json)
    assert C.openalex_foundations(seeds, "x") == []
    assert seen == [f"doi:10.1000/p{i}" for i in range(4)]


# ---------------------------------------------------------------- repository noise

def _repo(name, desc):
    return {"name": name, "description": desc, "stars": 100, "topics": []}


@pytest.mark.parametrize("topic,keep,drop", [
    ("graph neural networks",
     ["pytorch_geometric", "gcn"],
     ["nn-zero-to-hero", "chainer", "micrograd"]),
    ("Edge AI Mesh Networks",
     ["MeshClaw"],
     ["awesome-mcp-servers", "3D-Machine-Learning", "AI-Chip"]),
    ("diffusion models image generation",
     ["diffusers", "ControlNet"],
     ["sglang", "vllm-omni", "efficientvit"]),
])
def test_repo_filter_needs_the_topics_specific_words(topic, keep, drop):
    repos = [  # real names/descriptions from live GitHub results (2026-12-01)
        _repo("pytorch_geometric", "Graph Neural Network Library for PyTorch"),
        _repo("gcn", "Implementation of Graph Convolutional Networks in TensorFlow"),
        _repo("nn-zero-to-hero", "Neural Networks: Zero to Hero"),
        _repo("chainer", "A flexible framework of neural networks for deep learning"),
        _repo("micrograd", "A tiny scalar-valued autograd engine and a neural net library on top of it"),
        _repo("MeshClaw", "Bring AI to the Mesh - OpenClaw plugin for Meshtastic LoRa. No Internet"),
        _repo("awesome-mcp-servers", "A collection of MCP servers."),
        _repo("3D-Machine-Learning", "A resource repository for 3D machine learning"),
        _repo("AI-Chip", "A list of ICs and IPs for AI, Machine Learning and Deep Learning."),
        _repo("diffusers", "Diffusers: State-of-the-art diffusion models for image, video, and audio generation"),
        _repo("ControlNet", "Let us control diffusion models!"),
        _repo("sglang", "SGLang is a high-performance serving framework for large language models and multimodal models"),
        _repo("vllm-omni", "A framework for efficient model inference with omni-modality models"),
        _repo("efficientvit", "Efficient vision foundation models for high-resolution generation and perception"),
    ]
    kept = {r["name"] for r in C.filter_repos(repos, topic)}
    assert set(keep) <= kept and not (set(drop) & kept)


# ---------------------------------------------------------------- reader marks a source off-topic

def test_reader_can_mark_a_source_off_topic():
    class R:  # stand-in for a SourceReading row
        ref, full_text, sections, status, error, findings, read_by = "S12", "a facial mesh paper", {}, "full_text", None, None, None
    r = R()
    res = dr.apply_findings(r, {"ref": "S12", "works": [{"claim": "x", "quote": "a facial mesh paper"}],
                                "off_topic": "facial mesh reconstruction, not mesh networking"}, "m")
    assert res["off_topic"] and res["items"] == 0
    assert r.status == "off_topic" and r.findings == [] and "facial mesh" in r.error
    # an explicit null / "none" is not a flag
    r2 = R()
    assert not dr.apply_findings(r2, {"ref": "S12", "off_topic": "null"}, "m").get("off_topic")
    assert dr.readings_quality([res])["items"] == 0
