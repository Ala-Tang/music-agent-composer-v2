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


class LLMError(RuntimeError):
    """后端没能给出可用的结构化结果。

    kind 说明原因，评测脚本靠它区分“调用没成功”和“模型没写好”：
    credentials / rate_limit / api / connection 是调用问题，不算模型的失败；
    refusal / truncated / invalid_output 是模型输出的问题。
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
    ) -> None:
        self.model = model or os.environ.get("COMPOSER_MODEL", DEFAULT_MODEL)
        self.effort = effort or os.environ.get("COMPOSER_EFFORT", DEFAULT_EFFORT)
        # 不传参数时，SDK 会依次读取 ANTHROPIC_API_KEY、ANTHROPIC_AUTH_TOKEN
        # 或 `ant auth login` 留下的本地凭据。
        self._client = client or anthropic.Anthropic()
        self.name = f"claude:{self.model}"
        # 这个后端实例累计的调用次数与 token 用量，以及实际应答的模型
        # （开了服务端回退时，应答的可能不是请求的那个）。
        self.usage: dict[str, int] = {"calls": 0, "input_tokens": 0, "output_tokens": 0}
        self.served_models: set[str] = set()

    def fresh(self) -> "ClaudeBackend":
        """同一个连接、清零的用量计数。评测时每个用例用一个，便于按用例统计用量。"""
        return ClaudeBackend(model=self.model, effort=self.effort, client=self._client)

    def _record(self, response: Any) -> None:
        usage = getattr(response, "usage", None)
        self.usage["calls"] += 1
        self.usage["input_tokens"] += getattr(usage, "input_tokens", 0) or 0
        self.usage["output_tokens"] += getattr(usage, "output_tokens", 0) or 0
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
        try:
            response = self._client.beta.messages.parse(
                model=self.model,
                max_tokens=16000,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_format=schema,
                output_config={"effort": self.effort},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except TypeError as exc:
            # 找不到任何凭据时，SDK 在发请求之前就抛 TypeError，而不是 AuthenticationError。
            if "authentication method" not in str(exc):
                raise
            raise LLMError(
                "no Claude API credentials found: put ANTHROPIC_API_KEY=... in a .env file "
                "and run with `uv run --env-file .env ...`, or set the environment variable",
                kind="credentials",
            ) from exc
        except anthropic.AuthenticationError as exc:
            raise LLMError(
                "Claude API authentication failed: check that ANTHROPIC_API_KEY is valid",
                kind="credentials",
            ) from exc
        except anthropic.RateLimitError as exc:
            raise LLMError(
                f"Claude API rate limit reached during '{task}'", kind="rate_limit"
            ) from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(
                f"Claude API error {exc.status_code} during '{task}': {exc.message}", kind="api"
            ) from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError(
                f"could not reach the Claude API during '{task}'", kind="connection"
            ) from exc
        except ValidationError as exc:
            raise LLMError(
                f"'{task}' output did not match {schema.__name__}: {exc}", kind="invalid_output"
            ) from exc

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
