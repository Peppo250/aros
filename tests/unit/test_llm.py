import json

import pytest

from app.core.config import reset_settings
from app.llm import registry
from app.llm.base import ChatResult, LLMError
from app.llm.client import chat, embed_texts, generate_json, generate_sections, parse_json, to_text
from app.pipeline.quality import SectionSpec


# ---------------------------------------------------------------- spec parsing

@pytest.mark.parametrize("spec,expected", [
    ("ollama:qwen3:8b", ("ollama", None, "qwen3:8b")),
    ("ollama:hf.co/bartowski/allura-org_remnant-qwen3-8b-GGUF:Q4_K_M",
     ("ollama", None, "hf.co/bartowski/allura-org_remnant-qwen3-8b-GGUF:Q4_K_M")),
    ("openai:gpt-4o-mini", ("openai", None, "gpt-4o-mini")),
    ("openai:local-model@http://localhost:1234/v1", ("openai", "http://localhost:1234/v1", "local-model")),
    ("anthropic:claude-sonnet-5-5", ("anthropic", None, "claude-sonnet-5-5")),
])
def test_parse_spec(spec, expected):
    assert registry.parse_spec(spec) == expected


@pytest.mark.parametrize("bad", ["", "ollama", "ollama:", ":model"])
def test_parse_spec_rejects_bad(bad):
    with pytest.raises(LLMError):
        registry.parse_spec(bad)


def test_unknown_provider_lists_available():
    with pytest.raises(LLMError, match="Available"):
        registry.get_provider("nope:model")


