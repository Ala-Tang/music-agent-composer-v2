"""HTTP 接口：正常流程、参数校验、文件下载、后端出错时的状态码。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from composer.api import app, get_backend, get_output_dir
from composer.llm import LLMError
from composer.scripted import ScriptedBackend


class BrokenBackend:
    name = "broken"

    def generate(self, **kwargs):
        raise LLMError("upstream model unavailable")


@pytest.fixture
def client(tmp_path):
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    app.dependency_overrides[get_backend] = lambda: ScriptedBackend(inject_flaws=True)
    yield TestClient(app)
    app.dependency_overrides.clear()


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
