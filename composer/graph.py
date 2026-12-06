"""用 LangGraph 的 StateGraph 把节点连成工作流。

    START -> planner -> composer -> arranger -> validator
    validator --通过，或修订次数用完--> renderer -> END
    validator --未通过--> reviser -> validator

开了人工审核（human_review="always" 或 "on_failure"）时，去 renderer 之前先进
human_review 节点暂停，等人决定；需要配一个 checkpointer，见 composer/review.py。
"""

from __future__ import annotations

import inspect
import uuid
from pathlib import Path

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from composer.llm import LLMBackend
from composer.observability import span
from composer.nodes import ComposerNodes, WorkflowOptions, route_after_validation
from composer.schemas import ComposeRequest, ComposeResponse
from composer.scripted import ScriptedBackend
from composer.state import ComposerState


def _traced(name: str, fn):
    """给节点包一层 span。需要 runtime（读写记忆）的节点，包装后仍然让 LangGraph 注入 runtime。"""
    if "runtime" in inspect.signature(fn).parameters:

        def node_with_runtime(state, runtime=None):
            with span(f"node {name}", **{"composer.node": name}):
                return fn(state, runtime=runtime)

        return node_with_runtime

    def node(state):
        with span(f"node {name}", **{"composer.node": name}):
            return fn(state)

    return node


def build_graph(
    backend: LLMBackend,
    output_dir: Path,
    reviser: str = "agent",
    human_review: str = "off",
    checkpointer=None,
    options: WorkflowOptions | None = None,
    store=None,
):
    from composer import review

    if human_review not in review.REVIEW_MODES:
        raise ValueError(f"human_review must be one of {review.REVIEW_MODES}, got {human_review!r}")
    if human_review != "off" and checkpointer is None:
        raise ValueError("human review pauses the graph, so it needs a checkpointer")
    options = options or WorkflowOptions(reviser=reviser)
    nodes = ComposerNodes(backend, output_dir, options=options)
    builder = _TracedBuilder(StateGraph(ComposerState))
    if options.pipeline == "single":
        builder.add_node("single", nodes.single)
    elif options.pipeline == "form":
        builder.add_node("planner", nodes.planner)
        builder.add_node("form_planner", nodes.form_planner)
        builder.add_node("write_section", nodes.write_section)
        builder.add_node("plan_variations", nodes.plan_variations)
        builder.add_node("write_variation", nodes.write_section)
        builder.add_node("assemble", nodes.assemble)
        builder.add_node("arranger", nodes.arranger)
        builder.add_node("structure_critic", nodes.structure_critic)
    else:
        builder.add_node("planner", nodes.planner)
        builder.add_node("composer", nodes.composer)
        builder.add_node("arranger", nodes.arranger)
    builder.add_node("validator", nodes.validator)
    builder.add_node("reviser", nodes.reviser)
    builder.add_node("renderer", nodes.renderer)
    if human_review != "off":
        builder.add_node("human_review", review.human_review)

    if options.pipeline == "single":
        builder.add_edge(START, "single")
        builder.add_edge("single", "validator")
    elif options.pipeline == "form":
        builder.add_edge(START, "planner")
        builder.add_edge("planner", "form_planner")
        # 第一波：每个新材料段（A、B……）各派一个 worker 并行写
        builder.add_conditional_edges("form_planner", _first_wave, ["write_section"])
        builder.add_edge("write_section", "plan_variations")
        # 第二波：变奏段（A'）拿第一波写好的原段当参照来写；没有变奏段就直接拼接
        builder.add_conditional_edges("plan_variations", _second_wave, ["write_variation", "assemble"])
        builder.add_edge("write_variation", "assemble")
        builder.add_edge("assemble", "arranger")
        builder.add_edge("arranger", "validator")
    else:
        builder.add_edge(START, "planner")
        builder.add_edge("planner", "composer")
        builder.add_edge("composer", "arranger")
        builder.add_edge("arranger", "validator")
    def finishing(state: ComposerState) -> str:
        return "human_review" if review.needs_review(human_review, state) else "renderer"

    def after_validation(state: ComposerState) -> str:
        target = route_after_validation(state)
        if target != "renderer":
            return target
        # 曲式流水线：规则通过后，交给结构评审看一次
        if options.pipeline == "form" and state["report"].passed and not state.get("critique_done"):
            return "structure_critic"
        return finishing(state)

    targets = {"reviser": "reviser", "renderer": "renderer"}
    if options.pipeline == "form":
        targets["structure_critic"] = "structure_critic"
        builder.add_conditional_edges(
            "structure_critic",
            lambda state: "reviser" if state.get("critique_pending") else finishing(state),
            {"reviser": "reviser", "renderer": "renderer", **({"human_review": "human_review"} if human_review != "off" else {})},
        )
    if human_review != "off":
        targets["human_review"] = "human_review"
        builder.add_conditional_edges(
            "human_review",
            review.route_after_review,
            {"renderer": "renderer", "validator": "validator", "human_review": "human_review", "end": END},
        )
    builder.add_conditional_edges("validator", after_validation, targets)
    builder.add_edge("reviser", "validator")
    builder.add_edge("renderer", END)
    return builder.graph.compile(checkpointer=checkpointer, store=store)


