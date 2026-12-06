"""对比实验用到的各个选项：可读反馈、保留最好一稿、分析工具、一步写完、记忆、参考检索、多稿择优。全部离线。"""

from __future__ import annotations

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from composer import memory
from composer.agent import AgentTurn, ToolCall, run_agent
from composer.evaluate import EvalCase, run_case
from composer.graph import build_graph, compose
from composer.nodes import WorkflowOptions
from composer.review import resume, start
from composer.schemas import ComposeRequest, Issue
from composer.scripted import ScriptedBackend
from composer.tools import ANALYSIS_TOOL_SPECS, TOOLSETS, MelodyWorkspace, advise, describe_issues
from tests.conftest import GOOD_ROWS, make_arrangement, make_melody, make_plan


def workspace(rows, feedback="rules", **plan_overrides):
    return MelodyWorkspace(make_plan(**plan_overrides), make_melody(rows), make_arrangement(), "violin", feedback=feedback)


# ---------- 选项 ----------


def test_options_reject_unknown_values():
    with pytest.raises(ValueError, match="feedback"):
        WorkflowOptions(feedback="loud")
    with pytest.raises(ValueError, match="pipeline"):
        WorkflowOptions(pipeline="parallel")
    with pytest.raises(ValueError, match="exemplars"):
        WorkflowOptions(exemplars=5)
    assert set(TOOLSETS) == {"basic", "analysis", "skills"}


# ---------- 可读反馈 ----------


def test_advice_turns_rule_codes_into_concrete_fixes(good_rows):
    good_rows[1] = [("A4", 2), ("G4", 1), ("F4", 1), ("E4", 1)]  # 多一拍
    good_rows[2] = [("G4", 1), ("B4", 1), ("D6", 2)]  # D5 跳到 D6
    good_rows[3] = [("C3", 4)]  # 低于小提琴音域，且从 D6 跳下来
    ws = workspace(good_rows, feedback="advice")
    report = ws.validate()
    text = describe_issues(report, ws)
    assert "[must fix]" in text and "leap_too_large" not in text
    assert "Shorten the notes by 1 beats" in text
    assert "is below what the violin can play (G3-E7). Move it an octave to C4." in text
    assert "jump from" in text and "Move" in text and "an octave toward" in text
    rules = describe_issues(report, workspace(good_rows, feedback="rules"))
    assert "error leap_too_large" in rules


def test_advice_for_cadence_names_the_tonic(good_rows):
    good_rows[3] = [("D5", 4)]
    ws = workspace(good_rows, feedback="advice")
    (issue,) = ws.validate().errors
    assert advise(issue, ws) == (
        "Bar 4: the piece ends on D5, which sounds unfinished. End the last note on C, the tonic of C major."
    )


def test_advice_falls_back_to_the_rule_message():
    ws = workspace(GOOD_ROWS, feedback="advice")
    issue = Issue(rule="chord_count", severity="error", message="expected 4 chords")
    assert advise(issue, ws) == "expected 4 chords."


def test_tools_use_the_chosen_feedback(good_rows):
    good_rows[3] = [("D5", 4)]
    advice = workspace(good_rows, feedback="advice")
    assert "End the last note on C" in advice.run("check_melody", {}).text
    assert "End the last note on C" in advice.run("finish", {"summary": "x"}).text
    assert "no_cadence" in workspace(good_rows).run("check_melody", {}).text


# ---------- 保留最好一稿 ----------


class Script:
    def __init__(self, turns):
        self.turns = list(turns)

    def next_turn(self, *, system, messages, tools, workspace):
        planned = self.turns.pop(0) if self.turns else []
        calls = [ToolCall(id=f"c{len(self.turns)}_{i}", name=n, input=a) for i, (n, a) in enumerate(planned)]
        return AgentTurn(
            tool_calls=calls,
            content=[{"type": "tool_use", "id": c.id, "name": c.name, "input": c.input} for c in calls],
            stop_reason="tool_use" if calls else "end_turn",
        )


def test_agent_hands_back_the_best_draft_when_it_does_not_finish(good_rows):
    good_rows[3] = [("D5", 4)]  # 1 个错误
    ws = workspace(good_rows)
    fix = ("replace_bar", {"bar": 4, "notes": [{"pitch": "C5", "duration": 4}]})  # 0 个错误
    worse = ("replace_bar", {"bar": 4, "notes": [{"pitch": "D5", "duration": 4}]})  # 又改坏
    run = run_agent(Script([[fix], [worse], []]), ws, system="S", user="U")
    assert run.stop == "no_finish"
    assert run.kept_best
    assert run.melody.bars[3].notes[0].pitch == "C5"


