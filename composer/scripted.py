"""离线规则后端：不调用大模型，按确定性规则完成规划、作曲、编配和修订。

它有两个用途：没有 API key 时也能跑通整条工作流；测试需要可重复的结果。
它实现的是和 ClaudeBackend 相同的 generate 接口，所以工作流不需要为它改任何代码。

inject_flaws=True 时，第一版旋律会故意带上三处错误（时值超出、音域越界、
结尾不落主音），用来演示和测试“校验 -> 修订 -> 再校验”这个循环。
"""

from __future__ import annotations

import random
from typing import Any, TypeVar

from music21 import key as m21key
from pydantic import BaseModel

from composer import theory
from composer.llm import LLMError
from composer.schemas import (
    Arrangement,
    Bar,
    ComposeRequest,
    CompositionPlan,
    Melody,
    Note,
    Revision,
    Section,
    ValidationReport,
)

T = TypeVar("T", bound=BaseModel)

# 每种拍号下可选的节奏型，每个都正好填满一小节（单位：四分音符）
_RHYTHMS: dict[str, list[list[float]]] = {
    "4/4": [
        [1, 1, 1, 1],
        [2, 1, 1],
        [1, 1, 2],
        [1, 0.5, 0.5, 1, 1],
        [0.5, 0.5, 1, 2],
        [1.5, 0.5, 1, 1],
        [2, 2],
    ],
    "3/4": [[1, 1, 1], [2, 1], [1, 0.5, 0.5, 1], [1.5, 0.5, 1], [1, 2]],
    "2/4": [[1, 1], [0.5, 0.5, 1], [1, 0.5, 0.5], [2]],
    "6/8": [
        [1.5, 1.5],
        [1, 0.5, 1, 0.5],
        [0.5, 0.5, 0.5, 1.5],
        [1.5, 0.5, 0.5, 0.5],
        [0.5, 0.5, 0.5, 0.5, 0.5, 0.5],
        [3],
    ],
}

# 写旋律时使用的舒适音区，比可演奏音域窄
_COMFORT: dict[str, tuple[int, int]] = {
    "violin": (60, 88),
    "flute": (65, 91),
    "piano": (55, 84),
    "voice": (60, 77),
}

_MAJOR_QUALITY = {1: "", 2: "m", 3: "m", 4: "", 5: "", 6: "m", 7: "dim"}
_MINOR_QUALITY = {1: "m", 2: "dim", 3: "", 4: "m", 5: "m", 6: "", 7: ""}

_MINOR_WORDS = ("minor", "sad", "melanch", "dark", "nostalg", "小调", "忧", "悲", "伤感")
_WALTZ_WORDS = ("waltz", "圆舞曲", "华尔兹")
_SLOW_WORDS = ("calm", "slow", "gentle", "lullaby", "peace", "安静", "舒缓", "摇篮", "宁静")
_FAST_WORDS = ("fast", "lively", "dance", "energetic", "joy", "欢快", "活泼", "轻快")


def _degree_chord(key: m21key.Key, degree: int, dominant_major: bool = False) -> str:
    """调内第 degree 级上的三和弦符号。小调的属和弦可以改用大三和弦以形成终止。"""
    name = key.pitchFromDegree(degree).name.replace("-", "b")
    quality = (_MINOR_QUALITY if key.mode == "minor" else _MAJOR_QUALITY)[degree]
    if key.mode == "minor" and degree == 5 and dominant_major:
        quality = ""
    return name + quality


def _progression(key: m21key.Key, bars: int) -> list[str]:
    cycle = [1, 6, 3, 7] if key.mode == "minor" else [1, 6, 4, 5]
    degrees = [cycle[i % 4] for i in range(bars)]
    degrees[-1] = 1
    if bars >= 2:
        degrees[-2] = 5
    return [
        _degree_chord(key, degree, dominant_major=(index == bars - 2))
        for index, degree in enumerate(degrees)
    ]


def _nearest(candidates: list[int], target: int) -> int:
    return min(candidates, key=lambda m: (abs(m - target), m))


def _decompose(length: float) -> list[float]:
    """把一段时长拆成若干个允许的时值（贪心，从大到小）。"""
    parts: list[float] = []
    remaining = length
    for duration in sorted(theory.ALLOWED_DURATIONS, reverse=True):
        while remaining >= duration - 1e-9:
            parts.append(duration)
            remaining -= duration
    return parts


