"""修订 Agent 的 harness：循环、预算、出错处理、收尾条件和调用记录。

策略都是不联网的：要么是写死每一轮动作的假策略，要么是离线规则后端。
"""

from __future__ import annotations

from composer.agent import AgentTurn, ToolCall, run_agent
from composer.graph import compose
from composer.schemas import ComposeRequest
from composer.scripted import ScriptedBackend
from composer.tools import MelodyWorkspace
from tests.conftest import make_melody


class ScriptPolicy:
    """每一轮按事先写好的动作出招，并记下每一轮看到的对话。"""

    def __init__(self, turns):
        self.turns = list(turns)
        self.seen: list[list] = []

    def next_turn(self, *, system, messages, tools, workspace):
        self.seen.append([dict(m) for m in messages])
        index = len(self.seen)
        planned = self.turns.pop(0) if self.turns else []
        if planned == "refusal":
            return AgentTurn(tool_calls=[], content=[], stop_reason="refusal")
        calls = [ToolCall(id=f"t{index}_{i}", name=n, input=a) for i, (n, a) in enumerate(planned)]
        return AgentTurn(
            tool_calls=calls,
            content=[{"type": "tool_use", "id": c.id, "name": c.name, "input": c.input} for c in calls],
            stop_reason="tool_use" if calls else "end_turn",
        )


def broken_workspace(plan, arrangement, good_rows):
    good_rows[3] = [("D5", 4)]  # 结尾不落主音
    return MelodyWorkspace(plan, make_melody(good_rows), arrangement, "violin")


FIX_LAST_BAR = ("replace_bar", {"bar": 4, "notes": [{"pitch": "C5", "duration": 4}]})


def run(policy, ws, **kwargs):
    return run_agent(policy, ws, system="SYSTEM", user="USER", **kwargs)


def test_happy_path_reads_fixes_checks_and_finishes(plan, arrangement, good_rows):
    ws = broken_workspace(plan, arrangement, good_rows)
    policy = ScriptPolicy(
        [
            [("get_bars", {"start": 3, "end": 4})],
            [FIX_LAST_BAR],
            [("check_melody", {})],
            [("finish", {"summary": "ended on C"})],
        ]
    )
    result = run(policy, ws)

    assert result.stop == "finished"
    assert result.summary == "ended on C"
    assert (result.model_turns, result.tool_calls) == (4, 4)
    assert result.melody.bars[3].notes[0].pitch == "C5"
    assert [step.tool for step in result.trace] == ["get_bars", "replace_bar", "check_melody", "finish"]
    assert all(step.ok for step in result.trace)
    assert [step.turn for step in result.trace] == [1, 2, 3, 4]


def test_conversation_alternates_and_tool_results_match_ids(plan, arrangement, good_rows):
    ws = broken_workspace(plan, arrangement, good_rows)
    policy = ScriptPolicy([[("check_melody", {}), ("get_bars", {"start": 4, "end": 4})], [FIX_LAST_BAR], [("finish", {"summary": "ok"})]])
    run(policy, ws)

    second_turn_view = policy.seen[1]
    assert [m["role"] for m in second_turn_view] == ["user", "assistant", "user"]
    assert second_turn_view[0]["content"] == "USER"
    results = second_turn_view[2]["content"]
    # 一轮里的两个工具调用，结果放在同一条消息里，id 一一对应
    assert [r["tool_use_id"] for r in results] == ["t1_0", "t1_1"]
    assert all(r["type"] == "tool_result" and r["is_error"] is False for r in results)
    assert "no_cadence" in results[0]["content"]


def test_tool_errors_go_back_to_the_model_instead_of_raising(plan, arrangement, good_rows):
    ws = broken_workspace(plan, arrangement, good_rows)
    bad = ("replace_bar", {"bar": 4, "notes": [{"pitch": "C5", "duration": 3}]})
    policy = ScriptPolicy([[bad], [FIX_LAST_BAR], [("finish", {"summary": "ok"})]])
    result = run(policy, ws)

    assert result.stop == "finished"
    error_result = policy.seen[1][-1]["content"][0]
    assert error_result["is_error"] is True and "durations add up to 3" in error_result["content"]
    assert [step.ok for step in result.trace] == [False, True, True]


