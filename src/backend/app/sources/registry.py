"""Pluggable evidence sources.

A source is any function ``collect(db, project_id, topic) -> dict`` that stores
rows for the project and returns at least ``{"inserted": int, "fetched": int}``.
Enable a subset with AROS_SOURCES=papers,github,...; add your own with::

    from app.sources.registry import register_source
    register_source("my_source", my_collect_fn)
"""
from __future__ import annotations

from typing import Callable

Collector = Callable[..., dict]
_SOURCES: dict[str, Collector] = {}
_builtin_loaded = False


def register_source(name: str, fn: Collector) -> None:
    _SOURCES[name] = fn


def get_source(name: str) -> Collector:
    _ensure_builtin()
    if name not in _SOURCES:
        raise KeyError(f"unknown source {name!r}; available: {', '.join(sorted(_SOURCES))}")
    return _SOURCES[name]


def available_sources() -> list[str]:
    _ensure_builtin()
    return sorted(_SOURCES)


def _ensure_builtin() -> None:
    global _builtin_loaded
    if not _builtin_loaded:
        _builtin_loaded = True
        from app.sources import collectors  # noqa: F401  (registers built-ins)
