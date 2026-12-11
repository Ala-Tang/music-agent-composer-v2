"""FastAPI 服务：把工作流封装成 HTTP 接口。

启动：uv run uvicorn composer.api:app --reload
环境变量：
    COMPOSER_BACKEND     scripted（默认，不需要 API key）或 claude
    COMPOSER_OUTPUT_DIR  生成文件的目录，默认 outputs
    COMPOSER_MODEL / COMPOSER_EFFORT  仅 claude 后端使用

    COMPOSER_MODELS      演示页可选的模型，逗号分隔；不设就只有 COMPOSER_MODEL 一个

把服务放到公网时用的保护（本机使用都可以不设）：
    COMPOSER_ACCESS_KEY        访问口令。设了之后，/compose 和 /files 必须带请求头 X-Access-Key
    COMPOSER_DAILY_LIMIT       每天最多跑多少次真实模型，默认 200；离线后端不计数
    COMPOSER_DAILY_BUDGET_USD  每天真实模型最多花多少美元，默认 2；模型之间单价差几十倍，光限次数不够
    COMPOSER_MAX_COST_USD      单次作曲的费用上限（美元），不设就不限
"""

from __future__ import annotations

import hmac
import os
import re
import threading
from datetime import date
from pathlib import Path
from typing import Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse

from composer.graph import compose
from composer.llm import DEFAULT_MODEL, ClaudeBackend, LLMBackend, LLMError
from composer.schemas import ComposeRequest, ComposeResponse
from composer.scripted import ScriptedBackend

app = FastAPI(
    title="Music Agent Composer",
    version="0.1.0",
    description="LangGraph 多阶段作曲 Agent：规划、旋律、编配、乐理校验、修订。",
)

_DEMO_PAGE = Path(__file__).parent / "static" / "demo.html"
_FILE_RE = re.compile(r"^[0-9a-f]{12}\.(mid|musicxml)$")
_MEDIA_TYPES = {"mid": "audio/midi", "musicxml": "application/vnd.recordare.musicxml+xml"}


def get_output_dir() -> Path:
    return Path(os.environ.get("COMPOSER_OUTPUT_DIR", "outputs"))


def get_backend() -> LLMBackend:
    kind = os.environ.get("COMPOSER_BACKEND", "scripted").lower()
    if kind == "claude":
        return ClaudeBackend()
    if kind == "scripted":
        return ScriptedBackend()
    raise HTTPException(status_code=500, detail=f"unknown COMPOSER_BACKEND '{kind}'")


BackendChoice = Literal["scripted", "scripted-flaws", "claude"]

DEFAULT_DAILY_LIMIT = 200
DEFAULT_DAILY_BUDGET_USD = 2.0


def allowed_models() -> list[str]:
    """演示页可以选的模型：一份写在服务器上的白名单，请求里的模型名必须在里面。

    默认模型（COMPOSER_MODEL）总在名单里，排第一；COMPOSER_MODELS 里的接在后面。
    """
    default = os.environ.get("COMPOSER_MODEL", DEFAULT_MODEL)
    extra = [name.strip() for name in os.environ.get("COMPOSER_MODELS", "").split(",")]
    return list(dict.fromkeys([default, *(name for name in extra if name)]))


def make_backend(choice: BackendChoice, model: Optional[str] = None) -> LLMBackend:
    """演示页按请求选后端。scripted-flaws 让离线后端第一稿故意出错，用来展示修订循环。"""
    if choice == "claude":
        cap = os.environ.get("COMPOSER_MAX_COST_USD")
        return ClaudeBackend(model=model, max_cost_usd=float(cap) if cap else None)
    return ScriptedBackend(inject_flaws=choice == "scripted-flaws")


# ---------- 放到公网时的保护：访问口令和每日用量上限 ----------


def _access_key() -> Optional[str]:
    return os.environ.get("COMPOSER_ACCESS_KEY") or None


def _key_matches(given: Optional[str]) -> bool:
    """没设口令时一律放行。比较用 compare_digest，耗时不随猜对了几位而变。"""
    expected = _access_key()
    if expected is None:
        return True
    return given is not None and hmac.compare_digest(given.encode(), expected.encode())


def require_access(x_access_key: Optional[str] = Header(default=None)) -> None:
    if not _key_matches(x_access_key):
        raise HTTPException(status_code=401, detail="access key required")