def test_finish_with_errors_left_is_refused_and_the_loop_continues(plan, arrangement, good_rows):
    ws = broken_workspace(plan, arrangement, good_rows)
    policy = ScriptPolicy([[("finish", {"summary": "looks fine"})], [FIX_LAST_BAR], [("finish", {"summary": "fixed"})]])
    result = run(policy, ws)

    assert result.stop == "finished" and result.summary == "fixed"
    assert result.trace[0].tool == "finish" and not result.trace[0].ok
    assert "no_cadence" in result.trace[0].result


def test_budget_stops_the_loop(plan, arrangement, good_rows):
    ws = broken_workspace(plan, arrangement, good_rows)
    policy = ScriptPolicy([[("check_melody", {})]] * 50)
    result = run(policy, ws, max_tool_calls=3)

    assert result.stop == "budget"
    assert (result.model_turns, result.tool_calls) == (3, 3)


def test_budget_also_caps_calls_inside_one_turn(plan, arrangement, good_rows):
    ws = broken_workspace(plan, arrangement, good_rows)
    policy = ScriptPolicy([[("check_melody", {})] * 5])
    result = run(policy, ws, max_tool_calls=2)

    assert result.stop == "budget"
    assert result.tool_calls == 2
    assert [step.ok for step in result.trace] == [True, True, False, False, False]
    assert result.trace[-1].result == "tool budget used up; stop here"


def test_stopping_without_finish_keeps_the_draft(plan, arrangement, good_rows):
    ws = broken_workspace(plan, arrangement, good_rows)
    policy = ScriptPolicy([[FIX_LAST_BAR], []])
    result = run(policy, ws)

    assert result.stop == "no_finish"
    assert result.melody.bars[3].notes[0].pitch == "C5"


def test_refusal_stops_at_once(plan, arrangement, good_rows):
    ws = broken_workspace(plan, arrangement, good_rows)
    result = run(ScriptPolicy(["refusal"]), ws)
    assert result.stop == "refusal"
    assert result.tool_calls == 0 and result.trace == []


def test_scripted_agent_repairs_a_flawed_draft_end_to_end(tmp_path):
    result = compose(ComposeRequest(prompt="x"), ScriptedBackend(inject_flaws=True), tmp_path)

    assert result.validation.passed and result.revisions == 1
    tools = [step.tool for step in result.revision_trace]
    assert tools[0] == "check_melody" and tools[1] == "get_bars"
    assert "replace_bar" in tools and tools[-1] == "finish"
    assert all(step.ok for step in result.revision_trace)


def test_scripted_agent_recovers_from_its_own_bad_edit(tmp_path):
    backend = ScriptedBackend(inject_flaws=True, agent_fumbles=True)
    result = compose(ComposeRequest(prompt="x"), backend, tmp_path)

    assert result.validation.passed
    failed = [step for step in result.revision_trace if not step.ok]
    assert len(failed) == 1 and failed[0].tool == "replace_bar"
    assert "not allowed" in failed[0].result
    assert result.revision_trace[-1].tool == "finish" and result.revision_trace[-1].ok


def test_oneshot_reviser_is_still_available(tmp_path):
    result = compose(
        ComposeRequest(prompt="x"), ScriptedBackend(inject_flaws=True), tmp_path, reviser="oneshot"
    )
    assert result.validation.passed and result.revisions == 1
    assert result.revision_trace == []


def test_clean_draft_never_starts_the_agent(tmp_path):
    result = compose(ComposeRequest(prompt="a calm waltz"), ScriptedBackend(), tmp_path)
    assert result.revisions == 0 and result.revision_trace == []
