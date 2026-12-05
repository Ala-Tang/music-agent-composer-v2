"""LangGraph 工作流的共享状态。

每个节点只返回自己负责的字段，LangGraph 负责合并。history 用 operator.add
做 reducer：校验节点每跑一次就追加一条记录，而不是覆盖。

LangGraph 建图时用 typing.get_type_hints 读这里的注解来找 reducer，
所以注解里用到的名字（Annotated、operator、各个 schema）都要在模块顶层导入。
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
