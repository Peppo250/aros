import threading
import time

import pytest

from app.pipeline.runner import DegradedStage, GateFailed, PipelineRunner, SkipStage, Stage, StageState


def sleeper(seconds, out=None, log=None, name=None):
    def fn():
        if log is not None:
            log.append(("start", name, time.perf_counter()))
        time.sleep(seconds)
        if log is not None:
            log.append(("end", name, time.perf_counter()))
        return out or {}
    return fn


def test_independent_stages_run_in_parallel():
    stages = [Stage(f"s{i}", sleeper(0.3)) for i in range(6)]
    start = time.perf_counter()
    states = PipelineRunner(stages, max_workers=6).run()
    elapsed = time.perf_counter() - start
    assert all(s.status == "done" for s in states.values())
    assert elapsed < 0.9, f"6 x 0.3s stages took {elapsed:.2f}s; not parallel"


def test_dependencies_respected():
    log = []
    stages = [
        Stage("a", sleeper(0.1, log=log, name="a")),
        Stage("b", sleeper(0.1, log=log, name="b")),
        Stage("c", sleeper(0.01, log=log, name="c"), deps=["a", "b"]),
    ]
    PipelineRunner(stages).run()
    ends = {n: t for kind, n, t in log if kind == "end"}
    c_start = next(t for kind, n, t in log if kind == "start" and n == "c")
    assert c_start >= ends["a"] and c_start >= ends["b"]


def boom():
    raise RuntimeError("source down")


def test_optional_failure_does_not_block():
    states = PipelineRunner([Stage("src", boom, optional=True), Stage("next", sleeper(0), deps=["src"])]).run()
    assert states["src"].status == "failed"
    assert states["next"].status == "done"


def test_required_failure_blocks_chain():
    states = PipelineRunner([
        Stage("a", boom), Stage("b", sleeper(0), deps=["a"]), Stage("c", sleeper(0), deps=["b"]),
    ]).run()
    assert states["a"].status == "failed"
    assert states["b"].status == "skipped" and "blocked" in states["b"].error
    assert states["c"].status == "skipped"


def test_retries_then_success():
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise TimeoutError("transient")
        return {"ok": 1}

    states = PipelineRunner([Stage("f", flaky, retries=2, retry_delay_s=0)]).run()
    assert states["f"].status == "done" and states["f"].attempts == 3


def test_gate_failure_is_not_retried_and_blocks():
    calls = {"n": 0}

    def gate():
        calls["n"] += 1
        raise GateFailed("too little evidence", issues=[{"code": "insufficient_evidence"}])

    states = PipelineRunner([Stage("gate", gate, retries=3), Stage("llm", sleeper(0), deps=["gate"])]).run()
    assert calls["n"] == 1
    assert states["gate"].status == "failed" and states["gate"].issues
    assert states["llm"].status == "skipped"


def test_skip_stage_lets_dependants_run():
    def skip():
        raise SkipStage("graph db not configured")

    states = PipelineRunner([Stage("graph", skip, optional=True), Stage("fusion", sleeper(0), deps=["graph"])]).run()
    assert states["graph"].status == "skipped"
    assert states["fusion"].status == "done"


def test_quality_marks_degraded():
    def llm():
        return {"report_id": "r", "_quality": {"passed": False, "score": 55, "issues": [{"code": "too_short"}]}}

    def degraded():
        raise DegradedStage("partial", output={"x": 1}, score=40)

    states = PipelineRunner([Stage("a", llm), Stage("b", degraded), Stage("c", sleeper(0), deps=["a", "b"])]).run()
    assert states["a"].status == "degraded" and states["a"].quality_score == 55
    assert "_quality" not in states["a"].output
    assert states["b"].status == "degraded"
    assert states["c"].status == "done"


def test_resume_skips_completed_stages():
    ran = []
    stages = [Stage("a", lambda: ran.append("a")), Stage("b", lambda: ran.append("b"), deps=["a"])]
    PipelineRunner(stages, completed={"a": StageState("a", status="done")}).run()
    assert ran == ["b"]


def test_updates_emitted_for_every_transition():
    seen = []
    lock = threading.Lock()

    def record(st):
        with lock:
            seen.append((st.name, st.status))

    PipelineRunner([Stage("a", sleeper(0)), Stage("b", boom, deps=["a"])], on_update=record).run()
    assert ("a", "running") in seen and ("a", "done") in seen and ("b", "failed") in seen


def test_invalid_graphs_rejected():
    with pytest.raises(ValueError, match="unknown"):
        PipelineRunner([Stage("a", sleeper(0), deps=["missing"])])
    with pytest.raises(ValueError, match="cycle"):
        PipelineRunner([Stage("a", sleeper(0), deps=["b"]), Stage("b", sleeper(0), deps=["a"])])
