"""LangGraph 工作流：节点连线、路由、修订循环的终止条件。"""

from __future__ import annotations

from composer.graph import build_graph, compose
from composer.nodes import _safe_chords, normalize_plan, route_after_validation
from composer.schemas import (
    ComposeRequest,
    CompositionPlan,
    Revision,
    Section,
    ValidationReport,
)
from composer.scripted import ScriptedBackend
from tests.conftest import make_arrangement, make_plan


class NeverFixBackend(ScriptedBackend):
    """修订节点原样返回旋律，用来验证循环会在修订次数用完时停下。"""

    name = "never-fix"

    def _revise(self, context):
        return Revision(melody=context["melody"], change_notes="did nothing")

    def next_turn(self, **kwargs):
        # 修订 Agent 一个工具都不调就停下，旋律原样保留。
        from composer.agent import AgentTurn

        return AgentTurn(tool_calls=[], content=[{"type": "text", "text": "done"}], stop_reason="end_turn")


def test_graph_has_the_six_nodes(tmp_path):
    graph = build_graph(ScriptedBackend(), tmp_path)
    names = set(graph.get_graph().nodes)
    assert {"planner", "composer", "arranger", "validator", "reviser", "renderer"} <= names


def test_clean_run_passes_first_time(tmp_path):
    result = compose(ComposeRequest(prompt="a calm waltz"), ScriptedBackend(), tmp_path)
    assert result.validation.passed
    assert result.revisions == 0
    assert [r.passed for r in result.history] == [True]
    assert result.backend == "scripted"
    assert (tmp_path / result.files["midi"]).stat().st_size > 0
    assert (tmp_path / result.files["musicxml"]).stat().st_size > 0


def test_flawed_draft_goes_through_one_revision(tmp_path):
    result = compose(ComposeRequest(prompt="x"), ScriptedBackend(inject_flaws=True), tmp_path)
    assert result.validation.passed
    assert result.revisions == 1
    assert [r.passed for r in result.history] == [False, True]
    first = result.history[0]
    assert first.attempt == 1
    assert {"bar_duration", "out_of_range", "no_cadence"} <= set(first.rules_failed)
    assert first.error_count >= 3


def test_no_revisions_allowed_reports_failure_but_still_renders(tmp_path):
    request = ComposeRequest(prompt="x", max_revisions=0)
    result = compose(request, ScriptedBackend(inject_flaws=True), tmp_path)
    assert not result.validation.passed
    assert result.revisions == 0
    assert len(result.history) == 1
    assert (tmp_path / result.files["midi"]).exists()


def test_revision_loop_stops_at_max_revisions(tmp_path):
    for limit in (1, 3, 5):
        request = ComposeRequest(prompt="x", max_revisions=limit)
        result = compose(request, NeverFixBackend(inject_flaws=True), tmp_path)
        assert not result.validation.passed
        assert result.revisions == limit
        assert len(result.history) == limit + 1
        assert [r.attempt for r in result.history] == list(range(1, limit + 2))


def test_same_seed_is_reproducible_end_to_end(tmp_path):
    def run(seed):
        return compose(ComposeRequest(prompt="x", seed=seed), ScriptedBackend(), tmp_path)

    assert run(7).melody == run(7).melody
    assert run(7).melody != run(8).melody
    assert run(7).id != run(7).id  # 每次运行的文件名不同


def test_fixed_request_fields_reach_the_plan(tmp_path):
    request = ComposeRequest(
        prompt="x", key="F# minor", time_signature="6/8", tempo_bpm=150, bars=12, instrument="flute"
    )
    result = compose(request, ScriptedBackend(), tmp_path)
    plan = result.plan
    assert (plan.key, plan.time_signature, plan.tempo_bpm, plan.bars) == ("F# minor", "6/8", 150, 12)
    assert len(result.melody.bars) == 12
    assert len(result.arrangement.chords) == 12
    assert result.validation.passed


# ---------- 大模型输出之后的业务约束修正 ----------


def test_normalize_plan_repairs_out_of_spec_output():
    wild = CompositionPlan(
        title="Wild",
        key="H major",
        time_signature="5/4",
        tempo_bpm=500,
        bars=99,
        mood="?",
        sections=[Section(name="A", bars=3)],
        chord_progression=["C", "Xyz", "G"],
    )
    plan = normalize_plan(wild, ComposeRequest(prompt="x"))
    assert plan.key == "C major"
    assert plan.time_signature == "4/4"
    assert plan.tempo_bpm == 220
    assert plan.bars == 32
    assert len(plan.chord_progression) == 32
    assert plan.chord_progression[:3] == ["C", "C", "G"]  # 解析不了的换成主和弦
    assert [(s.name, s.bars) for s in plan.sections] == [("A", 32)]


def test_normalize_plan_prefers_the_request_over_the_model():
    request = ComposeRequest(prompt="x", key="D minor", time_signature="3/4", tempo_bpm=66, bars=4)
    plan = normalize_plan(make_plan(chord_progression=[]), request)
    assert (plan.key, plan.time_signature, plan.tempo_bpm, plan.bars) == ("D minor", "3/4", 66, 4)
    assert plan.chord_progression == ["Dm"] * 4


def test_safe_chords_falls_back_to_the_plan():
    plan = make_plan()
    assert _safe_chords(make_arrangement(["C", "F"]), plan).chords == plan.chord_progression
    assert _safe_chords(make_arrangement(["C", "Q", "G", "C"]), plan).chords == plan.chord_progression
    kept = make_arrangement(["C", "Dm", "G7", "C"])
    assert _safe_chords(kept, plan).chords == ["C", "Dm", "G7", "C"]


# ---------- 路由 ----------


def _state(passed, revision_count, max_revisions):
    return {
        "report": ValidationReport(passed=passed, issues=[], metrics={}),
        "revision_count": revision_count,
        "request": ComposeRequest(prompt="x", max_revisions=max_revisions),
    }


def test_route_after_validation():
    assert route_after_validation(_state(True, 0, 2)) == "renderer"
    assert route_after_validation(_state(False, 0, 2)) == "reviser"
    assert route_after_validation(_state(False, 1, 2)) == "reviser"
    assert route_after_validation(_state(False, 2, 2)) == "renderer"
    assert route_after_validation(_state(False, 0, 0)) == "renderer"
