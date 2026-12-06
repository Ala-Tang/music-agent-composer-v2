"""曲式流水线：曲式规范化、结构度量、分段并行、结构评审和修改护栏。全部离线。"""

from __future__ import annotations

from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from composer import corpus
from composer.form import (
    StructureWorkspace,
    assemble,
    default_form,
    detection_experiment,
    normalize_form,
    phrase_score,
    similarity,
    structure_report,
)
from composer.graph import build_graph, compose
from composer.nodes import WorkflowOptions
from composer.observability import setup_tracing
from composer.schemas import ComposeRequest, FormPlan, FormSection, Melody
from composer.scripted import ScriptedBackend
from composer.tools import MelodyWorkspace
from tests.conftest import GOOD_ROWS, make_arrangement, make_melody, make_plan

FORM = FormOptions = WorkflowOptions(pipeline="form")


def section(label, bars, cadence="half"):
    return FormSection(label=label, bars=bars, cadence=cadence, role="x")


def test_normalize_fixes_length_last_cadence_and_conflicting_repeats():
    bad_length = FormPlan(motif="m", sections=[section("A", 3), section("B", 3)])
    assert [s.bars for s in normalize_form(bad_length, 8).sections] == [2, 2, 2, 2]
    plan = normalize_form(FormPlan(motif="m", sections=[section("A", 4), section("A", 4)]), 8)
    # 最后一段要收在主音上，于是第二个 A 和第一个收尾不同，变成变奏 A'
    assert [(s.label, s.cadence) for s in plan.sections] == [("A", "half"), ("A'", "authentic")]
    same = normalize_form(FormPlan(motif="m", sections=[section("A", 2), section("B", 2), section("A", 2), section("C", 2, "authentic")]), 8)
    assert [s.label for s in same.sections] == ["A", "B", "A", "C"]  # 收尾相同的重复保持原名
    assert [s.label for s in default_form(5).sections] == ["A"]


def test_similarity_ignores_transposition():
    melody = make_melody(GOOD_ROWS)
    up = make_melody([[(p[0] + str(int(p[-1]) + 1), d) for p, d in row] for row in GOOD_ROWS])
    assert similarity(melody, up) == 1.0
    flat = make_melody([[("C4", 4)], [("C4", 4)], [("C4", 4)], [("C4", 4)]])
    assert similarity(melody, flat) < 0.3


def test_structure_report_checks_cadences_repeats_and_contrast():
    plan = make_plan(bars=4)
    melody = make_melody(GOOD_ROWS)
    form = FormPlan(motif="m", sections=[section("A", 2, "half"), section("A'", 2, "authentic")])
    report = structure_report(melody, plan, form)
    kinds = {c["check"] for c in report["checks"]}
    assert kinds == {"cadence", "repeat"}
    first_cadence = report["checks"][0]
    assert first_cadence["section"] == "A" and first_cadence["bars"] == "1-2"
    assert "ends on F4" in first_cadence["detail"] and not first_cadence["ok"]  # F 不是属和弦音
    assert report["checks"][1]["ok"]  # 第二段收在 C5 上
    assert structure_report(Melody(bars=melody.bars[:3]), plan, form)["score"] == 0.0


def test_assemble_reuses_repeated_sections():
    a = make_melody(GOOD_ROWS[:2])
    b = make_melody(GOOD_ROWS[2:])
    form = FormPlan(motif="m", sections=[section("A", 2), section("B", 2), section("A", 2, "authentic")])
    melody = assemble(form, {"A": a, "B": b})
    assert len(melody.bars) == 6 and melody.bars[4:] == a.bars


def test_phrase_score_tells_real_tunes_from_shuffled_ones_better_than_chance():
    tunes = corpus.load()
    result = detection_experiment(tunes[:200])
    assert result["pairs"] == 200 and result["auc"] > 0.6
    plan = tunes[0].plan()
    assert 0.0 <= phrase_score(tunes[0].melody, plan) <= 1.0


def test_form_pipeline_graph_and_parallel_sections(tmp_path):
    graph = build_graph(ScriptedBackend(), tmp_path, options=FORM)
    nodes = set(graph.get_graph().nodes)
    assert {"form_planner", "write_section", "write_variation", "assemble", "structure_critic"} <= nodes
    assert "composer" not in nodes

    exporter = InMemorySpanExporter()
    setup_tracing(exporter=exporter)
    result = compose(ComposeRequest(prompt="a calm waltz", bars=8), ScriptedBackend(), tmp_path, options=FORM)
    names = [s.name for s in exporter.get_finished_spans()]
    assert names.count("node write_section") == 2  # A 和 B 各一个 worker
    assert names.count("node write_variation") == 2  # A' 和 A''
    assert result.validation.passed and result.files
    assert [s.label for s in result.form.sections] == ["A", "A'", "B", "A''"]
    assert result.structure["score"] == 1.0 and result.critique.ok


def test_critic_fixes_go_to_the_reviser(tmp_path):
    result = compose(ComposeRequest(prompt="x", bars=6), ScriptedBackend(), tmp_path, options=FORM)
    assert result.critique is not None and not result.critique.ok
    assert result.critique.fixes[0].bar_start == 1
    tools = [t.tool for t in result.revision_trace]
    critic_at = tools.index("submit_critique")
    assert "replace_bar" in tools[critic_at:] and tools[-1] == "finish"


def test_reviser_must_edit_a_bar_the_critic_named():
    ws = MelodyWorkspace(make_plan(), make_melody(GOOD_ROWS), make_arrangement(), "violin")
    ws.required_edit_bars = {2, 3}
    refused = ws.run("finish", {"summary": "nothing to do"})
    assert refused.is_error and "bars 2, 3" in refused.text
    ws.run("replace_bar", {"bar": 3, "notes": [{"pitch": "G4", "duration": 1}, {"pitch": "B4", "duration": 1}, {"pitch": "D5", "duration": 2}]})
    assert ws.run("finish", {"summary": "done"}).finished


def test_critic_workspace_validates_the_critique():
    plan, melody = make_plan(), make_melody(GOOD_ROWS)
    form = FormPlan(motif="m", sections=[section("A", 2), section("A'", 2, "authentic")])
    ws = StructureWorkspace(plan, melody, make_arrangement(), "violin", form)
    assert ws.run("form_report", {}).text.startswith("form score")
    assert ws.run("submit_critique", {"ok": False, "summary": "", "fixes": []}).is_error
    assert ws.run("submit_critique", {"ok": False, "summary": "", "fixes": [{"bar_start": 3, "bar_end": 9, "instruction": "x"}]}).is_error
    assert ws.run("replace_bar", {"bar": 1, "notes": []}).is_error  # 评审不能改旋律
    done = ws.run("submit_critique", {"ok": False, "summary": "s", "fixes": [{"bar_start": 1, "bar_end": 2, "instruction": "end on G"}]})
    assert done.finished and ws.critique.fixes[0].instruction == "end on G"


def test_critic_has_its_own_agent_span(tmp_path):
    exporter = InMemorySpanExporter()
    setup_tracing(exporter=exporter)
    compose(ComposeRequest(prompt="x", bars=6), ScriptedBackend(), tmp_path, options=FORM)
    names = [s.name for s in exporter.get_finished_spans()]
    assert "invoke_agent structure-critic" in names and "invoke_agent reviser" in names
