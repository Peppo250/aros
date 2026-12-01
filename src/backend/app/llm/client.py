"""The single entry point for every model call in AROS.

    from app.llm.client import chat, generate_json, generate_sections, embed_texts

Handles, for any provider:
  * role-based model selection (``main`` for synthesis, ``fast`` for small jobs)
  * a fallback model (AROS_LLM_FALLBACK) when the primary errors
  * per-provider concurrency limits (one local GPU vs. a remote API)
  * JSON extraction that survives <think> blocks, code fences and chatter
  * normalisation of list/dict values into readable text
  * a quality-checked repair loop for structured reports
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field

from app.core.config import get_settings
from app.llm.base import ChatResult, LLMError
from app.core.config import role_config
from app.llm.registry import provider_for_role
from app.pipeline.quality import QualityReport, SectionSpec, check_sections

log = logging.getLogger("aros.llm")

_SEMAPHORES: dict[str, threading.Semaphore] = {}
_SEM_LOCK = threading.Lock()


def _semaphore(key: str, provider) -> threading.Semaphore:
    with _SEM_LOCK:
        if key not in _SEMAPHORES:
            limit = get_settings().llm_concurrency or getattr(provider, "default_concurrency", 2)
            _SEMAPHORES[key] = threading.Semaphore(max(1, limit))
        return _SEMAPHORES[key]


def model_roles(role: str = "main") -> list[str]:
    """Roles to try in order: the requested model, then the fallback model if configured."""
    primary = "fast" if role == "fast" else "llm"
    roles = [primary]
    fb = role_config("fallback")
    if fb.spec and (fb.spec, fb.base_url) != (role_config(primary).spec, role_config(primary).base_url):
        roles.append("fallback")
    return roles


def model_specs(role: str = "main") -> list[str]:
    return [role_config(r).spec for r in model_roles(role)]


def chat(messages: list[dict], *, role: str = "main", json_mode: bool = False,
         temperature: float | None = None, max_tokens: int | None = None) -> ChatResult:
    s = get_settings()
    errors = []
    for r in model_roles(role):
        spec = role_config(r).spec
        try:
            provider = provider_for_role(r)
            # one semaphore per backing service, shared by roles that use the same one
            with _semaphore(f"{spec}|{role_config(r).base_url}", provider):
                return provider.chat(
                    messages,
                    json_mode=json_mode,
                    temperature=s.llm_temperature if temperature is None else temperature,
                    max_tokens=max_tokens or s.llm_max_tokens,
                )
        except LLMError as e:
            log.warning("LLM %s failed: %s", spec, e)
            errors.append(f"{spec}: {e}")
    raise LLMError("all models failed: " + " | ".join(errors))


# ------------------------------------------------------------------ JSON parsing

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def strip_reasoning(text: str) -> str:
    text = _THINK_RE.sub("", text or "")
    # An unterminated <think> (truncated output) -> drop everything up to the JSON.
    if "<think>" in text.lower():
        idx = text.find("{")
        text = text[idx:] if idx != -1 else ""
    return text.strip()


def _balanced_candidates(text: str, open_ch: str, close_ch: str):
    """Yield top-level balanced {...} / [...] substrings, respecting strings."""
    depth, start, in_str, esc = 0, None, False, False
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == open_ch:
            if depth == 0:
                start = i
            depth += 1
        elif ch == close_ch and depth:
            depth -= 1
            if depth == 0 and start is not None:
                yield text[start : i + 1]


def _loads_lenient(candidate: str):
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        # Common small-model slips: trailing commas, smart quotes.
        fixed = re.sub(r",\s*([}\]])", r"\1", candidate).replace("“", '"').replace("”", '"')
        return json.loads(fixed)


def parse_json(text: str, expect: type = dict):
    """Extract the first JSON value of type ``expect`` from model output."""
    text = strip_reasoning(text)
    try:
        val = json.loads(text)
        if isinstance(val, expect):
            return val
    except json.JSONDecodeError:
        pass
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    pools = [fence.group(1)] if fence else []
    pools.append(text)
    open_ch, close_ch = ("{", "}") if expect is dict else ("[", "]")
    for pool in pools:
        for cand in _balanced_candidates(pool, open_ch, close_ch):
            try:
                val = _loads_lenient(cand)
                if isinstance(val, expect):
                    return val
            except json.JSONDecodeError:
                continue
    # A dict wrapping the list we want, e.g. {"queries": [...]}.
    if expect is list:
        for cand in _balanced_candidates(text, "{", "}"):
            try:
                val = _loads_lenient(cand)
            except json.JSONDecodeError:
                continue
            if isinstance(val, dict):
                for v in val.values():
                    if isinstance(v, list):
                        return v
    raise ValueError("no parseable JSON found in model output")


def to_text(value) -> str:
    """Render any JSON value as readable prose/markdown (never a Python repr)."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float, bool)):
        return str(value)
    if isinstance(value, list):
        lines = []
        for item in value:
            t = to_text(item)
            if t:
                lines.append("- " + t.replace("\n", "\n  "))
        return "\n".join(lines)
    if isinstance(value, dict):
        parts = []
        for k, v in value.items():
            t = to_text(v)
            if t:
                label = str(k).replace("_", " ").strip().capitalize()
                parts.append(f"**{label}:** {t}" if "\n" not in t else f"**{label}:**\n{t}")
        return "\n".join(parts)
    return str(value)


