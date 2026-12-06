"""链路追踪：span 树的形状、GenAI 约定的属性、工具出错和暂停的标记、JSONL 导出；以及费用预算让 harness 停下。"""

from __future__ import annotations

import io

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from composer.agent import run_agent
from composer.graph import compose
from composer.llm import LLMError
from composer.observability import print_tree, setup_tracing
from composer.review import start
from composer.schemas import ComposeRequest
from composer.scripted import ScriptedBackend
from composer.tools import MelodyWorkspace
from tests.conftest import make_arrangement, make_melody, make_plan

EXPORTER = InMemorySpanExporter()
setup_tracing(exporter=EXPORTER)  # 全局只注册一次


@pytest.fixture
def spans():
    EXPORTER.clear()
    yield EXPORTER
    EXPORTER.clear()


def by_id(finished):
    return {s.context.span_id: s for s in finished}


def parent_name(span_, index):
    return index[span_.parent.span_id].name if span_.parent and span_.parent.span_id in index else None


def test_compose_produces_one_trace_with_nested_spans(spans, tmp_path):
    result = compose(ComposeRequest(prompt="x"), ScriptedBackend(inject_flaws=True, agent_fumbles=True), tmp_path)
    finished = spans.get_finished_spans()
    index = by_id(finished)
    names = [s.name for s in finished]

    (root,) = [s for s in finished if s.name == "invoke_workflow music-composer"]
    assert root.attributes["gen_ai.operation.name"] == "invoke_workflow"
    assert root.attributes["composer.validated"] is True and root.attributes["composer.revisions"] == 1
    assert format(root.context.trace_id, "032x") == result.trace_id
    assert len({s.context.trace_id for s in finished}) == 1  # 全在一条链路里

    for node in ("planner", "composer", "arranger", "validator", "reviser", "renderer"):
        assert f"node {node}" in names
        for node_span in [s for s in finished if s.name == f"node {node}"]:  # 校验节点会跑两次
            assert parent_name(node_span, index) == "invoke_workflow music-composer"
    assert names.count("node validator") == 2

    (agent,) = [s for s in finished if s.name == "invoke_agent reviser"]
    assert parent_name(agent, index) == "node reviser"
    assert agent.attributes["composer.agent.stop"] == "finished"

    tools = [s for s in finished if s.name.startswith("execute_tool ")]
    assert len(tools) == len(result.revision_trace)
    for tool in tools:
        assert parent_name(tool, index) == "invoke_agent reviser"
        assert tool.attributes["gen_ai.operation.name"] == "execute_tool"
        assert tool.attributes["gen_ai.tool.name"] == tool.name.split(" ", 1)[1]
        assert tool.attributes["gen_ai.tool.call.id"]
    rejected = [t for t in tools if t.attributes.get("composer.tool.ok") is False]
    assert len(rejected) == 1 and rejected[0].attributes["error.type"] == "tool_rejected"


def test_a_review_pause_is_not_an_error(spans, tmp_path):
    start(ComposeRequest(prompt="x"), ScriptedBackend(), InMemorySaver(), thread_id="t", output_dir=tmp_path)
    (review,) = [s for s in spans.get_finished_spans() if s.name == "node human_review"]
    assert review.attributes["composer.paused"] is True
    assert review.status.status_code.name != "ERROR"


def test_a_failing_node_is_marked_as_an_error(spans, tmp_path):
    class Broken(ScriptedBackend):
        def generate(self, *, task, **kwargs):
            if task == "arrange":
                raise RuntimeError("boom")
            return super().generate(task=task, **kwargs)

    with pytest.raises(RuntimeError):
        compose(ComposeRequest(prompt="x"), Broken(), tmp_path)
    (arranger,) = [s for s in spans.get_finished_spans() if s.name == "node arranger"]
    assert arranger.status.status_code.name == "ERROR"
    assert arranger.attributes["error.type"] == "RuntimeError"


def test_jsonl_export_and_tree_view(tmp_path):
    path = tmp_path / "traces.jsonl"
    setup_tracing(path)
    compose(ComposeRequest(prompt="x"), ScriptedBackend(inject_flaws=True), tmp_path)
    buffer = io.StringIO()
    print_tree(path, out=buffer)
    text = buffer.getvalue()
    assert text.splitlines()[1].startswith("invoke_workflow music-composer")
    assert "  node reviser" in text and "    invoke_agent reviser" in text
    assert "      execute_tool check_melody" in text


class BudgetPolicy:
    """第一轮正常改好，第二轮“预算用完”。"""

    def __init__(self):
        self.turn = 0

    def next_turn(self, *, system, messages, tools, workspace):
        from composer.agent import AgentTurn, ToolCall

        self.turn += 1
        if self.turn > 1:
            raise LLMError("cost budget used up", kind="budget")
        call = ToolCall(id="c1", name="replace_bar", input={"bar": 4, "notes": [{"pitch": "C5", "duration": 4}]})
        return AgentTurn(tool_calls=[call], content=[{"type": "tool_use", "id": "c1", "name": "replace_bar", "input": call.input}])


def test_running_out_of_budget_stops_the_agent_and_keeps_the_best_draft(good_rows):
    good_rows[3] = [("D5", 4)]
    ws = MelodyWorkspace(make_plan(), make_melody(good_rows), make_arrangement(), "violin")
    run = run_agent(BudgetPolicy(), ws, system="S", user="U")
    assert run.stop == "cost_budget"
    assert run.melody.bars[3].notes[0].pitch == "C5"


def test_other_errors_from_the_policy_still_raise(good_rows):
    class Failing:
        def next_turn(self, **kwargs):
            raise LLMError("network", kind="connection")

    ws = MelodyWorkspace(make_plan(), make_melody(good_rows), make_arrangement(), "violin")
    with pytest.raises(LLMError):
        run_agent(Failing(), ws, system="S", user="U")