class DailyQuota:
    """真实模型每天最多跑多少次、最多花多少钱。口令万一泄露，一天的花费也有上限。

    两道闸：次数，和按 token 用量估出来的美元。可选的模型之间单价差几十倍，
    所以光限次数不够。计数放在内存里，按服务器的日期换天，服务重启会清零；只有一个进程时够用。
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()  # /compose 在线程池里跑，可能同时进来
        self._day: Optional[date] = None
        self._used = 0
        self._spent = 0.0

    @staticmethod
    def limit() -> int:
        return int(os.environ.get("COMPOSER_DAILY_LIMIT", DEFAULT_DAILY_LIMIT))

    @staticmethod
    def budget() -> float:
        return float(os.environ.get("COMPOSER_DAILY_BUDGET_USD", DEFAULT_DAILY_BUDGET_USD))

    def _roll(self) -> None:
        today = date.today()
        if self._day != today:
            self._day, self._used, self._spent = today, 0, 0.0

    def remaining(self) -> int:
        with self._lock:
            self._roll()
            return max(0, self.limit() - self._used)

    def budget_left(self) -> float:
        with self._lock:
            self._roll()
            return round(max(0.0, self.budget() - self._spent), 4)

    def take(self) -> Optional[str]:
        """占用一次名额。成功返回 None；当天的次数或预算用完时返回原因，不占名额。

        预算是在一次作曲跑完后才记账的，所以最多会超出一次作曲的花费。
        """
        with self._lock:
            self._roll()
            if self._used >= self.limit():
                return f"daily limit of {self.limit()} model runs reached"
            if self._spent >= self.budget():
                return f"daily budget of ${self.budget():.2f} for model runs is used up"
            self._used += 1
            return None

    def add_cost(self, usd: float) -> None:
        with self._lock:
            self._roll()
            self._spent += max(0.0, usd)

    def reset(self) -> None:
        with self._lock:
            self._day, self._used, self._spent = None, 0, 0.0


quota = DailyQuota()


def _metered(backend: LLMBackend) -> bool:
    """只有真实模型花钱，才占每日名额。"""
    return backend.name.startswith("claude")


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def demo_page() -> HTMLResponse:
    return HTMLResponse(_DEMO_PAGE.read_text(encoding="utf-8"))


@app.get("/health")
def health(backend: LLMBackend = Depends(get_backend)) -> dict[str, str]:
    return {"status": "ok", "backend": backend.name}


@app.get("/session")
def session(x_access_key: Optional[str] = Header(default=None)) -> dict:
    """演示页打开时先问一次：要不要口令、口令对不对、真实模型能不能用。

    口令不对时只回答前两项，不透露模型和剩余名额。
    """
    info: dict = {"locked": _access_key() is not None, "authorized": _key_matches(x_access_key)}
    if info["authorized"]:
        info["claude_ready"] = bool(
            os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
        )
        models = allowed_models()
        info["model"] = models[0]  # 默认模型
        info["models"] = models
        info["runs_left_today"] = quota.remaining()
        info["budget_left_today"] = quota.budget_left()
    return info


@app.post("/compose", response_model=ComposeResponse, dependencies=[Depends(require_access)])
def compose_endpoint(
    request: ComposeRequest,
    backend_choice: Optional[BackendChoice] = Query(default=None, alias="backend"),
    model: Optional[str] = Query(default=None, description="只对 backend=claude 有效，必须在服务器的白名单里"),
    default_backend: LLMBackend = Depends(get_backend),
    output_dir: Path = Depends(get_output_dir),
) -> ComposeResponse:
    if backend_choice == "claude" and model is not None and model not in allowed_models():
        raise HTTPException(status_code=422, detail=f"model must be one of {allowed_models()}")
    # 不传 ?backend= 时沿用环境变量 COMPOSER_BACKEND，和原来的行为一致
    try:
        backend = make_backend(backend_choice, model) if backend_choice else default_backend
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    metered = _metered(backend)
    if metered:
        refused = quota.take()
        if refused:
            raise HTTPException(status_code=429, detail=f"{refused}; the offline backends still work")
    # 用同步函数：FastAPI 会放到线程池里跑，不会阻塞事件循环
    try:
        result = compose(request, backend=backend, output_dir=output_dir)
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    finally:
        if metered:
            # 失败的调用也花了钱，照样记进当天的预算
            quota.add_cost(getattr(backend, "cost_usd", lambda: 0.0)())
    # 对外返回可下载的地址，而不是磁盘上的文件名
    result.files = {kind: f"/files/{name}" for kind, name in result.files.items()}
    return result


@app.get("/files/{filename}", dependencies=[Depends(require_access)])
def download(filename: str, output_dir: Path = Depends(get_output_dir)) -> FileResponse:
    # 只接受本服务生成的文件名格式，挡掉路径穿越
    if not _FILE_RE.match(filename):
        raise HTTPException(status_code=404, detail="file not found")
    path = output_dir / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="file not found")
    return FileResponse(path, media_type=_MEDIA_TYPES[filename.rsplit(".", 1)[1]], filename=filename)
