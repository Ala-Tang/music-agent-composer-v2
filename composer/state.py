"""LangGraph 工作流的共享状态。

每个节点只返回自己负责的字段，LangGraph 负责合并。history 用 operator.add
做 reducer：校验节点每跑一次就追加一条记录，而不是覆盖。

LangGraph 建图时用 typing.get_type_hints 读这里的注解来找 reducer，
所以注解里用到的名字（Annotated、operator、各个 schema）都要在模块顶层导入。
"""

import operator
from typing import Annotated, Optional, TypedDict

from composer.schemas import (
    AgentStep,
    Arrangement,
    AttemptRecord,
    Critique,
    FormPlan,
    ComposeRequest,
    CompositionPlan,
    Melody,
    ValidationReport,
)


def merge_sections(left: dict | None, right: dict | None) -> dict:
    """并行写各段时，每个分支只返回自己那一段；reducer 把它们按段名合并到一起。"""
    return {**(left or {}), **(right or {})}


class ComposerState(TypedDict, total=False):
    run_id: str
    request: ComposeRequest
    plan: CompositionPlan
    melody: Melody
    arrangement: Arrangement
    report: ValidationReport
    revision_count: int
    history: Annotated[list[AttemptRecord], operator.add]
    # 修订 Agent 的工具调用记录，同样用追加的 reducer：修订两次就是两段记录接在一起。
    revision_trace: Annotated[list[AgentStep], operator.add]
    # 人工审核：review 是最近一次决定（approved / edited / rejected / invalid），
    # review_error 是人改的小节没通过格式检查时的原因，下次暂停时一并给审核人看。
    review: str
    review_error: str
    # 写旋律时给模型参考的真实民歌片段（标题，旋律），评测时用来查有没有照抄
    references: list
    # 曲式流水线（pipeline="form"）：曲式规划、各段写好的旋律（并行写，按段名合并）、结构评审
    form: FormPlan
    sections: Annotated[dict[str, Melody], merge_sections]
    critique: Optional[Critique]
    critique_done: bool  # 结构评审已经跑过（只跑一次）
    critique_pending: bool  # 评审提的修改还没交给修订 Agent
    files: dict[str, str]
