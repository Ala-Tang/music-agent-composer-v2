"""“有没有照要求写”的评测：从结果里反抽属性，和提示词的要求比对。

规则校验（theory.validate）只回答“守不守乐理规则”。一首曲子可以完全守规则，却没有照
用户说的写：要的是 d 小调却写成 F 大调，要 6/8 拍却写成 4/4。这里补上这一块。

做法借自 Text2midi（AAAI 2025）的 CK/CKD 指标和 MuseCoco 的“属性控制准确率”：
给每个用例标上要求（Expectations），从生成结果里用 music21 抽出同样的属性，逐项比对。

调性分两种看：
- declared：规划节点写下的调性（模型“说”自己用了什么调）；
- detected：music21 用 Krumhansl 调性剖面从旋律的音里分析出来的调性（模型“实际”写了什么调）。
两者不一致，说明模型嘴上说一个调，写出来是另一个调。

短旋律的调性分析噪声很大（几小节单旋律，第一和第二候选的相关系数常常只差零点几），
所以 key_detected 的口径是：要求的调是 music21 给出的前两个候选之一就算对。
"""

from __future__ import annotations

from typing import Literal, Optional

from music21 import note as m21note
from music21 import stream as m21stream
from pydantic import BaseModel, ConfigDict, Field

from composer import theory
from composer.schemas import CompositionPlan, Melody

Mode = Literal["major", "minor"]


class Expectations(BaseModel):
    """一个用例的要求。没写的项不检查。"""

    model_config = ConfigDict(extra="forbid")

    key: Optional[str] = Field(default=None, description='例如 "D minor"')
    mode: Optional[Mode] = None
    time_signature: Optional[str] = None
    tempo_min: Optional[int] = None
    tempo_max: Optional[int] = None
    bars: Optional[int] = None
    max_range_semitones: Optional[int] = Field(default=None, description="最高音和最低音相差不超过多少半音")
    pitch_classes: Optional[list[str]] = Field(
        default=None, description='只允许用这些音级，例如五声音阶 ["C", "D", "E", "G", "A"]'
    )


class Attributes(BaseModel):
    """从结果里抽出来的属性。"""

    declared_key: str
    detected_key: Optional[str]
    detected_confidence: Optional[float]
    detected_candidates: list[str] = Field(default_factory=list, description="music21 的前两个候选调")
    time_signature: str
    tempo_bpm: int
    bars: int
    pitch_range_semitones: int
    pitch_classes_used: list[str]


class Check(BaseModel):
    attribute: str
    expected: str
    actual: str
    passed: bool
    partial: bool = Field(default=False, description="调性写成了关系大小调，CKD 口径算对")


_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]


def _pc(name: str) -> int:
    return theory.parse_pitch(name + "4").pitchClass


def _canonical_key(text: str) -> tuple[int, str]:
    key = theory.parse_key(text)
    return key.tonic.pitchClass, key.mode


def _melody_stream(melody: Melody) -> m21stream.Part:
    part = m21stream.Part()
    for bar in melody.bars:
        for item in bar.notes:
            if theory.is_rest(item.pitch):
                part.append(m21note.Rest(quarterLength=item.duration))
                continue
            try:
                part.append(m21note.Note(theory.parse_pitch(item.pitch), quarterLength=item.duration))
            except theory.TheoryError:
                part.append(m21note.Rest(quarterLength=item.duration))
    return part


def extract(plan: CompositionPlan, melody: Melody) -> Attributes:
    midis: list[int] = []
    pcs: set[int] = set()
    for bar in melody.bars:
        for item in bar.notes:
            if theory.is_rest(item.pitch):
                continue
            try:
                parsed = theory.parse_pitch(item.pitch)
            except theory.TheoryError:
                continue
            midis.append(parsed.midi)
            pcs.add(parsed.pitchClass)

    detected = confidence = None
    candidates: list[str] = []
    if len(midis) >= 3:
        analysed = _melody_stream(melody).analyze("key")
        for k in [analysed, *analysed.alternateInterpretations[:1]]:
            candidates.append(f"{k.tonic.name.replace('-', 'b')} {k.mode}")
        detected = candidates[0]
        confidence = round(float(analysed.correlationCoefficient), 3)

    return Attributes(
        declared_key=plan.key,
        detected_key=detected,
        detected_confidence=confidence,
        detected_candidates=candidates,
        time_signature=plan.time_signature,
        tempo_bpm=plan.tempo_bpm,
        bars=len(melody.bars),
        pitch_range_semitones=(max(midis) - min(midis)) if midis else 0,
        pitch_classes_used=[_NAMES[pc] for pc in sorted(pcs)],
    )


