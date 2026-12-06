"""大模型后端的统一接口，以及 Claude 的实现。

节点只依赖 LLMBackend.generate：给一个 Pydantic 模型，返回它的一个已校验实例。
这样工作流本身不关心背后是 Claude 还是离线规则后端（composer/scripted.py）。
"""

from __future__ import annotations

import os
from typing import Any, Protocol, TypeVar

import anthropic
from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "medium"
# 服务端回退：模型因安全策略拒答时，由 API 在同一次调用里换模型重跑。
FALLBACK_BETA = "server-side-fallback-2026-07-01"
# 超时和重试交给 SDK：超时、429、5xx、断线会按指数退避自动重试，不用自己写重试循环。
DEFAULT_TIMEOUT_S = 120.0
DEFAULT_MAX_RETRIES = 3
# 每百万 token 的美元单价（输入，输出），用来按 token 数估算费用、执行费用预算。
# 缓存写入按输入价的 1.25 倍、缓存读取按 0.1 倍算（官方文档的默认倍率）。
PRICES: dict[str, tuple[float, float]] = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
CACHE = {"type": "ephemeral"}


def estimate_cost(usage: dict[str, int], model: str) -> float:
    price_in, price_out = PRICES.get(model, PRICES[DEFAULT_MODEL])
    return (
        usage.get("input_tokens", 0) * price_in
        + usage.get("cache_creation_input_tokens", 0) * price_in * 1.25
        + usage.get("cache_read_input_tokens", 0) * price_in * 0.1
        + usage.get("output_tokens", 0) * price_out
    ) / 1e6


class LLMError(RuntimeError):
    """后端没能给出可用的结构化结果。

    kind 说明原因，评测脚本靠它区分“调用没成功”和“模型没写好”：
    credentials / rate_limit / api / connection 是调用问题，不算模型的失败；
    refusal / truncated / invalid_output 是模型输出的问题；
    budget 是这次作曲的费用预算用完了，harness 主动停下。
    """

    def __init__(self, message: str, kind: str = "api") -> None:
        super().__init__(message)
        self.kind = kind


class LLMBackend(Protocol):
    name: str

    def generate(
        self,
        *,
        task: str,
        schema: type[T],
        system: str,
        user: str,
        context: dict[str, Any],
    ) -> T:
        """按 schema 生成一个结构化结果。

        task 是节点名（plan / melody / arrange / revise）。
        system 和 user 是给大模型的提示词；context 是同样信息的结构化版本，
        供不读自然语言的后端（离线规则后端）使用。
        """
        ...