def test_finished_runs_return_the_final_draft(good_rows):
    good_rows[3] = [("D5", 4)]
    fix = ("replace_bar", {"bar": 4, "notes": [{"pitch": "C5", "duration": 4}]})
    run = run_agent(Script([[fix], [("finish", {"summary": "ok"})]]), workspace(good_rows), system="S", user="U")
    assert run.stop == "finished" and not run.kept_best


def test_tools_that_were_not_offered_are_rejected(good_rows):
    run = run_agent(Script([[("analyze_key", {})], []]), workspace(good_rows), system="S", user="U")
    step = run.trace[0]
    assert not step.ok and "unknown tool 'analyze_key'" in step.result
    run = run_agent(
        Script([[("analyze_key", {})], []]), workspace(good_rows), system="S", user="U", tools=TOOLSETS["analysis"]
    )
    assert run.trace[0].ok


# ---------- 分析工具 ----------


def test_analysis_tools_return_short_summaries():
    ws = workspace(GOOD_ROWS)
    key = ws.run("analyze_key", {}).text
    assert key.startswith("The notes suggest C major") and "consistent with the intended key C major" in key
    profile = ws.run("interval_profile", {}).text
    assert "10 moves" in profile and "Range C4-D5 (14 semitones)" in profile
    harmony = ws.run("harmony_check", {"start": 1, "end": 2}).text.splitlines()
    assert harmony[0] == "bar 1 (C): starts on a chord tone, 75% of its notes are chord tones"
    assert ws.run("harmony_check", {"start": 3, "end": 1}).is_error
    names = [spec["name"] for spec in ANALYSIS_TOOL_SPECS]
    assert names == ["analyze_key", "interval_profile", "harmony_check"]
    assert all(spec["strict"] and spec["input_schema"]["additionalProperties"] is False for spec in ANALYSIS_TOOL_SPECS)


# ---------- 一步写完 ----------


def test_single_step_pipeline(tmp_path):
    graph = build_graph(ScriptedBackend(), tmp_path, options=WorkflowOptions(pipeline="single"))
    assert {"single", "validator", "reviser", "renderer"} <= set(graph.get_graph().nodes)
    assert "planner" not in graph.get_graph().nodes
    result = compose(ComposeRequest(prompt="a calm waltz"), ScriptedBackend(), tmp_path, options=WorkflowOptions(pipeline="single"))
    assert result.validation.passed and result.files


# ---------- 记忆 ----------


class Spy(ScriptedBackend):
    """记下每个任务收到的提示词。"""

    def __init__(self):
        super().__init__()
        self.prompts: dict[str, str] = {}

    def generate(self, *, task, user, **kwargs):
        self.prompts[task] = user
        return super().generate(task=task, user=user, **kwargs)


def test_preferences_and_past_pieces_reach_the_planner(tmp_path):
    store = InMemoryStore()
    memory.remember_preference(store, "u1", "prefers minor keys")
    memory.remember_preference(store, "u1", "prefers minor keys")  # 不重复存
    assert memory.preferences(store, "u1") == ["prefers minor keys"]

    first = Spy()
    compose(ComposeRequest(prompt="a calm waltz", user_id="u1"), first, tmp_path, store=store)
    assert "prefers minor keys" in first.prompts["plan"]
    assert "Pieces this user got recently" not in first.prompts["plan"]  # 第一次还没有写过的曲子

    second = Spy()
    compose(ComposeRequest(prompt="a march", user_id="u1"), second, tmp_path, store=store)
    assert "Pieces this user got recently" in second.prompts["plan"]
    assert len(memory.recent_pieces(store, "u1")) == 2

    other = Spy()
    compose(ComposeRequest(prompt="a march", user_id="u2"), other, tmp_path, store=store)
    assert "prefers minor keys" not in other.prompts["plan"]  # 用户之间互不相通
    assert memory.forget_preferences(store, "u1") == 1 and memory.preferences(store, "u1") == []


def test_without_a_user_or_store_there_is_no_memory(tmp_path):
    spy = Spy()
    compose(ComposeRequest(prompt="a calm waltz"), spy, tmp_path, store=InMemoryStore())
    assert "preferences" not in spy.prompts["plan"]