def test_builtin_providers_instantiate_without_network(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    reset_settings()
    for spec in ("ollama:m", "openai:m", "openrouter:m", "lmstudio:m", "vllm:m", "anthropic:m"):
        p = registry.get_provider(spec)
        assert p.model == "m"


# ---------------------------------------------------------------- plug-and-play

def test_custom_provider_plugs_in(scripted):
    provider = scripted(['{"ok": true}'])
    result = chat([{"role": "user", "content": "hi"}])
    assert result.text == '{"ok": true}'
    assert result.label == "scripted:test-model"
    assert provider.calls[0]["messages"][0]["content"] == "hi"


def test_fallback_model_used_when_primary_fails(monkeypatch):
    class Broken:
        name, model, default_concurrency = "broken", "x", 1

        def chat(self, *a, **k):
            raise LLMError("down")

    class Works:
        name, model, default_concurrency = "works", "y", 1

        def chat(self, *a, **k):
            return ChatResult(text="fine", model="y", provider="works")

    registry.register_provider("broken", lambda model, base_url=None: Broken())
    registry.register_provider("works", lambda model, base_url=None: Works())
    monkeypatch.setenv("AROS_LLM", "broken:x")
    monkeypatch.setenv("AROS_LLM_FALLBACK", "works:y")
    reset_settings()
    assert chat([{"role": "user", "content": "q"}]).text == "fine"


def test_embeddings_go_through_registry(scripted):
    scripted(["unused"])
    vecs = embed_texts(["a", "bbb"])
    assert vecs == [[1.0, 1.0, 0.0], [3.0, 1.0, 0.0]]


# ---------------------------------------------------------------- JSON robustness

@pytest.mark.parametrize("raw", [
    '{"a": 1}',
    '<think>I should answer {"wrong": 0}</think>{"a": 1}',
    'Sure! Here you go:\n```json\n{"a": 1}\n```\nHope that helps.',
    '{"a": 1,}',
    'prefix text {"a": 1} suffix {"b": 2}',
])
def test_parse_json_variants(raw):
    assert parse_json(raw)["a"] == 1


def test_parse_json_strings_with_braces():
    assert parse_json('{"a": "use {x} here", "b": "}"}') == {"a": "use {x} here", "b": "}"}


def test_parse_json_list_inside_dict():
    assert parse_json('{"queries": ["x", "y"]}', list) == ["x", "y"]


def test_parse_json_raises_on_garbage():
    with pytest.raises(ValueError):
        parse_json("no json here")


def test_to_text_never_returns_python_repr():
    text = to_text({"key_points": ["one", "two"], "risk": {"level": "high"}})
    assert "[" not in text and "{" not in text
    assert "- one" in text and "**Risk:**" in text


# ---------------------------------------------------------------- quality repair loop

SPEC = SectionSpec(text_fields=["summary", "risks"], number_fields=["score"],
                   confidence_field="confidence", min_chars=20)
GOOD = json.dumps({"summary": "A grounded, specific summary of the evidence.",
                   "risks": "Specific risk analysis with named prior art.",
                   "score": 70, "confidence": 0.6})


def test_generate_sections_passes_first_time(scripted):
    p = scripted([GOOD])
    r = generate_sections([{"role": "system", "content": "sys"}, {"role": "user", "content": "go"}], SPEC)
    assert r.quality.passed and r.attempts == 1
    assert p.calls[0]["json_mode"] is True
    assert "OUTPUT RULES" in p.calls[0]["messages"][0]["content"]


def test_generate_sections_repairs_placeholder_output(scripted):
    bad = json.dumps({"summary": "detailed analysis...", "risks": "", "score": 150})
    p = scripted([bad, GOOD])
    r = generate_sections([{"role": "user", "content": "go"}], SPEC)
    assert r.attempts == 2 and r.quality.passed
    repair_prompt = p.calls[1]["messages"][-1]["content"]
    assert "did not meet the quality standard" in repair_prompt
    assert "risks" in repair_prompt and "score" in repair_prompt


def test_generate_sections_keeps_best_when_repair_fails(scripted):
    scripted(["not json at all"])
    r = generate_sections([{"role": "user", "content": "go"}], SPEC)
    assert not r.quality.passed
    assert r.attempts == 2
    assert any(i.code == "unparseable" for i in r.quality.issues)


def test_section_repair_fixes_only_failing_section(scripted):
    same = "An identical paragraph that the model pasted into both sections of the report."
    dup = json.dumps({"summary": same, "risks": same, "score": 60, "confidence": 0.5})
    fixed = json.dumps({"risks": "Distinct risk analysis naming prior art US1234 and the ResQ project."})
    p = scripted([dup, fixed])
    r = generate_sections([{"role": "user", "content": "go"}], SPEC, section_context="TOPIC: x\nKEY EVIDENCE: ResQ")
    assert r.quality.passed, r.quality.feedback()
    assert r.sections["summary"] == same and "US1234" in r.sections["risks"]
    assert r.history[-1]["attempt"] == "section_repair" and r.history[-1]["fields"] == ["risks"]
    # section-local failure skips the (slow, ineffective) whole-report retry
    assert len(p.calls) == 2 and r.attempts == 1
    repair_prompt = p.calls[-1]["messages"][1]["content"]
    assert "SECTION TO WRITE: risks" in repair_prompt and "KEY EVIDENCE" in repair_prompt


def test_global_failure_still_gets_whole_report_retry(scripted):
    p = scripted(["not json", GOOD])
    r = generate_sections([{"role": "user", "content": "go"}], SPEC, section_context="TOPIC: x")
    assert r.quality.passed and r.attempts == 2 and len(p.calls) == 2


def test_section_repair_not_used_without_context(scripted):
    same = "An identical paragraph that the model pasted into both sections of the report."
    scripted([json.dumps({"summary": same, "risks": same, "score": 60, "confidence": 0.5})])
    r = generate_sections([{"role": "user", "content": "go"}], SPEC)
    assert not r.quality.passed and r.attempts == 2


def test_confidence_on_100_scale_normalised(scripted):
    scripted([json.dumps({"summary": "x" * 30, "risks": "y" * 30, "score": 50, "confidence": 85})])
    r = generate_sections([{"role": "user", "content": "go"}], SPEC)
    assert r.sections["confidence"] == 0.85


def test_generate_json_list(scripted):
    scripted(['{"queries": ["a b", "c d"]}'])
    assert generate_json([{"role": "user", "content": "q"}], expect=list) == ["a b", "c d"]
