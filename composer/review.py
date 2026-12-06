"""人工审核（human-in-the-loop）与中断恢复。

开了人工审核后，工作流在渲染之前停下来，把结果交给人看：
- approve：照现在的结果渲染；
- edit：按人给的小节改写旋律，再走一遍校验（人改的也要过规则）；
- reject：不渲染，直接结束。

停下来靠 LangGraph 的 interrupt()：节点第一次执行到 interrupt 时抛出一个特殊异常，
LangGraph 把当前状态存进 checkpointer，然后把 interrupt 的内容返回给调用方。
之后用同一个 thread_id 调用 graph.invoke(Command(resume=决定))，LangGraph 从
checkpointer 读回状态，从这个节点的开头重新执行，这一次 interrupt() 直接返回人的决定。

checkpointer 用 SqliteSaver，状态存在一个 SQLite 文件里，所以暂停之后进程可以退出，
换一个进程、甚至第二天，用同一个 thread_id 照样能接着跑。

命令行演示：

    uv run python -m composer.review start "a calm waltz" --thread demo --flaws --max-revisions 0
    uv run python -m composer.review status --thread demo
    uv run python -m composer.review resume --thread demo --approve
"""

from __future__ import annotations

import argparse
import inspect
import json
import sqlite3
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command, interrupt
from pydantic import BaseModel

from composer import schemas
from composer.llm import LLMBackend
from composer.schemas import ComposeRequest, ComposeResponse, ReviewDecision
from composer.state import ComposerState
from composer.tools import MelodyWorkspace, format_issues

REVIEW_MODES = ("off", "on_failure", "always")
DEFAULT_DB = Path("outputs/checkpoints.sqlite")


# ---------- 节点与路由 ----------


def review_payload(state: ComposerState) -> dict[str, Any]:
    """暂停时交给审核人的内容：校验结果、修订了几次、整段旋律。"""
    plan, request, report = state["plan"], state["request"], state["report"]
    workspace = MelodyWorkspace(plan, state["melody"], state["arrangement"], request.instrument)
    payload: dict[str, Any] = {
        "passed": report.passed,
        "revisions": state.get("revision_count", 0),
        "issues": format_issues(report),
        "melody": workspace.get_bars(1, len(state["melody"].bars)).text,
        "how_to_resume": 'Command(resume={"action": "approve" | "edit" | "reject", "edits": [...]})',
    }
    if state.get("review_error"):
        payload["previous_edit_rejected"] = state["review_error"]
    return payload


def human_review(state: ComposerState, runtime=None) -> dict:
    """在渲染前暂停，等人决定。

    注意：恢复时 LangGraph 会从这个函数的开头重新执行，所以 interrupt 之前不能有
    副作用（写文件、调用模型、扣费）。这里 interrupt 之前只是组装要展示的内容。
    """
    decision = interrupt(review_payload(state), response_schema=ReviewDecision)
    if decision.action == "approve":
        return {"review": "approved", "review_error": ""}
    if decision.action == "reject":
        # 审核人写了拒绝理由，就存成这个用户的一条长期偏好，下次规划时带上
        store = getattr(runtime, "store", None) if runtime is not None else None
        user_id = state["request"].user_id
        if store is not None and user_id and decision.note.strip():
            from composer import memory

            memory.remember_preference(store, user_id, decision.note, source="review")
        return {"review": "rejected", "review_error": ""}

    # edit：用修订 Agent 同一套工具改小节，人给的音符也要过格式检查
    request = state["request"]
    workspace = MelodyWorkspace(state["plan"], state["melody"], state["arrangement"], request.instrument)
    problems = []
    for edit in decision.edits:
        result = workspace.replace_bar(edit.bar, [note.model_dump() for note in edit.notes])
        if result.is_error:
            problems.append(result.text)
    if problems or not decision.edits:
        return {"review": "invalid", "review_error": "\n".join(problems) or "edit needs at least one bar"}
    return {"review": "edited", "review_error": "", "melody": workspace.melody}


def route_after_review(state: ComposerState) -> str:
    return {
        "approved": "renderer",
        "rejected": "end",
        "edited": "validator",  # 人改过的旋律重新校验
        "invalid": "human_review",  # 改得不合格式，带着原因再问一次
    }[state["review"]]


