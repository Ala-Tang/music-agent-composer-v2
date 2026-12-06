"""人工审核（interrupt）与中断恢复（checkpointer）。全部离线，用离线规则后端。"""

from __future__ import annotations

import subprocess
import sys
import warnings
from pathlib import Path

import pytest

from composer.graph import build_graph
from composer.review import (
    _schema_allowlist,
    continue_run,
    open_checkpointer,
    resume,
    start,
    status,
)
from composer.schemas import ComposeRequest, ReviewDecision
from composer.scripted import ScriptedBackend

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def saver(tmp_path):
    checkpointer = open_checkpointer(tmp_path / "ck.sqlite")
    yield checkpointer
    checkpointer.conn.close()


def run_start(saver, tmp_path, *, flaws=False, max_revisions=2, mode="always", thread="t1", backend=None):
    request = ComposeRequest(prompt="a calm waltz", max_revisions=max_revisions)
    backend = backend or ScriptedBackend(inject_flaws=flaws)
    return start(request, backend, saver, thread_id=thread, output_dir=tmp_path, human_review=mode)


def test_pauses_before_rendering_and_approve_renders(saver, tmp_path):
    paused = run_start(saver, tmp_path)
    assert paused.paused and paused.next_nodes == ("human_review",)
    assert paused.pending["passed"] is True
    assert paused.pending["melody"].startswith("key ")
    assert list(tmp_path.glob("*.mid")) == []  # 还没渲染

    done = resume("t1", ReviewDecision(action="approve"), ScriptedBackend(), saver, output_dir=tmp_path)
    assert not done.paused
    assert done.result.review == "approved"
    assert (tmp_path / done.result.files["midi"]).exists()


def test_reject_ends_without_files(saver, tmp_path):
    run_start(saver, tmp_path)
    done = resume("t1", {"action": "reject"}, ScriptedBackend(), saver, output_dir=tmp_path)
    assert done.result.review == "rejected"
    assert done.result.files == {}
    assert list(tmp_path.glob("*.mid")) == []


def test_human_edit_is_validated_and_reviewed_again(saver, tmp_path):
    paused = run_start(saver, tmp_path)
    bars = paused.pending["melody"].count("\nbar ")
    length = 3.0  # "a calm waltz" -> 3/4
    edit = {"bar": bars, "notes": [{"pitch": "rest", "duration": length}]}  # 结尾改成休止：不落主音
    again = resume("t1", {"action": "edit", "edits": [edit]}, ScriptedBackend(), saver, output_dir=tmp_path)

    # 人改过的旋律重新校验；没过，修订 Agent 修好后再次停下等人看
    assert again.paused
    assert again.pending["passed"] is True
    assert again.pending["revisions"] == 1
    done = resume("t1", {"action": "approve"}, ScriptedBackend(), saver, output_dir=tmp_path)
    assert done.result.validation.passed and done.result.review == "approved"
    assert [r.passed for r in done.result.history] == [True, False, True]


def test_invalid_edit_is_sent_back_with_the_reason(saver, tmp_path):
    run_start(saver, tmp_path)
    bad = {"action": "edit", "edits": [{"bar": 1, "notes": [{"pitch": "H9", "duration": 3}]}]}
    again = resume("t1", bad, ScriptedBackend(), saver, output_dir=tmp_path)
    assert again.paused
    assert "bar 1 not changed" in again.pending["previous_edit_rejected"]
    done = resume("t1", {"action": "approve"}, ScriptedBackend(), saver, output_dir=tmp_path)
    assert done.result.review == "approved"


def test_resume_value_is_validated_against_the_decision_schema(saver, tmp_path):
    run_start(saver, tmp_path)
    with pytest.raises(Exception):
        resume("t1", {"action": "ship it"}, ScriptedBackend(), saver, output_dir=tmp_path)
    assert status("t1", ScriptedBackend(), saver, output_dir=tmp_path).paused  # 还停在原处