def _key_check(name: str, expected: str, actual: Optional[str]) -> Check:
    if actual is None:
        return Check(attribute=name, expected=expected, actual="none", passed=False)
    want_pc, want_mode = _canonical_key(expected)
    got_pc, got_mode = _canonical_key(actual)
    exact = (want_pc, want_mode) == (got_pc, got_mode)
    # 关系大小调：C 大调和 a 小调用同一组音，CKD 口径算对
    relative = (want_mode != got_mode) and (
        (want_mode == "major" and got_pc == (want_pc + 9) % 12)
        or (want_mode == "minor" and got_pc == (want_pc + 3) % 12)
    )
    return Check(attribute=name, expected=expected, actual=actual, passed=exact, partial=exact or relative)


def score(expect: Expectations, attrs: Attributes) -> list[Check]:
    checks: list[Check] = []
    if expect.key:
        checks.append(_key_check("key", expect.key, attrs.declared_key))
        top1 = _key_check("key_detected", expect.key, attrs.detected_key)
        in_top2 = any(_key_check("k", expect.key, c).passed for c in attrs.detected_candidates)
        checks.append(
            top1.model_copy(
                update={
                    "actual": " / ".join(attrs.detected_candidates) or "none",
                    "passed": in_top2,
                    "partial": in_top2 or top1.partial,
                }
            )
        )
    if expect.mode:
        declared_mode = _canonical_key(attrs.declared_key)[1]
        checks.append(Check(attribute="mode", expected=expect.mode, actual=declared_mode, passed=declared_mode == expect.mode))
        detected_mode = _canonical_key(attrs.detected_key)[1] if attrs.detected_key else "none"
        checks.append(
            Check(attribute="mode_detected", expected=expect.mode, actual=detected_mode, passed=detected_mode == expect.mode)
        )
    if expect.time_signature:
        checks.append(
            Check(
                attribute="time_signature",
                expected=expect.time_signature,
                actual=attrs.time_signature,
                passed=attrs.time_signature == expect.time_signature,
            )
        )
    if expect.tempo_min is not None or expect.tempo_max is not None:
        low = expect.tempo_min if expect.tempo_min is not None else 0
        high = expect.tempo_max if expect.tempo_max is not None else 10_000
        checks.append(
            Check(
                attribute="tempo",
                expected=f"{low}-{high}" if expect.tempo_max is not None else f">={low}",
                actual=str(attrs.tempo_bpm),
                passed=low <= attrs.tempo_bpm <= high,
            )
        )
    if expect.bars is not None:
        checks.append(Check(attribute="bars", expected=str(expect.bars), actual=str(attrs.bars), passed=attrs.bars == expect.bars))
    if expect.max_range_semitones is not None:
        checks.append(
            Check(
                attribute="range",
                expected=f"<={expect.max_range_semitones}",
                actual=str(attrs.pitch_range_semitones),
                passed=attrs.pitch_range_semitones <= expect.max_range_semitones,
            )
        )
    if expect.pitch_classes:
        allowed = {_pc(name) for name in expect.pitch_classes}
        used = {_pc(name) for name in attrs.pitch_classes_used}
        extra = [_NAMES[pc] for pc in sorted(used - allowed)]  # 按音高顺序列出
        checks.append(
            Check(
                attribute="pitch_classes",
                expected=",".join(expect.pitch_classes),
                actual="ok" if not extra else "also " + ",".join(extra),
                passed=not extra,
            )
        )
    return checks