def _to_number(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        m = re.search(r"-?\d+(?:\.\d+)?", value)
        return float(m.group(0)) if m else None
    if isinstance(value, dict):  # {"score": 80, "reasoning": "..."}
        for k in ("score", "value"):
            if k in value:
                return _to_number(value[k])
    return None


def normalize_sections(data: dict, spec: SectionSpec) -> dict:
    lowered = {str(k).lower().strip(): v for k, v in data.items()}
    out: dict = {}
    for f in spec.text_fields:
        out[f] = to_text(lowered.get(f))
    for f in spec.number_fields:
        out[f] = _to_number(lowered.get(f))
    if spec.confidence_field:
        c = _to_number(lowered.get(spec.confidence_field))
        if c is not None and c > 1:  # model answered on a 0-100 scale
            c = c / 100.0
        out[spec.confidence_field] = c
    return out


# ------------------------------------------------------------------ structured generation

@dataclass
class StructuredResult:
    sections: dict
    raw: str
    model: str
    latency_ms: int
    quality: QualityReport
    attempts: int
    history: list = field(default_factory=list)


def _schema_hint(spec: SectionSpec) -> str:
    lines = [f'  "{f}": "<substantive analysis in plain prose or markdown bullets>"' for f in spec.text_fields]
    lines += [f'  "{f}": <integer 0-100>' for f in spec.number_fields]
    if spec.confidence_field:
        lines.append(f'  "{spec.confidence_field}": <number 0.0-1.0>')
    return "{\n" + ",\n".join(lines) + "\n}"


STRUCTURED_RULES = (
    "OUTPUT RULES (strict):\n"
    "- Reply with ONE JSON object and nothing else: no preamble, no code fences, no role-play.\n"
    "- Use exactly the keys listed. Every text value is a string with real, specific content "
    "(several sentences or bullet points), never a placeholder like 'reasoning...'.\n"
    "- Ground claims in the supplied evidence: name the specific papers, repositories, patents "
    "or datasets you rely on. If evidence is missing for a section, say so explicitly.\n"
    "- Do not invent papers, patents, numbers or organisations that are not in the evidence."
)


SECTION_REPAIR_CODES = {"copied", "duplicate", "missing_section", "placeholder", "leak", "invalid_reference", "unsupported_claims", "unverified_number"}


def _section_local(quality: QualityReport, spec: SectionSpec) -> bool:
    """True when every error is a per-section problem that section repair can fix."""
    errors = quality.errors
    return bool(errors) and all(i.code in SECTION_REPAIR_CODES and i.field in spec.text_fields for i in errors)


def _repair_sections(best: StructuredResult, spec: SectionSpec, section_context: str, role: str) -> None:
    """Regenerate only the failing sections, one per call, from evidence alone.

    Small models asked to fix a whole report tend to copy the upstream text they can
    see again. A focused single-section prompt without upstream reports avoids that.
    Mutates ``best`` in place when the result scores higher.
    """
    bad = [i.field for i in best.quality.errors if i.code in SECTION_REPAIR_CODES and i.field in spec.text_fields]
    if not bad:
        return
    fields = list(dict.fromkeys(bad))
    original = dict(best.sections)

    def regenerate(f: str) -> tuple[str, str | None, int]:
        others = "\n".join(f"- {k}: {(v or '')[:90]}" for k, v in original.items()
                           if k != f and k in spec.text_fields and v)
        prompt = [
            {"role": "system", "content": (
                "You are a senior research analyst writing ONE section of a research report. "
                f'Reply with a single JSON object: {{"{f}": "<section text>"}}. Write 4-7 specific sentences '
                "grounded in the evidence provided. Name specific papers, repositories, patents or datasets. "
                "Do not invent sources. Do not repeat the openings of the other sections listed.")},
            {"role": "user", "content": (
                f"{section_context}\n\nSECTION TO WRITE: {f} ({f.replace('_', ' ')})\n\n"
                f"Other sections (do not repeat these):\n{others}")},
        ]
        try:
            result = chat(prompt, role=role, json_mode=True, max_tokens=900)
            data = parse_json(result.text, dict)
            return f, to_text(data.get(f) if f in data else next(iter(data.values()), "")), result.latency_ms
        except (ValueError, LLMError) as e:
            log.warning("section repair for %s failed: %s", f, e)
            return f, None, 0

    # Sections are independent: regenerate them concurrently. The per-service semaphore in
    # chat() still serializes them on a single local GPU, so this only speeds up hosted APIs.
    from concurrent.futures import ThreadPoolExecutor

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=min(len(fields), 8)) as pool:
        results = list(pool.map(regenerate, fields))
    best.latency_ms += int((time.perf_counter() - started) * 1000)
    sections = dict(original)
    for f, text, _ in results:
        if text:
            sections[f] = text
    quality = check_sections(sections, spec)
    best.history.append({"attempt": "section_repair", "fields": bad, "score": quality.score,
                         "errors": len(quality.errors)})
    log.info("section repair of %s: score %d -> %d", bad, best.quality.score, quality.score)
    if quality.score > best.quality.score:
        best.sections, best.quality = sections, quality


