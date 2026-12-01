"""Backward-compatible shim. New code should use ``app.llm.client`` directly.

The ``primary_model``/``fallback_model`` arguments are ignored: models are chosen
by configuration (AROS_LLM / AROS_LLM_FAST / AROS_LLM_FALLBACK), so the code base
never hard-codes a model name.
"""
from app.llm.client import chat


def run_ollama_chat(messages, primary_model=None, fallback_model=None, role="main", json_mode=False):
    result = chat(messages, role=role, json_mode=json_mode)
    return result.text, result.label
