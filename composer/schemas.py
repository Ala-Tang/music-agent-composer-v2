"""数据模型：大模型的结构化输出、校验报告、对外接口的请求与响应。

面向大模型的模型（CompositionPlan / Melody / Arrangement / Revision）故意不加
数值范围之类的约束：结构由 Pydantic 保证，音乐上的约束交给 theory.validate
用规则检查，这样检查结果可以原样反馈给修订节点。
"""

from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

InstrumentName = Literal["violin", "flute", "piano", "voice"]
TimeSignature = Literal["4/4", "3/4", "2/4", "6/8"]
AccompanimentPattern = Literal["block", "arpeggio", "bass_and_chord"]

_KEY_RE = re.compile(r"^\s*[A-Ga-g](#|b)?\s+(major|minor)\s*$", re.IGNORECASE)


# ---------- 大模型的结构化输出 ----------


class Section(BaseModel):
    name: str = Field(description="Section label such as A or B")
    bars: int = Field(description="Number of bars in this section")


class CompositionPlan(BaseModel):
    title: str
    key: str = Field(description='"<tonic> major" or "<tonic> minor", e.g. "D minor", "Bb major"')
    time_signature: str = Field(description="One of 4/4, 3/4, 2/4, 6/8")
    tempo_bpm: int
    bars: int
    mood: str
    sections: list[Section]
    chord_progression: list[str] = Field(
        description="Exactly one chord symbol per bar, e.g. C, Am, G7, F#dim"
    )


class Note(BaseModel):
    pitch: str = Field(
        description='Scientific pitch such as "C4", "F#5" or "Bb3"; "rest" for a rest'
    )
    duration: float = Field(
        description="Length in quarter notes: 4, 3, 2, 1.5, 1, 0.75, 0.5 or 0.25"
    )


class Bar(BaseModel):
    notes: list[Note]


class Melody(BaseModel):
    bars: list[Bar]


class Arrangement(BaseModel):
    pattern: AccompanimentPattern
    chords: list[str] = Field(description="Exactly one chord symbol per bar")


class FormSection(BaseModel):
    label: str = Field(description='Section label: "A", "B", "C", or a variation such as "A\'" (A with a prime)')
    bars: int = Field(description="Number of bars in this section")
    cadence: Literal["half", "authentic"] = Field(
        description='How the section ends: "half" on a dominant chord tone (open), "authentic" on the tonic (closed)'
    )
    role: str = Field(description="One short phrase: what this section does musically")


class FormPlan(BaseModel):
    """曲式规划：分几段、每段几小节、怎么收尾，以及贯穿全曲的动机。"""

    motif: str = Field(description="The main motif in words: rhythm and contour of its first bar or two")
    sections: list[FormSection]


class StructureFix(BaseModel):
    bar_start: int = Field(description="First bar to change, 1-based")
    bar_end: int = Field(description="Last bar to change, 1-based, inclusive")
    instruction: str = Field(description="What to change, concretely")


class Critique(BaseModel):
    """结构评审 Agent 的结论：结构没问题，或者给出具体到小节的修改要求。"""

    ok: bool
    fixes: list[StructureFix] = Field(default_factory=list)
    summary: str = ""


class FullDraft(BaseModel):
    """一步写完（pipeline="single"）时，一次调用同时给出规划、旋律和编配。"""

    plan: CompositionPlan
    melody: Melody
    arrangement: Arrangement


class Revision(BaseModel):
    melody: Melody
    change_notes: str = Field(description="Briefly, what was changed and why")


# ---------- 规则校验的结果 ----------


class Issue(BaseModel):
    rule: str
    severity: Literal["error", "warning"]
    bar: Optional[int] = Field(default=None, description="1-based bar number, if any")
    message: str


class ValidationReport(BaseModel):
    passed: bool
    issues: list[Issue]
    metrics: dict[str, float]

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "warning"]


class AgentStep(BaseModel):
    """修订 Agent 的一次工具调用。trace 里按调用顺序排列。"""

    turn: int = Field(description="第几轮模型输出（从 1 开始）")
    tool: str
    input: str = Field(description="调用参数，过长时截断")
    ok: bool = Field(description="False 表示工具拒绝了这次调用")
    result: str = Field(description="工具返回给模型的结果，过长时截断")


class BarEdit(BaseModel):
    bar: int = Field(ge=1, description="1-based bar number")
    notes: list[Note]


class ReviewDecision(BaseModel):
    """人工审核给出的决定，用来恢复暂停的工作流。

    approve：照现在的结果渲染；edit：按 edits 改写小节后重新校验；reject：不渲染，直接结束。
    """

    action: Literal["approve", "edit", "reject"]
    edits: list[BarEdit] = Field(default_factory=list)
    note: str = ""


class AttemptRecord(BaseModel):
    """一次校验的摘要。history 里每校验一次追加一条。"""

    attempt: int
    passed: bool
    error_count: int
    warning_count: int
    rules_failed: list[str]


# ---------- 对外接口 ----------


class ComposeRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=500)
    bars: Optional[int] = Field(default=None, ge=2, le=32)
    key: Optional[str] = None
    time_signature: Optional[TimeSignature] = None
    tempo_bpm: Optional[int] = Field(default=None, ge=40, le=220)
    instrument: InstrumentName = "violin"
    max_revisions: int = Field(default=2, ge=0, le=5)
    seed: int = Field(default=0, description="只影响离线规则后端，用于复现结果")
    user_id: Optional[str] = Field(
        default=None, max_length=64, description="开了记忆时，按用户读写偏好和写过的曲子"
    )

    @field_validator("key")
    @classmethod
    def _check_key(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not _KEY_RE.match(value):
            raise ValueError('key must look like "D minor" or "Bb major"')
        return value


class ComposeResponse(BaseModel):
    id: str
    backend: str
    plan: CompositionPlan
    melody: Melody
    arrangement: Arrangement
    validation: ValidationReport
    revisions: int
    history: list[AttemptRecord]
    files: dict[str, str]
    revision_trace: list[AgentStep] = Field(
        default_factory=list, description="修订 Agent 每次工具调用的记录；一次性修订时为空"
    )
    review: Optional[str] = Field(
        default=None, description="人工审核的结果：approved / rejected；没开人工审核时为空"
    )
    references: list[str] = Field(default_factory=list, description="写旋律时参考的民歌标题")
    trace_id: Optional[str] = Field(default=None, description="开了链路追踪时，这次作曲的 trace id")
    form: Optional[FormPlan] = Field(default=None, description="曲式规划（pipeline=form 时）")
    structure: Optional[dict] = Field(default=None, description="曲式检查的结果（pipeline=form 时）")
    critique: Optional[Critique] = Field(default=None, description="结构评审 Agent 的结论（pipeline=form 时）")
    reference_overlap: Optional[float] = Field(
        default=None, description="和参考旋律最长相同音程片段占比（0 到 1），查照抄用；没参考时为空"
    )