class ScriptedBackend:
    name = "scripted"

    def __init__(self, seed: int = 0, inject_flaws: bool = False) -> None:
        self.seed = seed
        self.inject_flaws = inject_flaws

    def generate(
        self,
        *,
        task: str,
        schema: type[T],
        system: str,
        user: str,
        context: dict[str, Any],
    ) -> T:
        handlers = {
            "plan": self._plan,
            "melody": self._melody,
            "arrange": self._arrange,
            "revise": self._revise,
        }
        if task not in handlers:
            raise LLMError(f"scripted backend has no handler for task '{task}'")
        result = handlers[task](context)
        if not isinstance(result, schema):
            raise LLMError(f"scripted backend returned {type(result).__name__} for '{task}'")
        return result

    # ---------- 规划 ----------

    def _plan(self, context: dict[str, Any]) -> CompositionPlan:
        request: ComposeRequest = context["request"]
        text = request.prompt.lower()
        minor = any(word in text for word in _MINOR_WORDS)
        key_text = request.key or ("A minor" if minor else "D major")
        key = theory.parse_key(key_text)
        time_signature = request.time_signature or (
            "3/4" if any(word in text for word in _WALTZ_WORDS) else "4/4"
        )
        if request.tempo_bpm:
            tempo, mood = request.tempo_bpm, "as requested"
        elif any(word in text for word in _SLOW_WORDS):
            tempo, mood = 72, "calm"
        elif any(word in text for word in _FAST_WORDS):
            tempo, mood = 132, "lively"
        else:
            tempo, mood = 96, "moderate"
        bars = request.bars or 8
        if bars >= 4:
            sections = [Section(name="A", bars=bars // 2), Section(name="B", bars=bars - bars // 2)]
        else:
            sections = [Section(name="A", bars=bars)]
        return CompositionPlan(
            title=f"Sketch in {key_text}",
            key=key_text,
            time_signature=time_signature,
            tempo_bpm=tempo,
            bars=bars,
            mood=mood,
            sections=sections,
            chord_progression=_progression(key, bars),
        )

    # ---------- 旋律 ----------

    def _melody(self, context: dict[str, Any]) -> Melody:
        plan: CompositionPlan = context["plan"]
        request: ComposeRequest = context["request"]
        rng = random.Random(self.seed * 1_000_003 + request.seed)
        key = theory.parse_key(plan.key)
        length = theory.bar_length(plan.time_signature)
        low, high = _COMFORT[request.instrument]
        natural = {p.pitchClass for p in key.pitches}
        scale = [m for m in range(low, high + 1) if m % 12 in natural]
        tonics = [m for m in scale if m % 12 == key.tonic.pitchClass]
        previous = _nearest(tonics, (low + high) // 2)

        bars: list[Bar] = []
        for index in range(plan.bars):
            chord = theory.parse_chord(plan.chord_progression[index])
            chord_tones = [m for m in range(low, high + 1) if m % 12 in chord.pitch_classes]
            is_last = index == plan.bars - 1
            rhythm = [length] if is_last else rng.choice(_RHYTHMS[plan.time_signature])
            notes: list[Note] = []
            for position, duration in enumerate(rhythm):
                if is_last:
                    midi = _nearest(tonics, previous)  # 结尾落主音
                elif position == 0:
                    midi = _nearest(chord_tones, previous)  # 小节首音落和弦音
                else:
                    here = scale.index(_nearest(scale, previous))
                    step = rng.choice([-2, -1, -1, 1, 1, 2])  # 以级进为主
                    midi = scale[max(0, min(len(scale) - 1, here + step))]
                notes.append(Note(pitch=theory.midi_to_name(midi), duration=float(duration)))
                previous = midi
            bars.append(Bar(notes=notes))

        if self.inject_flaws:
            self._inject_flaws(bars, request.instrument)
        return Melody(bars=bars)

    @staticmethod
    def _inject_flaws(bars: list[Bar], instrument: str) -> None:
        # 1) 第 2 小节多一个四分音符 -> bar_duration
        if len(bars) >= 2:
            bars[1].notes.append(Note(pitch=bars[1].notes[-1].pitch, duration=1.0))
        # 2) 第 1 小节有一个音掉到音域下方 -> out_of_range，同时造成大跳
        target = bars[0].notes[min(1, len(bars[0].notes) - 1)]
        target.pitch = theory.midi_to_name(theory.INSTRUMENT_RANGES[instrument][0] - 7)
        # 3) 结尾音上移大二度，不再落在主和弦上 -> no_cadence
        last = bars[-1].notes[-1]
        last.pitch = theory.midi_to_name(theory.parse_pitch(last.pitch).midi + 2)

    # ---------- 编配 ----------

    def _arrange(self, context: dict[str, Any]) -> Arrangement:
        plan: CompositionPlan = context["plan"]
        if plan.time_signature in ("3/4", "6/8"):
            pattern = "bass_and_chord"
        elif plan.tempo_bpm <= 80:
            pattern = "arpeggio"
        else:
            pattern = "block"
        return Arrangement(pattern=pattern, chords=list(plan.chord_progression))

    # ---------- 修订 ----------

    def _revise(self, context: dict[str, Any]) -> Revision:
        melody, changes = repair(
            plan=context["plan"],
            melody=context["melody"],
            arrangement=context["arrangement"],
            instrument=context["request"].instrument,
            report=context["report"],
        )
        return Revision(melody=melody, change_notes="; ".join(changes) or "no changes needed")


def repair(
    plan: CompositionPlan,
    melody: Melody,
    arrangement: Arrangement,
    instrument: str,
    report: ValidationReport,
) -> tuple[Melody, list[str]]:
    """按规则修掉校验报告里的 error。返回修好的旋律和改动说明。"""
    key = theory.parse_key(plan.key)
    length = theory.bar_length(plan.time_signature)
    low, high = theory.INSTRUMENT_RANGES[instrument]
    allowed_pcs = theory.scale_pitch_classes(key)
    tonic_pc = key.tonic.pitchClass
    failed = {issue.rule for issue in report.errors}
    changes: list[str] = []

    # 先转成 (MIDI 或 None, 时值) 的内部表示；解析不了的音高当作休止
    bars: list[list[tuple[int | None, float]]] = []
    for bar in melody.bars:
        converted: list[tuple[int | None, float]] = []
        for note in bar.notes:
            duration = note.duration
            if not theory.is_allowed_duration(duration):
                duration = min(theory.ALLOWED_DURATIONS, key=lambda d: abs(d - note.duration))
            if theory.is_rest(note.pitch):
                converted.append((None, duration))
                continue
            try:
                converted.append((theory.parse_pitch(note.pitch).midi, duration))
            except theory.TheoryError:
                converted.append((None, duration))
        bars.append(converted)

    # 1) 小节数
    if len(bars) != plan.bars:
        changes.append(f"adjusted bar count from {len(bars)} to {plan.bars}")
        bars = bars[: plan.bars] + [[] for _ in range(plan.bars - len(bars))]

    # 2) 每小节时值：多了截掉，少了用休止补齐
    for index, bar in enumerate(bars):
        fitted: list[tuple[int | None, float]] = []
        used = 0.0
        for midi, duration in bar:
            remaining = length - used
            if remaining <= 1e-9:
                break
            if duration <= remaining + 1e-9:
                fitted.append((midi, duration))
                used += duration
            else:
                parts = _decompose(remaining)
                fitted.append((midi, parts[0]))
                fitted.extend((None, part) for part in parts[1:])
                used = length
        if length - used > 1e-9:
            fitted.extend((None, part) for part in _decompose(length - used))
        if fitted != bar:
            changes.append(f"bar {index + 1}: fixed durations to fill {length:g} quarter notes")
        bars[index] = fitted

    def each_pitched():
        for b, bar in enumerate(bars):
            for n, (midi, _) in enumerate(bar):
                if midi is not None:
                    yield b, n, midi

    def set_pitch(b: int, n: int, midi: int) -> None:
        bars[b][n] = (midi, bars[b][n][1])

    # 3) 音域：按八度移回可演奏范围
    for b, n, midi in list(each_pitched()):
        shifted = midi
        while shifted < low:
            shifted += 12
        while shifted > high:
            shifted -= 12
        if shifted != midi:
            set_pitch(b, n, shifted)
            changes.append(f"bar {b + 1}: moved {theory.midi_to_name(midi)} into range")

    in_range = list(range(low, high + 1))

    # 4) 调外音太多时，把调外音就近吸附到调内
    if "too_chromatic" in failed:
        scale_tones = [m for m in in_range if m % 12 in allowed_pcs]
        for b, n, midi in list(each_pitched()):
            if midi % 12 not in allowed_pcs:
                set_pitch(b, n, _nearest(scale_tones, midi))
        changes.append("snapped out-of-key notes to the scale")

    # 5) 和声关系太弱时，把每小节首音吸附到和弦音
    if "weak_harmony" in failed:
        for b, bar in enumerate(bars):
            if not bar or bar[0][0] is None or b >= len(arrangement.chords):
                continue
            try:
                chord = theory.parse_chord(arrangement.chords[b])
            except theory.TheoryError:
                continue
            tones = [m for m in in_range if m % 12 in chord.pitch_classes]
            set_pitch(b, 0, _nearest(tones, bar[0][0]))
        changes.append("moved bar-opening notes onto chord tones")

    # 6) 终止：最后一个有音高的音落到主音
    tonics = [m for m in in_range if m % 12 == tonic_pc]
    pitched = list(each_pitched())
    if pitched:
        b, n, midi = pitched[-1]
        if midi % 12 != tonic_pc:
            set_pitch(b, n, _nearest(tonics, midi))
            changes.append("resolved the last note to the tonic")
    else:
        bars[-1] = [(_nearest(tonics, (low + high) // 2), part) for part in _decompose(length)]
        changes.append("added a tonic note to the last bar")

    # 7) 大跳：按八度向前一个音靠拢（音级不变，所以不会破坏前面的修正）
    previous: int | None = None
    for b, n, midi in list(each_pitched()):
        shifted = midi
        if previous is not None:
            while shifted - previous > theory.MAX_LEAP:
                shifted -= 12
            while previous - shifted > theory.MAX_LEAP:
                shifted += 12
            if shifted != midi:
                set_pitch(b, n, shifted)
                changes.append(f"bar {b + 1}: reduced a leap larger than an octave")
        previous = shifted

    repaired = Melody(
        bars=[
            Bar(
                notes=[
                    Note(pitch="rest" if midi is None else theory.midi_to_name(midi), duration=dur)
                    for midi, dur in bar
                ]
            )
            for bar in bars
        ]
    )
    return repaired, changes