def test_on_failure_mode_only_stops_when_validation_failed(saver, tmp_path):
    clean = run_start(saver, tmp_path, mode="on_failure", thread="clean")
    assert not clean.paused and clean.result.review is None and clean.result.files

    failed = run_start(saver, tmp_path, flaws=True, max_revisions=0, mode="on_failure", thread="bad")
    assert failed.paused and failed.pending["passed"] is False
    assert "no_cadence" in failed.pending["issues"]


def test_threads_are_independent(saver, tmp_path):
    run_start(saver, tmp_path, thread="a")
    run_start(saver, tmp_path, thread="b")
    resume("a", {"action": "reject"}, ScriptedBackend(), saver, output_dir=tmp_path)
    assert status("b", ScriptedBackend(), saver, output_dir=tmp_path).paused
    assert status("a", ScriptedBackend(), saver, output_dir=tmp_path).result.review == "rejected"


def test_resuming_a_thread_that_is_not_paused_fails(saver, tmp_path):
    run_start(saver, tmp_path, mode="on_failure")  # 没停
    with pytest.raises(ValueError, match="not waiting"):
        resume("t1", {"action": "approve"}, ScriptedBackend(), saver, output_dir=tmp_path)


def test_review_needs_a_checkpointer_and_a_known_mode(tmp_path):
    with pytest.raises(ValueError, match="checkpointer"):
        build_graph(ScriptedBackend(), tmp_path, human_review="always")
    with pytest.raises(ValueError, match="human_review"):
        build_graph(ScriptedBackend(), tmp_path, human_review="sometimes")


class CrashOnceBackend(ScriptedBackend):
    """第一次走到编配节点时崩溃，模拟进程半路挂掉。记下每个任务被调用了几次。"""

    def __init__(self, crash: bool):
        super().__init__()
        self.crash = crash
        self.calls: list[str] = []

    def generate(self, *, task, **kwargs):
        self.calls.append(task)
        if task == "arrange" and self.crash:
            raise RuntimeError("simulated crash")
        return super().generate(task=task, **kwargs)


def test_crash_mid_run_continues_from_the_last_checkpoint(saver, tmp_path):
    crashing = CrashOnceBackend(crash=True)
    with pytest.raises(RuntimeError, match="simulated crash"):
        run_start(saver, tmp_path, backend=crashing)
    assert crashing.calls == ["plan", "melody", "arrange"]
    stopped = status("t1", ScriptedBackend(), saver, output_dir=tmp_path)
    assert not stopped.paused and stopped.next_nodes == ("arranger",)

    healthy = CrashOnceBackend(crash=False)
    paused = continue_run("t1", healthy, saver, output_dir=tmp_path)
    assert healthy.calls == ["arrange"]  # 规划和旋律不重跑
    assert paused.paused


def test_pause_in_one_process_resume_in_another(tmp_path):
    db = tmp_path / "ck.sqlite"
    started = subprocess.run(
        [sys.executable, "-m", "composer.review", "start", "a calm waltz", "--thread", "x",
         "--db", str(db), "--out", str(tmp_path), "--flaws", "--max-revisions", "0"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert started.returncode == 0, started.stderr
    assert "PAUSED for human review" in started.stdout
    # 上面那个进程已经退出；这里是另一个进程，只靠 SQLite 文件和 thread_id 接着跑
    saver = open_checkpointer(db)
    try:
        done = resume("x", {"action": "approve"}, ScriptedBackend(inject_flaws=True), saver, output_dir=tmp_path)
    finally:
        saver.conn.close()
    assert done.result.review == "approved"
    assert not done.result.validation.passed  # 人批准了一份没过校验的结果，照样渲染，并如实标出
    assert (tmp_path / done.result.files["midi"]).exists()


def test_checkpoints_load_without_unregistered_type_warnings(saver, tmp_path):
    names = {name for _, name in _schema_allowlist()}
    assert {"ComposeRequest", "Melody", "ValidationReport", "AgentStep"} <= names
    run_start(saver, tmp_path)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        snapshot = status("t1", ScriptedBackend(), saver, output_dir=tmp_path)
    assert snapshot.paused
