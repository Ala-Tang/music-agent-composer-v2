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
    """名字像真实模型的离线后端：用来测每日上限，不花钱。"""

    name = "claude:fake"


@pytest.fixture
def client(tmp_path, monkeypatch):
    # 跑测试的终端里就算设了这些变量，也不影响结果
    for name in ("COMPOSER_ACCESS_KEY", "COMPOSER_DAILY_LIMIT", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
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


def test_backend_query_param_picks_backend(client):
    clean = client.post("/compose?backend=scripted", json={"prompt": "a calm waltz", "bars": 8}).json()
    assert clean["revisions"] == 0
    flawed = client.post("/compose?backend=scripted-flaws", json={"prompt": "a calm waltz", "bars": 8}).json()
    assert flawed["revisions"] == 1
    assert client.post("/compose?backend=nope", json={"prompt": "x"}).status_code == 422


# ---------- 访问口令和每日上限 ----------


def test_session_is_open_when_no_access_key_is_set(client):
    assert client.get("/session").json() == {
        "locked": False,
        "authorized": True,
        "claude_ready": False,
        "model": "claude-opus-5-5",
        "runs_left_today": 200,
    }


def test_session_reports_model_and_credentials(client, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    monkeypatch.setenv("COMPOSER_MODEL", "claude-haiku-5-5")
    body = client.get("/session").json()
    assert body["claude_ready"] is True
    assert body["model"] == "claude-haiku-5-5"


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


def test_daily_limit_counts_only_model_runs(client, monkeypatch):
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
