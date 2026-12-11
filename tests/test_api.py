"""HTTP 接口：正常流程、参数校验、文件下载、后端出错时的状态码。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from composer.api import app, get_backend, get_output_dir, quota
from composer.llm import LLMError
from composer.scripted import ScriptedBackend

TEST_KEY = "pytest-access-key"


class BrokenBackend:
    name = "broken"

    def generate(self, **kwargs):
        raise LLMError("upstream model unavailable")


class PaidBackend(ScriptedBackend):
    """顶替 ClaudeBackend 的离线后端：名字像真实模型，每次作曲记 0.6 美元，实际不联网也不花钱。"""

    def __init__(self, model=None, max_cost_usd=None):
        super().__init__()
        self.name = f"claude:{model or 'default'}"

    def cost_usd(self) -> float:
        return 0.6


@pytest.fixture
def client(tmp_path, monkeypatch):
    # 跑测试的终端里就算设了这些变量，也不影响结果
    for name in (
        "COMPOSER_ACCESS_KEY",
        "COMPOSER_DAILY_LIMIT",
        "COMPOSER_DAILY_BUDGET_USD",
        "COMPOSER_MAX_COST_USD",
        "COMPOSER_MODEL",
        "COMPOSER_MODELS",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)
    quota.reset()
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    app.dependency_overrides[get_backend] = lambda: ScriptedBackend(inject_flaws=True)
    yield TestClient(app)
    app.dependency_overrides.clear()
    quota.reset()


@pytest.fixture
def locked(client, monkeypatch):
    """设了访问口令的服务；返回带对口令的请求头。"""
    monkeypatch.setenv("COMPOSER_ACCESS_KEY", TEST_KEY)
    return {"X-Access-Key": TEST_KEY}


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "backend": "scripted"}


def test_compose_and_download(client):
    response = client.post("/compose", json={"prompt": "a calm waltz", "bars": 8})
    assert response.status_code == 200
    body = response.json()
    assert body["validation"]["passed"] is True
    assert body["revisions"] == 1
    assert [r["passed"] for r in body["history"]] == [False, True]
    assert body["plan"]["time_signature"] == "3/4"
    assert len(body["melody"]["bars"]) == 8
    assert set(body["files"]) == {"midi", "musicxml"}

    midi = client.get(body["files"]["midi"])
    assert midi.status_code == 200
    assert midi.headers["content-type"] == "audio/midi"
    assert midi.content[:4] == b"MThd"  # MIDI 文件头

    xml = client.get(body["files"]["musicxml"])
    assert xml.status_code == 200
    assert b"score-partwise" in xml.content


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"prompt": ""},
        {"prompt": "x" * 501},
        {"prompt": "x", "bars": 100},
        {"prompt": "x", "bars": 1},
        {"prompt": "x", "key": "H major"},
        {"prompt": "x", "time_signature": "5/4"},
        {"prompt": "x", "tempo_bpm": 10},
        {"prompt": "x", "instrument": "drums"},
        {"prompt": "x", "max_revisions": 9},
    ],
)
def test_invalid_requests_are_rejected(client, payload):
    assert client.post("/compose", json=payload).status_code == 422


@pytest.mark.parametrize(
    "name",
    ["nope.mid", "0123456789ab.exe", "..%2F..%2Fpyproject.toml", "0123456789ab.mid"],
)
def test_download_only_serves_generated_files(client, name):
    # 最后一个名字格式合法但文件不存在；其余的格式就不合法
    assert client.get(f"/files/{name}").status_code == 404


def test_backend_failure_becomes_502(tmp_path):
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    app.dependency_overrides[get_backend] = lambda: BrokenBackend()
    try:
        response = TestClient(app).post("/compose", json={"prompt": "x"})
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 502
    assert response.json()["detail"] == "upstream model unavailable"


def test_demo_page_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Music Agent Composer" in response.text


def test_query_params_pick_backend_and_model(client, monkeypatch):
    payload = {"prompt": "a calm waltz", "bars": 8}
    clean = client.post("/compose?backend=scripted", json=payload).json()
    assert clean["revisions"] == 0
    flawed = client.post("/compose?backend=scripted-flaws", json=payload).json()
    assert flawed["revisions"] == 1
    assert client.post("/compose?backend=nope", json={"prompt": "x"}).status_code == 422

    # 模型只能从服务器的白名单里选：默认模型加上 COMPOSER_MODELS 里列的
    monkeypatch.setattr("composer.api.ClaudeBackend", PaidBackend)
    monkeypatch.setenv("COMPOSER_MODEL", "claude-haiku-5-5")
    monkeypatch.setenv("COMPOSER_MODELS", "claude-sonnet-5-5")
    picked = client.post("/compose?backend=claude&model=claude-sonnet-5-5", json=payload)
    assert picked.json()["backend"] == "claude:claude-sonnet-5-5"
    # 不传 model 就交给后端自己用默认模型
    assert client.post("/compose?backend=claude", json=payload).json()["backend"] == "claude:default"
    refused = client.post("/compose?backend=claude&model=claude-opus-5-5", json=payload)
    assert refused.status_code == 422
    assert "model must be one of" in refused.json()["detail"]
    # 离线后端不看 model 参数
    assert client.post("/compose?backend=scripted&model=anything", json=payload).status_code == 200


# ---------- 访问口令和每日上限 ----------


def test_session_is_open_when_no_access_key_is_set(client):
    assert client.get("/session").json() == {
        "locked": False,
        "authorized": True,
        "claude_ready": False,
        "model": "claude-opus-5-5",
        "models": ["claude-opus-5-5"],
        "runs_left_today": 200,
        "budget_left_today": 2.0,
    }


def test_session_reports_model_and_credentials(client, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    monkeypatch.setenv("COMPOSER_MODEL", "claude-haiku-5-5")
    monkeypatch.setenv("COMPOSER_MODELS", "claude-haiku-5-5, claude-sonnet-5-5,claude-opus-5-5")
    body = client.get("/session").json()
    assert body["claude_ready"] is True
    assert body["model"] == "claude-haiku-5-5"
    # 默认模型排第一，不重复
    assert body["models"] == ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]


def test_access_key_guards_compose_and_files(client, locked):
    payload = {"prompt": "a calm waltz", "bars": 8}
    assert client.post("/compose", json=payload).status_code == 401
    assert client.post("/compose", json=payload, headers={"X-Access-Key": "wrong"}).status_code == 401

    response = client.post("/compose", json=payload, headers=locked)
    assert response.status_code == 200
    midi = response.json()["files"]["midi"]
    assert client.get(midi).status_code == 401
    assert client.get(midi, headers=locked).status_code == 200

    # 页面本身和健康检查不设防：页面要先加载出来才能输口令，托管平台要探活
    assert client.get("/").status_code == 200
    assert client.get("/health").status_code == 200


def test_session_tells_a_stranger_nothing(client, locked):
    stranger = {"locked": True, "authorized": False}
    assert client.get("/session").json() == stranger
    assert client.get("/session", headers={"X-Access-Key": "wrong"}).json() == stranger
    assert client.get("/session", headers=locked).json()["authorized"] is True


def test_daily_limits_count_only_model_runs(client, monkeypatch):
    monkeypatch.setenv("COMPOSER_DAILY_LIMIT", "1")
    payload = {"prompt": "a calm waltz", "bars": 8}
    # 离线后端不占名额
    assert client.post("/compose", json=payload).status_code == 200
    assert client.get("/session").json()["runs_left_today"] == 1

    app.dependency_overrides[get_backend] = lambda: PaidBackend()
    assert client.post("/compose", json=payload).status_code == 200
    assert client.get("/session").json()["runs_left_today"] == 0
    over = client.post("/compose", json=payload)
    assert over.status_code == 429
    assert "daily limit of 1" in over.json()["detail"]
    # 名额用完后，离线后端照常可用
    assert client.post("/compose?backend=scripted", json=payload).status_code == 200

    # 第二道闸按美元算：每次作曲记 0.6 美元，预算 1 美元，第三次被拦下
    quota.reset()
    monkeypatch.setenv("COMPOSER_DAILY_LIMIT", "10")
    monkeypatch.setenv("COMPOSER_DAILY_BUDGET_USD", "1")
    assert client.post("/compose", json=payload).status_code == 200
    assert client.get("/session").json()["budget_left_today"] == 0.4
    assert client.post("/compose", json=payload).status_code == 200
    broke = client.post("/compose", json=payload)
    assert broke.status_code == 429
    assert "daily budget of $1.00" in broke.json()["detail"]
    assert client.get("/session").json()["budget_left_today"] == 0.0
    assert client.post("/compose?backend=scripted", json=payload).status_code == 200
