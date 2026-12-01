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