def needs_review(mode: str, state: ComposerState) -> bool:
    if mode == "always":
        return True
    if mode == "on_failure":
        return not state["report"].passed
    return False


# ---------- checkpointer ----------


def _schema_allowlist() -> list[tuple[str, str]]:
    """允许从检查点里还原的类：只放本项目的数据模型。

    LangGraph 的序列化器默认会还原检查点里出现的任何类，并提示以后会禁止。
    显式列出白名单，被篡改的检查点文件就没法让它去加载别的类。
    """
    return [
        (schemas.__name__, name)
        for name, obj in vars(schemas).items()
        if inspect.isclass(obj) and issubclass(obj, BaseModel) and obj.__module__ == schemas.__name__
    ]


def open_checkpointer(db_path: str | Path = DEFAULT_DB) -> SqliteSaver:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # SqliteSaver 内部有锁，所以可以关掉 sqlite3 的同线程检查（官方示例也是这样）
    conn = sqlite3.connect(str(path), check_same_thread=False)
    serde = JsonPlusSerializer(allowed_msgpack_modules=_schema_allowlist())
    return SqliteSaver(conn, serde=serde)


# ---------- 开始、恢复、查看 ----------


@dataclass
class RunStatus:
    thread_id: str
    paused: bool
    pending: Optional[dict[str, Any]] = None  # 暂停时交给审核人的内容
    result: Optional[ComposeResponse] = None  # 跑完时的结果
    next_nodes: tuple[str, ...] = ()


def _graph(backend, output_dir, checkpointer, human_review, reviser):
    from composer.graph import build_graph

    return build_graph(
        backend,
        Path(output_dir),
        reviser=reviser,
        human_review=human_review,
        checkpointer=checkpointer,
    )


def _status(graph, config, thread_id: str, backend_name: str) -> RunStatus:
    from composer.graph import to_response

    snapshot = graph.get_state(config)
    pending = [i for task in snapshot.tasks for i in task.interrupts]
    if pending:
        return RunStatus(thread_id, True, pending=pending[0].value, next_nodes=tuple(snapshot.next))
    if snapshot.next:  # 中途停了，但不是因为 interrupt（例如进程被杀）
        return RunStatus(thread_id, False, next_nodes=tuple(snapshot.next))
    return RunStatus(thread_id, False, result=to_response(snapshot.values, backend_name))


def start(
    request: ComposeRequest,
    backend: LLMBackend,
    checkpointer,
    *,
    thread_id: Optional[str] = None,
    output_dir: str | Path = "outputs",
    human_review: str = "always",
    reviser: str = "agent",
) -> RunStatus:
    thread_id = thread_id or uuid.uuid4().hex[:12]
    config = {"configurable": {"thread_id": thread_id}}
    graph = _graph(backend, output_dir, checkpointer, human_review, reviser)
    graph.invoke(
        {"run_id": thread_id, "request": request, "revision_count": 0, "history": [], "revision_trace": []},
        config,
    )
    return _status(graph, config, thread_id, backend.name)


def resume(
    thread_id: str,
    decision: ReviewDecision | dict[str, Any],
    backend: LLMBackend,
    checkpointer,
    *,
    output_dir: str | Path = "outputs",
    human_review: str = "always",
    reviser: str = "agent",
) -> RunStatus:
    config = {"configurable": {"thread_id": thread_id}}
    graph = _graph(backend, output_dir, checkpointer, human_review, reviser)
    if not _status(graph, config, thread_id, backend.name).paused:
        raise ValueError(f"thread {thread_id!r} is not waiting for a review")
    value = decision.model_dump() if isinstance(decision, BaseModel) else decision
    graph.invoke(Command(resume=value), config)
    return _status(graph, config, thread_id, backend.name)


