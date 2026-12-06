"""修订 Agent 的 harness：让模型一轮一轮地调用工具，直到改完或用完预算。

一轮的过程：
1. 把对话（messages）和工具说明交给策略（policy），策略返回这一轮要调用的工具；
2. harness 依次执行这些工具，把结果作为 tool_result 追加到对话里；
3. 回到第 1 步。

harness 负责的是模型自己管不了的事：
- 预算：工具调用总数有上限，到了就停，防止死循环和费用失控；
- 出错处理：工具报错不抛异常，而是把错误原因交回给模型，让它自己改；
- 收尾：只有 finish 被接受（校验通过）才算完成，模型自己停下不算；
- 记录：每次工具调用都记进 trace，事后能看清 Agent 每一步做了什么。

策略是可替换的：ClaudeBackend 每一轮调一次 Messages API；
离线的 ScriptedAgent 按固定规则出招。两者走的是同一个循环和同一套工具。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Optional, Protocol

from composer.observability import span
from composer.schemas import AgentStep, Melody
from composer.tools import TOOL_SPECS, MelodyWorkspace

DEFAULT_MAX_TOOL_CALLS = 16


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]


@dataclass
class AgentTurn:
    """策略这一轮的输出。

    content 是要原样追加进对话的 assistant 消息内容。对 Claude 来说就是
    response.content，里面可能有 thinking 块，必须原样传回，不能只抽出文字。
    """

    tool_calls: list[ToolCall]
    content: Any
    stop_reason: str = "tool_use"
    text: str = ""


class AgentPolicy(Protocol):
    def next_turn(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        workspace: MelodyWorkspace,
    ) -> AgentTurn:
        """看完目前的对话，决定下一步调用哪些工具。

        workspace 只给不读自然语言的离线策略用；Claude 只看 messages。
        """
        ...


@dataclass
class AgentRun:
    melody: Melody
    stop: str  # finished / budget / no_finish / refusal / truncated
    model_turns: int
    tool_calls: int
    trace: list[AgentStep] = field(default_factory=list)
    summary: str = ""
    kept_best: bool = False  # 没交卷时交回的是之前更好的一稿


def _short(value: Any, limit: int = 160) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def run_agent(
    policy: AgentPolicy,
    workspace: MelodyWorkspace,
    *,
    system: str,
    user: str,
    max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS,
    tools: Optional[list[dict[str, Any]]] = None,
    agent_name: str = "reviser",
) -> AgentRun:
    tools = tools if tools is not None else TOOL_SPECS
    with span(
        f"invoke_agent {agent_name}",
        **{"gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": agent_name, "composer.tools.offered": len(tools)},
    ) as agent_span:
        run = _run_agent(policy, workspace, system=system, user=user, max_tool_calls=max_tool_calls, tools=tools)
        agent_span.set_attribute("composer.agent.stop", run.stop)
        agent_span.set_attribute("composer.agent.tool_calls", run.tool_calls)
        agent_span.set_attribute("composer.agent.model_turns", run.model_turns)
        agent_span.set_attribute("composer.agent.kept_best", run.kept_best)
    return run


def _run_agent(policy, workspace, *, system, user, max_tool_calls, tools) -> AgentRun:
    offered = {spec["name"] for spec in tools}
    messages: list[dict[str, Any]] = [{"role": "user", "content": user}]
    trace: list[AgentStep] = []
    calls_used = 0
    model_turns = 0
    summary = ""

    while True:
        try:
            turn = policy.next_turn(system=system, messages=messages, tools=tools, workspace=workspace)
        except Exception as exc:
            # 费用预算用完：不算出错，停下来交回目前最好的一稿
            if getattr(exc, "kind", None) != "budget":
                raise
            stop = "cost_budget"
            break
        model_turns += 1
        messages.append({"role": "assistant", "content": turn.content})

        if turn.stop_reason == "refusal":
            stop = "refusal"
            break
        if turn.stop_reason == "max_tokens":
            stop = "truncated"
            break
        if not turn.tool_calls:
            # 模型没调用 finish 就自己停了。草稿保留，交给工作流的校验节点去判。
            stop = "no_finish"
            break

        results: list[dict[str, Any]] = []
        finished = False
        for call in turn.tool_calls:
            if calls_used >= max_tool_calls:
                text, is_error = "tool budget used up; stop here", True
            elif call.name not in offered:
                # 只能用这次给出的工具；不在清单里的调用也计入预算，防止反复乱调
                calls_used += 1
                text, is_error = f"unknown tool '{call.name}'; available: {sorted(offered)}", True
            else:
                calls_used += 1
                with span(
                    f"execute_tool {call.name}",
                    **{
                        "gen_ai.operation.name": "execute_tool",
                        "gen_ai.tool.name": call.name,
                        "gen_ai.tool.call.id": call.id,
                    },
                ) as tool_span:
                    result = workspace.run(call.name, call.input)
                    tool_span.set_attribute("composer.tool.ok", not result.is_error)
                    if result.is_error:
                        tool_span.set_attribute("error.type", "tool_rejected")
                text, is_error = result.text, result.is_error
                if result.finished:
                    finished = True
                    summary = str(call.input.get("summary", ""))
            trace.append(
                AgentStep(
                    turn=model_turns,
                    tool=call.name,
                    input=_short(call.input),
                    ok=not is_error,
                    result=_short(text),
                )
            )
            # 同一轮的多个工具结果必须放在同一条 user 消息里，id 要和 tool_use 对上。
            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": call.id,
                    "content": text,
                    "is_error": is_error,
                }
            )
        messages.append({"role": "user", "content": results})

        if finished:
            stop = "finished"
            break
        if calls_used >= max_tool_calls:
            stop = "budget"
            break

    # 没有正常交卷（预算用完、自己停了、拒答、截断）时，交回目前最好的一稿而不是最后一稿：
    # 最后几步改坏了的话，好的版本不会丢。正常交卷时最后一稿就是通过校验的那一稿。
    melody = workspace.melody
    kept_best = False
    if stop != "finished" and workspace.best_melody != workspace.melody:
        if workspace.best_score < workspace._score(workspace.validate()):
            melody, kept_best = workspace.best_melody, True

    return AgentRun(
        melody=melody,
        stop=stop,
        model_turns=model_turns,
        tool_calls=calls_used,
        trace=trace,
        summary=summary,
        kept_best=kept_best,
    )