def generate_sections(messages: list[dict], spec: SectionSpec, *, role: str = "main",
                      section_context: str | None = None) -> StructuredResult:
    """Ask for a JSON report, validate it against the quality spec and repair it.

    1. whole-report attempt; 2. whole-report repair with the exact problems listed;
    3. if specific sections still fail, regenerate just those from ``section_context``.
    """
    s = get_settings()
    convo = [dict(m) for m in messages]
    rules = f"{STRUCTURED_RULES}\n\nRequired JSON shape:\n{_schema_hint(spec)}"
    if convo and convo[0]["role"] == "system":
        convo[0]["content"] = convo[0]["content"].rstrip() + "\n\n" + rules
    else:
        convo.insert(0, {"role": "system", "content": rules})
    base = list(convo)

    best: StructuredResult | None = None
    history = []
    total_ms = 0
    for attempt in range(1, s.llm_repair_attempts + 2):
        result = chat(convo, role=role, json_mode=True)
        total_ms += result.latency_ms
        try:
            data = parse_json(result.text, dict)
            sections = normalize_sections(data, spec)
            quality = check_sections(sections, spec)
        except ValueError as e:
            sections = normalize_sections({}, spec)
            quality = check_sections(sections, spec)
            quality.add("error", "unparseable", f"model output was not valid JSON: {e}")
        history.append({"attempt": attempt, "model": result.label, "latency_ms": result.latency_ms,
                        "score": quality.score, "errors": len(quality.errors)})
        log.info("structured attempt %d via %s: score=%d errors=%d (%d ms)",
                 attempt, result.label, quality.score, len(quality.errors), result.latency_ms)
        candidate = StructuredResult(sections, result.text, result.label, total_ms, quality, attempt, history)
        if best is None or quality.score > best.quality.score:
            best = candidate
        if quality.passed:
            break
        if section_context and _section_local(quality, spec):
            # Every failure is confined to specific sections: fixing just those is
            # cheaper and, measured on real runs, far more effective than asking a
            # small model to rewrite the whole report (85->85, 55->55, 75->85 vs
            # section repair reaching 100 in all three).
            break
        # Repair: show the model its own answer and exactly what failed the standard.
        convo = base + [
            {"role": "assistant", "content": strip_reasoning(result.text)[:6000]},
            {"role": "user", "content": (
                "Your answer did not meet the quality standard:\n" + quality.feedback() +
                "\n\nReturn the complete corrected JSON object with every key, fixing these problems."
            )},
        ]
    best.latency_ms = total_ms
    best.history = history
    best.attempts = len(history)
    if not best.quality.passed and section_context:
        _repair_sections(best, spec, section_context, role)
    return best


def generate_json(messages: list[dict], *, expect: type = dict, role: str = "fast",
                  retries: int = 1, max_tokens: int = 800):
    """Small structured jobs (query expansion, classification). Raises ValueError on failure.

    ``max_tokens`` is deliberately tight: a small job should never be able to burn a
    report-sized budget (a model looping on a list costs minutes on local hardware).
    """
    last_err: Exception | None = None
    for _ in range(retries + 1):
        result = chat(messages, role=role, json_mode=True, max_tokens=max_tokens)
        try:
            return parse_json(result.text, expect)
        except ValueError as e:
            last_err = e
    raise ValueError(f"could not get valid JSON: {last_err}")


# ------------------------------------------------------------------ embeddings

def embed_texts(texts: list[str], batch_size: int = 32) -> list[list[float]]:
    spec = role_config("embeddings").spec
    provider = provider_for_role("embeddings")
    if not hasattr(provider, "embed"):
        raise LLMError(f"provider for {spec!r} does not support embeddings "
                       "(Anthropic has no embeddings API: use ollama, openai or voyage for AROS_EMBEDDINGS)")
    vectors: list[list[float]] = []
    for i in range(0, len(texts), batch_size):
        vectors.extend(provider.embed(texts[i : i + batch_size]))
    return vectors


def embedding_model_label() -> str:
    return role_config("embeddings").spec


def timed(fn, *args, **kwargs):
    start = time.perf_counter()
    out = fn(*args, **kwargs)
    return out, int((time.perf_counter() - start) * 1000)