def continue_run(
    thread_id: str,
    backend: LLMBackend,
    checkpointer,
    *,
    output_dir: str | Path = "outputs",
    human_review: str = "always",
    reviser: str = "agent",
) -> RunStatus:
    """进程中途崩了（不是 interrupt 暂停）时，从最后一个检查点接着跑。

    invoke(None, config) 的意思是“不给新输入，从这个 thread 的最新检查点继续”。
    已经跑完的节点不会重跑，所以前面已经付过费的模型调用不会再调一次。
    """
    config = {"configurable": {"thread_id": thread_id}}
    graph = _graph(backend, output_dir, checkpointer, human_review, reviser)
    current = _status(graph, config, thread_id, backend.name)
    if current.paused:
        raise ValueError(f"thread {thread_id!r} is waiting for a review; use resume")
    if not current.next_nodes:
        raise ValueError(f"thread {thread_id!r} has nothing left to run")
    graph.invoke(None, config)
    return _status(graph, config, thread_id, backend.name)


def status(
    thread_id: str,
    backend: LLMBackend,
    checkpointer,
    *,
    output_dir: str | Path = "outputs",
    human_review: str = "always",
    reviser: str = "agent",
) -> RunStatus:
    config = {"configurable": {"thread_id": thread_id}}
    graph = _graph(backend, output_dir, checkpointer, human_review, reviser)
    return _status(graph, config, thread_id, backend.name)


# ---------- 命令行 ----------


def _parse_bar(text: str) -> list[dict[str, Any]]:
    """把 "C5:2,D5:1,rest:1" 解析成音符列表。"""
    notes = []
    for item in text.split(","):
        pitch, _, duration = item.strip().partition(":")
        notes.append({"pitch": pitch, "duration": float(duration)})
    return notes


def _print(run: RunStatus) -> None:
    if run.paused:
        print(f"thread {run.thread_id}: PAUSED for human review")
        print(json.dumps(run.pending, ensure_ascii=False, indent=2))
    elif run.result is not None:
        r = run.result
        print(f"thread {run.thread_id}: finished, review={r.review}, validated={r.validation.passed}")
        for kind, name in r.files.items():
            print(f"  {kind:<9} {name}")
    else:
        print(f"thread {run.thread_id}: stopped before {', '.join(run.next_nodes)}")


def main(argv: Optional[list[str]] = None) -> int:
    from composer.llm import ClaudeBackend
    from composer.scripted import ScriptedBackend

    parser = argparse.ArgumentParser(prog="python -m composer.review", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("start", "resume", "continue", "status"):
        p = sub.add_parser(name)
        p.add_argument("--thread", required=name != "start", help="thread_id；start 时不给就自动生成")
        p.add_argument("--db", type=Path, default=DEFAULT_DB, help="SQLite 检查点文件")
        p.add_argument("--backend", default="scripted", choices=["scripted", "claude"])
        p.add_argument("--flaws", action="store_true", help="离线后端故意先写错")
        p.add_argument("--mode", default="always", choices=["always", "on_failure"])
        p.add_argument("--out", type=Path, default=Path("outputs"))
        if name == "start":
            p.add_argument("prompt")
            p.add_argument("--max-revisions", type=int, default=2)
        if name == "resume":
            group = p.add_mutually_exclusive_group(required=True)
            group.add_argument("--approve", action="store_true")
            group.add_argument("--reject", action="store_true")
            group.add_argument("--edit", nargs=2, metavar=("BAR", "NOTES"), help='如 4 "C5:4"')
    args = parser.parse_args(argv)

    backend = ClaudeBackend() if args.backend == "claude" else ScriptedBackend(inject_flaws=args.flaws)
    checkpointer = open_checkpointer(args.db)
    common = dict(output_dir=args.out, human_review=args.mode)
    try:
        if args.command == "start":
            request = ComposeRequest(prompt=args.prompt, max_revisions=args.max_revisions)
            run = start(request, backend, checkpointer, thread_id=args.thread, **common)
        elif args.command == "status":
            run = status(args.thread, backend, checkpointer, **common)
        elif args.command == "continue":
            run = continue_run(args.thread, backend, checkpointer, **common)
        else:
            if args.approve:
                decision = ReviewDecision(action="approve")
            elif args.reject:
                decision = ReviewDecision(action="reject")
            else:
                decision = ReviewDecision(
                    action="edit", edits=[{"bar": int(args.edit[0]), "notes": _parse_bar(args.edit[1])}]
                )
            run = resume(args.thread, decision, backend, checkpointer, **common)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        checkpointer.conn.close()
    _print(run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