def _first_wave(state: ComposerState) -> list[Send]:
    common = {"request": state["request"], "plan": state["plan"], "form": state["form"]}
    labels = list(dict.fromkeys(s.label for s in state["form"].sections if "'" not in s.label))
    return [Send("write_section", {**common, "label": label}) for label in labels]


def _second_wave(state: ComposerState):
    from composer.form import base_label

    written = state.get("sections") or {}
    variations = list(dict.fromkeys(s.label for s in state["form"].sections if "'" in s.label))
    if not variations:
        return "assemble"
    common = {"request": state["request"], "plan": state["plan"], "form": state["form"]}
    return [
        Send("write_variation", {**common, "label": label, "reference": written.get(base_label(label))})
        for label in variations
    ]


class _TracedBuilder:
    """包一层 StateGraph：add_node 时自动给节点加 span，其余方法原样转发。"""

    def __init__(self, graph: StateGraph) -> None:
        self.graph = graph

    def add_node(self, name: str, fn) -> None:
        self.graph.add_node(name, _traced(name, fn))

    def __getattr__(self, item):
        return getattr(self.graph, item)


def _structure(final: dict):
    if not final.get("form"):
        return None
    from composer.form import structure_report

    report = structure_report(final["melody"], final["plan"], final["form"])
    return {"score": report["score"], "problems": report["problems"]}


def to_response(final: dict, backend_name: str) -> ComposeResponse:
    from composer.memory import copy_overlap

    review = final.get("review")
    references = final.get("references") or []
    overlap = max((copy_overlap(final["melody"], melody) for _, melody in references), default=None)
    return ComposeResponse(
        id=final["run_id"],
        backend=backend_name,
        plan=final["plan"],
        melody=final["melody"],
        arrangement=final["arrangement"],
        validation=final["report"],
        revisions=final["revision_count"],
        history=final["history"],
        files=final.get("files", {}),  # 人工审核拒绝时不渲染，没有文件
        revision_trace=final.get("revision_trace", []),
        review=review if review in ("approved", "rejected") else None,
        form=final.get("form"),
        structure=_structure(final),
        critique=final.get("critique"),
        references=[title for title, _ in references],
        reference_overlap=overlap,
    )


def compose(
    request: ComposeRequest,
    backend: LLMBackend | None = None,
    output_dir: str | Path = "outputs",
    reviser: str = "agent",
    options: WorkflowOptions | None = None,
    store=None,
) -> ComposeResponse:
    """跑一遍完整的工作流，返回规划、旋律、编配、校验结果和生成的文件名。"""
    backend = backend or ScriptedBackend()
    graph = build_graph(backend, Path(output_dir), reviser=reviser, options=options, store=store)
    chosen = options or WorkflowOptions(reviser=reviser)
    # OpenTelemetry GenAI 约定：固定流程的工作流用 invoke_workflow，模型自己决定下一步的循环用 invoke_agent
    with span(
        "invoke_workflow music-composer",
        **{
            "gen_ai.operation.name": "invoke_workflow",
            "gen_ai.agent.name": "music-composer",
            "composer.backend": backend.name,
            "composer.reviser": chosen.reviser,
            "composer.pipeline": chosen.pipeline,
            "composer.instrument": request.instrument,
        },
    ) as root:
        final = graph.invoke(
            {
                "run_id": uuid.uuid4().hex[:12],
                "request": request,
                "revision_count": 0,
                "history": [],
                "revision_trace": [],
            }
        )
        response = to_response(final, backend.name)
        root.set_attribute("composer.validated", response.validation.passed)
        root.set_attribute("composer.revisions", response.revisions)
        context = root.get_span_context()
        if context.is_valid:
            response = response.model_copy(update={"trace_id": format(context.trace_id, "032x")})
    return response
