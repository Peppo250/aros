"""A small dependency-graph executor for pipeline stages.

Pure Python, no DB or network: stages are callables, so the scheduler is fully
unit-testable. Independent stages run concurrently in a thread pool (all stage
work is I/O-bound: HTTP, database, model servers).

Stage outcome semantics
  done      succeeded and met its quality standard
  degraded  succeeded but with quality issues (downstream still runs)
  skipped   intentionally not run (disabled, optional service unavailable)
  failed    raised after all retries; dependants of a *required* failed
            stage are skipped, dependants of an *optional* one still run
"""
from __future__ import annotations

import logging
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from typing import Callable

log = logging.getLogger("aros.pipeline")

OK_STATES = {"done", "degraded", "skipped"}


class SkipStage(Exception):
    """Raise from a stage to mark it skipped (e.g. an optional service is down)."""


class DegradedStage(Exception):
    """Raise from a stage to mark it degraded but keep its output."""

    def __init__(self, message: str, output: dict | None = None, issues: list | None = None, score: float | None = None):
        super().__init__(message)
        self.output = output or {}
        self.issues = issues or []
        self.score = score


class GateFailed(Exception):
    """A quality gate refused to continue; required dependants are skipped."""

    def __init__(self, message: str, issues: list | None = None, output: dict | None = None):
        super().__init__(message)
        self.issues = issues or []
        self.output = output or {}


@dataclass
class Stage:
    name: str
    fn: Callable[[], dict | None]
    deps: list[str] = field(default_factory=list)
    optional: bool = False      # failure does not block dependants
    retries: int = 0
    retry_delay_s: float = 2.0


@dataclass
class StageState:
    name: str
    status: str = "pending"
    attempts: int = 0
    started: float | None = None
    finished: float | None = None
    output: dict = field(default_factory=dict)
    issues: list = field(default_factory=list)
    quality_score: float | None = None
    error: str | None = None

    @property
    def duration_ms(self) -> int | None:
        if self.started is None or self.finished is None:
            return None
        return int((self.finished - self.started) * 1000)


class PipelineRunner:
    def __init__(self, stages: list[Stage], max_workers: int = 6,
                 on_update: Callable[[StageState], None] | None = None,
                 completed: dict[str, StageState] | None = None):
        names = [s.name for s in stages]
        if len(names) != len(set(names)):
            raise ValueError("duplicate stage names")
        for s in stages:
            missing = [d for d in s.deps if d not in names]
            if missing:
                raise ValueError(f"stage {s.name!r} depends on unknown {missing}")
        self.stages = {s.name: s for s in stages}
        self.max_workers = max_workers
        self.on_update = on_update or (lambda st: None)
        self.states = {n: StageState(n) for n in names}
        # Resume support: stages already done in a previous attempt are not re-run.
        for n, st in (completed or {}).items():
            if n in self.states and st.status in OK_STATES:
                self.states[n] = st
        self._check_acyclic()

    def _check_acyclic(self) -> None:
        visiting, done = set(), set()

        def visit(n):
            if n in done:
                return
            if n in visiting:
                raise ValueError(f"dependency cycle at {n!r}")
            visiting.add(n)
            for d in self.stages[n].deps:
                visit(d)
            visiting.discard(n)
            done.add(n)

        for n in self.stages:
            visit(n)

    def _emit(self, st: StageState) -> None:
        try:
            self.on_update(st)
        except Exception:  # persistence problems must not kill the run
            log.exception("on_update failed for stage %s", st.name)

    def _blocked(self, stage: Stage) -> str | None:
        """Return a reason if a dependency outcome means this stage cannot run."""
        for d in stage.deps:
            dep = self.states[d]
            if dep.status == "failed" and not self.stages[d].optional:
                return f"required dependency '{d}' failed"
            if dep.status == "skipped" and dep.error and dep.error.startswith("blocked:"):
                if not self.stages[d].optional:
                    return f"required dependency '{d}' was skipped"
        return None

    def _ready(self, stage: Stage) -> bool:
        return all(self.states[d].status in OK_STATES | {"failed"} for d in stage.deps)

    def _run_one(self, stage: Stage) -> StageState:
        st = self.states[stage.name]
        st.started = time.perf_counter()
        st.status = "running"
        self._emit(st)
        for attempt in range(1, stage.retries + 2):
            st.attempts = attempt
            try:
                out = stage.fn() or {}
                st.output = out if isinstance(out, dict) else {"result": out}
                st.status = "done"
                if isinstance(out, dict) and out.get("_quality"):
                    q = out.pop("_quality")
                    st.issues = q.get("issues", [])
                    st.quality_score = q.get("score")
                    if not q.get("passed", True):
                        st.status = "degraded"
                break
            except SkipStage as e:
                st.status, st.error = "skipped", str(e)
                break
            except DegradedStage as e:
                st.status, st.error = "degraded", str(e)
                st.output, st.issues, st.quality_score = e.output, e.issues, e.score
                break
            except GateFailed as e:
                st.status, st.error = "failed", str(e)
                st.issues, st.output = e.issues, e.output
                break  # gates are deterministic; retrying cannot help
            except Exception as e:  # noqa: BLE001
                st.error = f"{type(e).__name__}: {e}"
                log.warning("stage %s attempt %d failed: %s", stage.name, attempt, st.error)
                if attempt <= stage.retries:
                    time.sleep(stage.retry_delay_s * attempt)
                else:
                    st.status = "failed"
        st.finished = time.perf_counter()
        return st

    def run(self) -> dict[str, StageState]:
        pending = [n for n, st in self.states.items() if st.status not in OK_STATES]
        running: dict[Future, str] = {}
        with ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="aros-stage") as pool:
            while pending or running:
                progressed = False
                for name in list(pending):
                    stage = self.stages[name]
                    reason = self._blocked(stage)
                    if reason:
                        st = self.states[name]
                        st.status, st.error = "skipped", f"blocked: {reason}"
                        self._emit(st)
                        pending.remove(name)
                        progressed = True
                    elif self._ready(stage):
                        running[pool.submit(self._run_one, stage)] = name
                        pending.remove(name)
                        progressed = True
                if not running:
                    if pending and not progressed:
                        raise RuntimeError(f"pipeline deadlock; pending={pending}")
                    continue
                finished, _ = wait(list(running), return_when=FIRST_COMPLETED)
                for fut in finished:
                    name = running.pop(fut)
                    try:
                        fut.result()
                    except Exception as e:  # defensive: _run_one catches everything
                        st = self.states[name]
                        st.status, st.error = "failed", f"{type(e).__name__}: {e}"
                    self._emit(self.states[name])
        return self.states