class ClaudeBackend:
    """通过 Anthropic 官方 SDK 调用 Claude，用结构化输出拿到 Pydantic 实例。"""

    def __init__(
        self,
        model: str | None = None,
        effort: str | None = None,
        client: anthropic.Anthropic | None = None,
        *,
        timeout: float = DEFAULT_TIMEOUT_S,
        max_retries: int = DEFAULT_MAX_RETRIES,
        max_cost_usd: float | None = None,
        cache: bool = True,
    ) -> None:
        self.model = model or os.environ.get("COMPOSER_MODEL", DEFAULT_MODEL)
        self.effort = effort or os.environ.get("COMPOSER_EFFORT", DEFAULT_EFFORT)
        # 不传参数时，SDK 会依次读取 ANTHROPIC_API_KEY、ANTHROPIC_AUTH_TOKEN
        # 或 `ant auth login` 留下的本地凭据。
        self._client = client or anthropic.Anthropic(timeout=timeout, max_retries=max_retries)
        self.timeout, self.max_retries = timeout, max_retries
        self.max_cost_usd = max_cost_usd  # 这个后端实例（评测时是一个用例）最多花多少钱
        self.cache = cache  # 提示词缓存：系统提示词和对话前缀不变时，重复部分按 0.1 倍计价
        self.name = f"claude:{self.model}"
        # 这个后端实例累计的调用次数与 token 用量，以及实际应答的模型
        # （开了服务端回退时，应答的可能不是请求的那个）。
        self.usage: dict[str, int] = {
            "calls": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
        }
        self.served_models: set[str] = set()

    def fresh(self) -> "ClaudeBackend":
        """同一个连接、清零的用量计数。评测时每个用例用一个，便于按用例统计用量。"""
        return ClaudeBackend(
            model=self.model,
            effort=self.effort,
            client=self._client,
            timeout=self.timeout,
            max_retries=self.max_retries,
            max_cost_usd=self.max_cost_usd,
            cache=self.cache,
        )

    def cost_usd(self) -> float:
        return estimate_cost(self.usage, self.model)

    def _check_budget(self, task: str) -> None:
        """每次调用前检查费用预算。用完了就抛 budget，由 harness 决定怎么收尾。"""
        if self.max_cost_usd is not None and self.cost_usd() >= self.max_cost_usd:
            raise LLMError(
                f"cost budget of ${self.max_cost_usd:.3f} used up before '{task}' (spent ${self.cost_usd():.4f})",
                kind="budget",
            )

    def _system(self, system: str):
        """系统提示词放一个固定的缓存断点：它在每次调用里都一样，是最该缓存的部分。"""
        if not self.cache:
            return system
        return [{"type": "text", "text": system, "cache_control": CACHE}]

    def _record(self, response: Any) -> None:
        usage = getattr(response, "usage", None)
        self.usage["calls"] += 1
        for key in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
            self.usage[key] += getattr(usage, key, 0) or 0
        model = getattr(response, "model", None)
        if model:
            self.served_models.add(model)

    def generate(
        self,
        *,
        task: str,
        schema: type[T],
        system: str,
        user: str,
        context: dict[str, Any],
    ) -> T:
        self._check_budget(task)
        try:
            response = self._client.beta.messages.parse(
                model=self.model,
                max_tokens=16000,
                system=self._system(system),
                messages=[{"role": "user", "content": user}],
                output_format=schema,
                output_config={"effort": self.effort},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except ValidationError as exc:
            raise LLMError(
                f"'{task}' output did not match {schema.__name__}: {exc}", kind="invalid_output"
            ) from exc
        except Exception as exc:
            raise _as_llm_error(exc, task) from exc

        # 拒答和截断的调用同样计费，所以先记用量再判断结果。
        self._record(response)
        if response.stop_reason == "refusal":
            raise LLMError(f"the model declined the '{task}' request", kind="refusal")
        if response.stop_reason == "max_tokens":
            raise LLMError(f"'{task}' output was cut off at max_tokens", kind="truncated")
        parsed = response.parsed_output
        if parsed is None:
            raise LLMError(f"'{task}' returned no structured output", kind="invalid_output")
        return parsed

    def next_turn(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        workspace: Any = None,
    ) -> "AgentTurn":
        """修订 Agent 的一轮：把目前的对话和工具说明发给 Claude，取回它要调用的工具。

        这里只做一次 API 调用；循环、执行工具、预算都在 composer/agent.py 的 harness 里。
        """
        from composer.agent import AgentTurn, ToolCall

        self._check_budget("revise_agent")
        # 缓存：系统提示词上一个固定断点，再用顶层的自动缓存覆盖越来越长的对话。
        # 这样每一轮都能读到上一轮已经缓存的前缀，只为新增的部分付全价。
        # 工具定义的顺序和内容每轮都一样（TOOL_SPECS 是固定的列表），不会让缓存失效。
        extra = {"cache_control": CACHE} if self.cache else {}
        try:
            response = self._client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                system=self._system(system),
                messages=messages,
                tools=tools,
                output_config={"effort": self.effort},
                betas=[FALLBACK_BETA],
                fallbacks="default",
                **extra,
            )
        except Exception as exc:
            raise _as_llm_error(exc, "revise_agent") from exc

        self._record(response)
        calls = [
            ToolCall(id=block.id, name=block.name, input=dict(block.input or {}))
            for block in response.content
            if getattr(block, "type", None) == "tool_use"
        ]
        text = "".join(
            getattr(block, "text", "") for block in response.content if getattr(block, "type", None) == "text"
        )
        # response.content 原样交回：里面的 thinking 块下一轮必须原封不动地带上。
        return AgentTurn(
            tool_calls=calls, content=response.content, stop_reason=response.stop_reason, text=text
        )


def _as_llm_error(exc: Exception, task: str) -> Exception:
    """把 SDK 的异常翻成 LLMError，kind 说明是哪一类失败。认不出的异常原样返回。"""
    if isinstance(exc, TypeError):
        # 找不到任何凭据时，SDK 在发请求之前就抛 TypeError，而不是 AuthenticationError。
        if "authentication method" not in str(exc):
            return exc
        return LLMError(
            "no Claude API credentials found: put ANTHROPIC_API_KEY=... in a .env file "
            "and run with `uv run --env-file .env ...`, or set the environment variable",
            kind="credentials",
        )
    if isinstance(exc, anthropic.AuthenticationError):
        return LLMError(
            "Claude API authentication failed: check that ANTHROPIC_API_KEY is valid",
            kind="credentials",
        )
    if isinstance(exc, anthropic.RateLimitError):
        return LLMError(f"Claude API rate limit reached during '{task}'", kind="rate_limit")
    if isinstance(exc, anthropic.APIStatusError):
        return LLMError(
            f"Claude API error {exc.status_code} during '{task}': {exc.message}", kind="api"
        )
    if isinstance(exc, anthropic.APIConnectionError):
        return LLMError(f"could not reach the Claude API during '{task}'", kind="connection")
    return exc
