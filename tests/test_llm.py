"""ClaudeBackend：不联网，用假的 client 检查请求参数和各种失败情况的处理。"""

from __future__ import annotations

from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from composer.llm import DEFAULT_MODEL, FALLBACK_BETA, ClaudeBackend, LLMError
from composer.schemas import Melody
from tests.conftest import GOOD_ROWS, make_melody


class FakeClient:
    """模仿 anthropic.Anthropic().beta.messages.parse 的最小替身。"""

    def __init__(self, response=None, error=None):
        self.calls: list[dict] = []
        self._response, self._error = response, error
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))

    def _parse(self, **kwargs):
        self.calls.append(kwargs)
        if self._error:
            raise self._error
        return self._response


def reply(stop_reason="end_turn", parsed="default"):
    if parsed == "default":
        parsed = make_melody(GOOD_ROWS)
    return SimpleNamespace(
        stop_reason=stop_reason,
        parsed_output=parsed,
        usage=SimpleNamespace(input_tokens=120, output_tokens=30),
        model="claude-opus-5-5",
    )


def call(backend):
    return backend.generate(
        task="melody", schema=Melody, system="SYSTEM", user="USER", context={"ignored": True}
    )


def test_request_shape():
    client = FakeClient(reply())
    backend = ClaudeBackend(client=client)
    result = call(backend)

    assert result == make_melody(GOOD_ROWS)
    (kwargs,) = client.calls
    assert kwargs["model"] == DEFAULT_MODEL == "claude-opus-5-5"
    assert kwargs["output_format"] is Melody
    assert kwargs["system"] == "SYSTEM"
    assert kwargs["messages"] == [{"role": "user", "content": "USER"}]
    assert kwargs["output_config"] == {"effort": "medium"}
    assert kwargs["fallbacks"] == "default"
    assert kwargs["betas"] == [FALLBACK_BETA]
    assert "thinking" not in kwargs and "temperature" not in kwargs
    assert backend.name == "claude:claude-opus-5-5"


def test_model_and_effort_come_from_arguments_or_environment(monkeypatch):
    monkeypatch.setenv("COMPOSER_MODEL", "claude-haiku-5-5")
    monkeypatch.setenv("COMPOSER_EFFORT", "low")
    from_env = ClaudeBackend(client=FakeClient(reply()))
    assert (from_env.model, from_env.effort) == ("claude-haiku-5-5", "low")
    explicit = ClaudeBackend(model="claude-sonnet-5-5", effort="high", client=FakeClient(reply()))
    assert (explicit.model, explicit.effort) == ("claude-sonnet-5-5", "high")


@pytest.mark.parametrize(
    "response, fragment, kind",
    [
        (reply(stop_reason="refusal"), "declined", "refusal"),
        (reply(stop_reason="max_tokens"), "cut off", "truncated"),
        (reply(parsed=None), "no structured output", "invalid_output"),
    ],
)
def test_unusable_responses_raise(response, fragment, kind):
    backend = ClaudeBackend(client=FakeClient(response))
    with pytest.raises(LLMError, match=fragment) as excinfo:
        call(backend)
    assert excinfo.value.kind == kind
    # 这些调用同样计费，用量照记。
    assert backend.usage == {"calls": 1, "input_tokens": 120, "output_tokens": 30}


def test_usage_and_served_model_are_recorded_per_instance():
    client = FakeClient(reply())
    backend = ClaudeBackend(client=client)
    call(backend)
    call(backend)
    assert backend.usage == {"calls": 2, "input_tokens": 240, "output_tokens": 60}
    assert backend.served_models == {"claude-opus-5-5"}

    other = backend.fresh()
    assert (other.model, other.effort) == (backend.model, backend.effort)
    assert other.usage == {"calls": 0, "input_tokens": 0, "output_tokens": 0}
    call(other)
    assert len(client.calls) == 3  # 共用同一个 client
    assert backend.usage["calls"] == 2 and other.usage["calls"] == 1


def test_replies_without_usage_do_not_break_accounting():
    bare = SimpleNamespace(stop_reason="end_turn", parsed_output=make_melody(GOOD_ROWS))
    backend = ClaudeBackend(client=FakeClient(bare))
    call(backend)
    assert backend.usage == {"calls": 1, "input_tokens": 0, "output_tokens": 0}
    assert backend.served_models == set()


def _status_error(cls, status):
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("boom", response=httpx2.Response(status, request=request), body=None)


@pytest.mark.parametrize(
    "error, fragment, kind",
    [
        (_status_error(anthropic.AuthenticationError, 401), "authentication failed", "credentials"),
        (_status_error(anthropic.RateLimitError, 429), "rate limit", "rate_limit"),
        (_status_error(anthropic.BadRequestError, 400), "error 400", "api"),
        (
            anthropic.APIConnectionError(
                request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
            ),
            "could not reach",
            "connection",
        ),
    ],
)
def test_sdk_errors_are_translated(error, fragment, kind):
    backend = ClaudeBackend(client=FakeClient(error=error))
    with pytest.raises(LLMError, match=fragment) as excinfo:
        call(backend)
    assert excinfo.value.__cause__ is error
    assert excinfo.value.kind == kind
    assert backend.usage["calls"] == 0


def test_missing_credentials_are_reported_clearly():
    # 没有任何凭据时 SDK 抛的是 TypeError，原文照抄自 anthropic 2.14。
    error = TypeError(
        '"Could not resolve authentication method. Expected one of api_key, auth_token, '
        'or credentials to be set. Or for the `Authorization` header to be explicitly omitted"'
    )
    with pytest.raises(LLMError, match="no Claude API credentials found") as excinfo:
        call(ClaudeBackend(client=FakeClient(error=error)))
    assert excinfo.value.__cause__ is error
    assert excinfo.value.kind == "credentials"


def test_unrelated_type_errors_are_not_swallowed():
    with pytest.raises(TypeError, match="something else"):
        call(ClaudeBackend(client=FakeClient(error=TypeError("something else"))))