def test_a_rejection_note_becomes_a_preference(tmp_path):
    store, saver = InMemoryStore(), InMemorySaver()
    from composer.graph import build_graph as _bg  # noqa: F401 - review.start 内部建图

    request = ComposeRequest(prompt="a calm waltz", user_id="u9")
    import composer.review as review

    original = review._graph

    def with_store(backend, output_dir, checkpointer, human_review, reviser):
        return build_graph(backend, tmp_path, reviser=reviser, human_review=human_review, checkpointer=checkpointer, store=store)

    review._graph = with_store
    try:
        start(request, ScriptedBackend(), saver, thread_id="r1", output_dir=tmp_path)
        resume("r1", {"action": "reject", "note": "too many repeated notes"}, ScriptedBackend(), saver, output_dir=tmp_path)
    finally:
        review._graph = original
    assert memory.preferences(store, "u9") == ["too many repeated notes"]


def test_sqlite_store_survives_reopening(tmp_path):
    store, close = memory.open_store(tmp_path / "memory.sqlite")
    memory.remember_preference(store, "u1", "no wide leaps")
    close()
    again, close = memory.open_store(tmp_path / "memory.sqlite")
    try:
        assert memory.preferences(again, "u1") == ["no wide leaps"]
    finally:
        close()


# ---------- 参考检索 ----------


def test_exemplars_match_meter_and_mode_and_are_transposed():
    plan = make_plan(key="D minor", time_signature="6/8", bars=8)
    found = memory.find_exemplars(plan, k=2, seed=1)
    assert len(found) == 2
    for title, excerpt in found:
        assert len(excerpt.bars) == 4 and sum(n.duration for n in excerpt.bars[0].notes) == 3.0
    assert memory.find_exemplars(plan, k=2, seed=1) == found  # 同一个种子结果相同
    block = memory.exemplar_block(found)
    assert block.startswith("Reference excerpts") and "do not copy them" in block


def test_copy_overlap_catches_transposed_copies():
    melody = make_melody(GOOD_ROWS)
    up = make_melody([[(p[0] + str(int(p[-1]) + 1), d) for p, d in row] for row in GOOD_ROWS])
    assert memory.copy_overlap(melody, melody) == 1.0
    assert memory.copy_overlap(up, melody) == 1.0  # 整体移高八度照抄，也算照抄
    other = make_melody([[("C4", 4)], [("C4", 4)], [("C4", 4)], [("C4", 4)]])
    assert memory.copy_overlap(other, melody) < 0.2


def test_exemplars_reach_the_melody_prompt_and_are_reported(tmp_path):
    spy = Spy()
    result = compose(ComposeRequest(prompt="a calm waltz"), spy, tmp_path, options=WorkflowOptions(exemplars=1))
    assert "Reference excerpts" in spy.prompts["melody"]
    assert len(result.references) == 1 and 0 <= result.reference_overlap <= 1


# ---------- 多稿择优 ----------


def test_best_of_n_keeps_the_best_and_records_a_preference_pair(tmp_path):
    case = EvalCase(id="pick", prompt="a lively dance", instrument="flute", expect={"time_signature": "3/4", "tempo_min": 160})
    one = run_case(case, 0, ScriptedBackend, output_dir=tmp_path)
    many = run_case(case, 0, ScriptedBackend, output_dir=tmp_path, best_of=4)
    assert one.candidates == 1 and many.candidates == 4
    met = lambda r: sum(c["passed"] for c in r.adherence)  # noqa: E731
    assert met(many) >= met(one)
    if many.preference is not None:
        chosen, rejected = many.preference["chosen"]["rank"], many.preference["rejected"]["rank"]
        assert chosen > rejected
        assert many.preference["chosen"]["melody"]["bars"]


def test_hybrid_backend_drafts_offline_and_revises_with_the_other_backend(tmp_path):
    from composer.evaluate import HybridBackend

    class Reviser(ScriptedBackend):
        name = "fake-reviser"

        def __init__(self):
            super().__init__()
            self.turns = 0

        def next_turn(self, **kwargs):
            self.turns += 1
            return super().next_turn(**kwargs)

    reviser = Reviser()
    backend = HybridBackend(ScriptedBackend(inject_flaws=True), reviser)
    result = compose(ComposeRequest(prompt="x"), backend, tmp_path)
    assert backend.name == "scripted+fake-reviser"
    assert not result.history[0].passed and result.validation.passed
    assert reviser.turns >= 3  # 修订全由第二个后端完成
