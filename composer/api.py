"""FastAPI 服务：把工作流封装成 HTTP 接口。

启动：uv run uvicorn composer.api:app --reload
环境变量：
    COMPOSER_BACKEND     scripted（默认，不需要 API key）或 claude
    COMPOSER_OUTPUT_DIR  生成文件的目录，默认 outputs
    COMPOSER_MODEL / COMPOSER_EFFORT  仅 claude 后端使用
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse

from composer.graph import compose
from composer.llm import ClaudeBackend, LLMBackend, LLMError
from composer.schemas import ComposeRequest, ComposeResponse
from composer.scripted import ScriptedBackend

app = FastAPI(
    title="Music Agent Composer",
    version="0.1.0",
    description="LangGraph 多阶段作曲 Agent：规划、旋律、编配、乐理校验、修订。",
)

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


@app.get("/health")
def health(backend: LLMBackend = Depends(get_backend)) -> dict[str, str]:
    return {"status": "ok", "backend": backend.name}


@app.post("/compose", response_model=ComposeResponse)
def compose_endpoint(
    request: ComposeRequest,
    backend: LLMBackend = Depends(get_backend),
    output_dir: Path = Depends(get_output_dir),
) -> ComposeResponse:
    # 用同步函数：FastAPI 会放到线程池里跑，不会阻塞事件循环
    try:
        result = compose(request, backend=backend, output_dir=output_dir)
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    # 对外返回可下载的地址，而不是磁盘上的文件名
    result.files = {kind: f"/files/{name}" for kind, name in result.files.items()}
    return result


@app.get("/files/{filename}")
def download(filename: str, output_dir: Path = Depends(get_output_dir)) -> FileResponse:
    # 只接受本服务生成的文件名格式，挡掉路径穿越
    if not _FILE_RE.match(filename):
        raise HTTPException(status_code=404, detail="file not found")
    path = output_dir / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="file not found")
    return FileResponse(path, media_type=_MEDIA_TYPES[filename.rsplit(".", 1)[1]], filename=filename)
