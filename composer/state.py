"""LangGraph 工作流的共享状态。

每个节点只返回自己负责的字段，LangGraph 负责合并。history 用 operator.add
做 reducer：校验节点每跑一次就追加一条记录，而不是覆盖。

注意：这个文件不能加 `from __future__ import annotations`，
LangGraph 需要在运行时读到真实的类型注解来识别 reducer。
"""

import operator
from typing import Annotated, TypedDict

from composer.schemas import (
    Arrangement,
    AttemptRecord,
    ComposeRequest,
    CompositionPlan,
    Melody,
    ValidationReport,
)


class ComposerState(TypedDict, total=False):
    run_id: str
    request: ComposeRequest
    plan: CompositionPlan
    melody: Melody
    arrangement: Arrangement
    report: ValidationReport
    revision_count: int
    history: Annotated[list[AttemptRecord], operator.add]
    files: dict[str, str]
