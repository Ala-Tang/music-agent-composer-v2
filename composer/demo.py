"""一条命令启动演示页：起服务，在本机运行时顺手打开浏览器。

    uv run --env-file .env python -m composer.demo

默认只监听本机的 127.0.0.1:8001。放到公网时用环境变量 HOST=0.0.0.0 和 PORT，
这时必须设 COMPOSER_ACCESS_KEY，否则拒绝启动：没有口令，任何人都能花掉 API 额度。
三个保护用的环境变量见 composer/api.py 开头。

演示默认用 Haiku：便宜、快，初稿偶尔不合格，正好能看到修订 Agent 干活。
页面上可以改选 Sonnet 或 Opus（单价约是 Haiku 的 20 倍和 40 倍）。
默认模型用 COMPOSER_MODEL 改，可选名单用 COMPOSER_MODELS 改。
"""

from __future__ import annotations

import os
import threading
import webbrowser

DEMO_MODEL = "claude-haiku-5-5"
DEMO_MODELS = "claude-haiku-5-5,claude-sonnet-5-5,claude-opus-5-5"
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
MIN_ACCESS_KEY_LENGTH = 12  # 太短的口令能被一个个试出来


def main() -> None:
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8001"))
    local = host in LOCAL_HOSTS
    if not local and len(os.environ.get("COMPOSER_ACCESS_KEY", "")) < MIN_ACCESS_KEY_LENGTH:
        raise SystemExit(
            f"refusing to listen on {host}: set COMPOSER_ACCESS_KEY to an access key of at least "
            f"{MIN_ACCESS_KEY_LENGTH} characters before exposing the demo to other machines"
        )
    os.environ.setdefault("COMPOSER_MODEL", DEMO_MODEL)
    os.environ.setdefault("COMPOSER_MODELS", DEMO_MODELS)

    import uvicorn

    # 先导入 app（music21 比较慢），这样服务一开始监听就能马上响应，浏览器不会打开得太早。
    from composer.api import app

    if local:
        threading.Timer(1.0, webbrowser.open, args=[f"http://localhost:{port}"]).start()
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
