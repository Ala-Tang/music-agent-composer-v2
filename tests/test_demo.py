"""演示页的启动入口：本机直接起，对外监听时没有访问口令就拒绝启动。"""

from __future__ import annotations

import pytest
import uvicorn

from composer import demo


@pytest.fixture
def started(monkeypatch):
    """把真正起服务和开浏览器的两步换成记录，返回记录。"""
    calls: dict = {"timers": []}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: calls.update(run=kwargs))
    monkeypatch.setattr(demo.threading, "Timer", lambda *args, **kwargs: calls["timers"].append(kwargs) or _NoTimer())
    # 让 main() 里的 setdefault 不改动测试环境
    monkeypatch.setenv("COMPOSER_MODEL", "claude-opus-5-5")
    monkeypatch.setenv("COMPOSER_MODELS", "claude-opus-5-5")
    for name in ("HOST", "PORT", "COMPOSER_ACCESS_KEY"):
        monkeypatch.delenv(name, raising=False)
    return calls


class _NoTimer:
    def start(self) -> None:
        pass


def test_local_start_listens_on_loopback_and_opens_the_browser(started):
    demo.main()
    assert started["run"] == {"host": "127.0.0.1", "port": 8001}
    assert started["timers"] == [{"args": ["http://localhost:8001"]}]


def test_public_start_without_access_key_is_refused(started, monkeypatch):
    monkeypatch.setenv("HOST", "0.0.0.0")
    with pytest.raises(SystemExit, match="COMPOSER_ACCESS_KEY"):
        demo.main()
    # 太短的口令同样不行
    monkeypatch.setenv("COMPOSER_ACCESS_KEY", "short")
    with pytest.raises(SystemExit, match="at least 12 characters"):
        demo.main()
    assert "run" not in started


def test_public_start_with_access_key_uses_host_and_port(started, monkeypatch):
    monkeypatch.setenv("HOST", "0.0.0.0")
    monkeypatch.setenv("PORT", "7860")
    monkeypatch.setenv("COMPOSER_ACCESS_KEY", "pytest-access-key")
    demo.main()
    assert started["run"] == {"host": "0.0.0.0", "port": 7860}
    assert started["timers"] == []  # 服务器上不开浏览器
