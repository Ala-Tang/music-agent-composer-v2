"""用 LangGraph 的 StateGraph 把节点连成工作流。

    START -> planner -> composer -> arranger -> validator
    validator --通过，或修订次数用完--> renderer -> END
    validator --未通过--> reviser -> validator
"""

from __future__ import annotations

import uuid
from pathlib import Path

from langgraph.graph import END, START, StateGraph

from composer.llm import LLMBackend
from composer.nodes import ComposerNodes, route_after_validation
from composer.schemas import ComposeRequest, ComposeResponse
from composer.scripted import ScriptedBackend
from composer.state import ComposerState


def build_graph(backend: LLMBackend, output_dir: Path):
    nodes = ComposerNodes(backend, output_dir)
    builder = StateGraph(ComposerState)
    builder.add_node("planner", nodes.planner)
    builder.add_node("composer", nodes.composer)
    builder.add_node("arranger", nodes.arranger)
    builder.add_node("validator", nodes.validator)
    builder.add_node("reviser", nodes.reviser)
    builder.add_node("renderer", nodes.renderer)

    builder.add_edge(START, "planner")
    builder.add_edge("planner", "composer")
    builder.add_edge("composer", "arranger")
    builder.add_edge("arranger", "validator")
    builder.add_conditional_edges(
        "validator",
        route_after_validation,
        {"reviser": "reviser", "renderer": "renderer"},
    )
    builder.add_edge("reviser", "validator")
    builder.add_edge("renderer", END)
    return builder.compile()


def compose(
    request: ComposeRequest,
    backend: LLMBackend | None = None,
    output_dir: str | Path = "outputs",
) -> ComposeResponse:
    """跑一遍完整的工作流，返回规划、旋律、编配、校验结果和生成的文件名。"""
    backend = backend or ScriptedBackend()
    graph = build_graph(backend, Path(output_dir))
    final = graph.invoke(
        {
            "run_id": uuid.uuid4().hex[:12],
            "request": request,
            "revision_count": 0,
            "history": [],
        }
    )
    return ComposeResponse(
        id=final["run_id"],
        backend=backend.name,
        plan=final["plan"],
        melody=final["melody"],
        arrangement=final["arrangement"],
        validation=final["report"],
        revisions=final["revision_count"],
        history=final["history"],
        files=final["files"],
    )
