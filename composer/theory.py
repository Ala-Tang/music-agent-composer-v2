"""乐理工具与确定性校验。

这一层不调用大模型：音高和调性的解析用 music21，和弦符号用一个小的自写解析器
（music21 对 "Bb" 这类写法的处理不够稳定）。Agent 生成的旋律必须通过
validate() 的规则才算合格，没通过的问题会原样交给修订节点。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from music21 import key as m21key
from music21 import pitch as m21pitch

from composer.schemas import Arrangement, CompositionPlan, Issue, Melody, ValidationReport


class TheoryError(ValueError):
    """音高、调性、和弦或拍号无法解析。"""


ALLOWED_TIME_SIGNATURES = ("4/4", "3/4", "2/4", "6/8")
ALLOWED_DURATIONS = (0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0)

# 可演奏音域，MIDI 编号（60 = C4）。小提琴最低是空弦 G3。
INSTRUMENT_RANGES: dict[str, tuple[int, int]] = {
    "violin": (55, 100),
    "flute": (60, 96),
    "piano": (21, 108),
    "voice": (57, 81),
}

MAX_LEAP = 12  # 相邻两音最大跳进：一个八度
MIN_IN_KEY_RATIO = 0.85  # 调内音占比下限
MIN_DOWNBEAT_CHORD_RATIO = 0.6  # 小节首音落在和弦音上的比例下限
MAX_REST_RATIO = 0.5

_EPS = 1e-6
_LETTER_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_PITCH_RE = re.compile(r"^([A-Ga-g])(##|#|bb|b)?(-?\d)$")
_KEY_RE = re.compile(r"^\s*([A-Ga-g])(#|b)?\s+(major|minor)\s*$", re.IGNORECASE)
_CHORD_RE = re.compile(r"^([A-G])(#|b)?(.*)$")

# 和弦性质 -> 相对根音的半音数
CHORD_QUALITIES: dict[str, tuple[int, ...]] = {
    "": (0, 4, 7),
    "maj": (0, 4, 7),
    "M": (0, 4, 7),
    "m": (0, 3, 7),
    "min": (0, 3, 7),
    "dim": (0, 3, 6),
    "aug": (0, 4, 8),
    "+": (0, 4, 8),
    "sus2": (0, 2, 7),
    "sus4": (0, 5, 7),
    "sus": (0, 5, 7),
    "6": (0, 4, 7, 9),
    "m6": (0, 3, 7, 9),
    "7": (0, 4, 7, 10),
    "maj7": (0, 4, 7, 11),
    "M7": (0, 4, 7, 11),
    "m7": (0, 3, 7, 10),
    "min7": (0, 3, 7, 10),
    "dim7": (0, 3, 6, 9),
    "m7b5": (0, 3, 6, 10),
    "9": (0, 4, 7, 10, 14),
    "add9": (0, 4, 7, 14),
}


@dataclass(frozen=True)
class ParsedChord:
    symbol: str
    root_pc: int
    intervals: tuple[int, ...]

    @property
    def pitch_classes(self) -> frozenset[int]:
        return frozenset((self.root_pc + i) % 12 for i in self.intervals)


# ---------- 解析 ----------


def is_rest(pitch_name: str) -> bool:
    return pitch_name.strip().lower() in ("rest", "r")


def parse_pitch(name: str) -> m21pitch.Pitch:
    """把 "C4"、"F#5"、"Bb3" 解析成 music21 的 Pitch。"""
    match = _PITCH_RE.match(name.strip())
    if not match:
        raise TheoryError(f"cannot parse pitch {name!r}")
    letter, accidental, octave = match.groups()
    accidental = (accidental or "").replace("b", "-")  # music21 用 "-" 表示降号
    return m21pitch.Pitch(f"{letter.upper()}{accidental}{octave}")


def midi_to_name(midi: int) -> str:
    """MIDI 编号 -> "C4" / "Bb3" 这样的音名。"""
    return m21pitch.Pitch(midi=midi).nameWithOctave.replace("-", "b")


def parse_key(text: str) -> m21key.Key:
    match = _KEY_RE.match(text)
    if not match:
        raise TheoryError(f"cannot parse key {text!r}")
    letter, accidental, mode = match.groups()
    tonic = letter.upper() + {"#": "#", "b": "-", None: ""}[accidental]
    return m21key.Key(tonic, mode.lower())


def scale_pitch_classes(key: m21key.Key) -> frozenset[int]:
    """调内允许的音级。小调额外允许升六级和升七级（旋律小调、和声小调）。"""
    pcs = {p.pitchClass for p in key.pitches}
    if key.mode == "minor":
        tonic = key.tonic.pitchClass
        pcs |= {(tonic + 9) % 12, (tonic + 11) % 12}
    return frozenset(pcs)


def tonic_triad(key: m21key.Key) -> frozenset[int]:
    tonic = key.tonic.pitchClass
    third = 3 if key.mode == "minor" else 4
    return frozenset({tonic, (tonic + third) % 12, (tonic + 7) % 12})


def tonic_chord_symbol(key: m21key.Key) -> str:
    name = key.tonic.name.replace("-", "b")
    return name + ("m" if key.mode == "minor" else "")


def parse_chord(symbol: str) -> ParsedChord:
    """解析 "C"、"Am"、"G7"、"F#dim"、"C/E" 这类和弦符号。"""
    text = symbol.strip().split("/")[0]  # 转位和弦只看斜杠前面
    match = _CHORD_RE.match(text)
    if not match:
        raise TheoryError(f"cannot parse chord {symbol!r}")
    letter, accidental, quality = match.groups()
    if quality not in CHORD_QUALITIES:
        raise TheoryError(f"unknown chord quality in {symbol!r}")
    root_pc = (_LETTER_PC[letter] + {"#": 1, "b": -1, None: 0}[accidental]) % 12
    return ParsedChord(symbol=symbol, root_pc=root_pc, intervals=CHORD_QUALITIES[quality])


def bar_length(time_signature: str) -> float:
    """一小节有多少个四分音符的长度。"""
    if time_signature not in ALLOWED_TIME_SIGNATURES:
        raise TheoryError(f"unsupported time signature {time_signature!r}")
    numerator, denominator = (int(x) for x in time_signature.split("/"))
    return numerator * 4 / denominator


def is_allowed_duration(duration: float) -> bool:
    return any(abs(duration - d) < _EPS for d in ALLOWED_DURATIONS)


# ---------- 校验 ----------


def validate(
    plan: CompositionPlan,
    melody: Melody,
    arrangement: Arrangement,
    instrument: str = "violin",
) -> ValidationReport:
    """用确定性规则检查旋律。error 会触发修订，warning 只作提示。"""
    issues: list[Issue] = []

    def add(rule: str, severity: str, message: str, bar: int | None = None) -> None:
        issues.append(Issue(rule=rule, severity=severity, bar=bar, message=message))

    try:
        key = parse_key(plan.key)
        length = bar_length(plan.time_signature)
    except TheoryError as exc:
        add("plan_invalid", "error", str(exc))
        return ValidationReport(passed=False, issues=issues, metrics={})

    scale_pcs = scale_pitch_classes(key)
    tonic_pc = key.tonic.pitchClass
    triad = tonic_triad(key)
    low, high = INSTRUMENT_RANGES[instrument]

    # --- 和弦 ---
    chords: list[ParsedChord | None] = []
    for index, symbol in enumerate(arrangement.chords, start=1):
        try:
            chords.append(parse_chord(symbol))
        except TheoryError as exc:
            chords.append(None)
            add("chord_parse", "error", str(exc), index)
    if len(arrangement.chords) != plan.bars:
        add(
            "chord_count",
            "error",
            f"expected {plan.bars} chords (one per bar), got {len(arrangement.chords)}",
        )

    # --- 小节数 ---
    if len(melody.bars) != plan.bars:
        add("bar_count", "error", f"expected {plan.bars} bars, got {len(melody.bars)}")

    # --- 逐小节检查 ---
    pitched: list[tuple[int, int, int]] = []  # (小节号, MIDI, 音级)
    downbeats: list[tuple[int, int]] = []  # (小节号, 音级)
    in_key_count = 0
    total_duration = 0.0
    rest_duration = 0.0

    for bar_no, bar in enumerate(melody.bars, start=1):
        if not bar.notes:
            add("empty_bar", "error", "bar has no notes or rests", bar_no)
            continue
        bar_sum = 0.0
        out_of_key: list[str] = []
        for index, note in enumerate(bar.notes):
            if not is_allowed_duration(note.duration):
                add(
                    "invalid_duration",
                    "error",
                    f"duration {note.duration} is not one of {list(ALLOWED_DURATIONS)}",
                    bar_no,
                )
            bar_sum += note.duration
            total_duration += note.duration
            if is_rest(note.pitch):
                rest_duration += note.duration
                continue
            try:
                parsed = parse_pitch(note.pitch)
            except TheoryError as exc:
                add("pitch_parse", "error", str(exc), bar_no)
                continue
            midi, pc = parsed.midi, parsed.pitchClass
            if not low <= midi <= high:
                add(
                    "out_of_range",
                    "error",
                    f"{note.pitch} is outside the {instrument} range "
                    f"{midi_to_name(low)}-{midi_to_name(high)}",
                    bar_no,
                )
            if pc in scale_pcs:
                in_key_count += 1
            else:
                out_of_key.append(note.pitch)
            pitched.append((bar_no, midi, pc))
            if index == 0:
                downbeats.append((bar_no, pc))
        if abs(bar_sum - length) > _EPS:
            add(
                "bar_duration",
                "error",
                f"durations add up to {bar_sum:g} quarter notes, expected {length:g}",
                bar_no,
            )
        if out_of_key:
            add("out_of_key", "warning", f"notes outside {plan.key}: {', '.join(out_of_key)}", bar_no)

    if not pitched:
        add("no_notes", "error", "the melody contains no pitched notes")
        return ValidationReport(passed=False, issues=issues, metrics={"note_count": 0.0})

    # --- 调内音占比 ---
    in_key_ratio = in_key_count / len(pitched)
    if in_key_ratio < MIN_IN_KEY_RATIO:
        add(
            "too_chromatic",
            "error",
            f"only {in_key_ratio:.0%} of the notes are in {plan.key}; need {MIN_IN_KEY_RATIO:.0%}",
        )

    # --- 大跳 ---
    max_leap = 0
    for (_, previous, _), (bar_no, current, _) in zip(pitched, pitched[1:]):
        leap = abs(current - previous)
        max_leap = max(max_leap, leap)
        if leap > MAX_LEAP:
            add(
                "leap_too_large",
                "error",
                f"leap of {leap} semitones from {midi_to_name(previous)} to "
                f"{midi_to_name(current)} exceeds an octave",
                bar_no,
            )

    # --- 小节首音与和弦的关系 ---
    checked = hits = 0
    for bar_no, pc in downbeats:
        chord = chords[bar_no - 1] if bar_no - 1 < len(chords) else None
        if chord is None:
            continue
        checked += 1
        if pc in chord.pitch_classes:
            hits += 1
        else:
            add(
                "non_chord_downbeat",
                "warning",
                f"first note is not a tone of the bar's chord {chord.symbol}",
                bar_no,
            )
    downbeat_ratio = hits / checked if checked else 1.0
    if checked and downbeat_ratio < MIN_DOWNBEAT_CHORD_RATIO:
        add(
            "weak_harmony",
            "error",
            f"only {downbeat_ratio:.0%} of bars start on a chord tone; "
            f"need {MIN_DOWNBEAT_CHORD_RATIO:.0%}",
        )

    # --- 终止 ---
    last_bar, last_midi, last_pc = pitched[-1]
    if last_pc == tonic_pc:
        pass
    elif last_pc in triad:
        add(
            "cadence_weak",
            "warning",
            f"last note {midi_to_name(last_midi)} is in the tonic triad but is not the tonic",
            last_bar,
        )
    else:
        add(
            "no_cadence",
            "error",
            f"last note {midi_to_name(last_midi)} does not resolve to the tonic of {plan.key}",
            last_bar,
        )
    if chords and chords[-1] is not None and chords[-1].root_pc != tonic_pc:
        add("final_chord", "warning", "the last chord is not the tonic chord", len(chords))

    # --- 休止过多 ---
    rest_ratio = rest_duration / total_duration if total_duration else 0.0
    if rest_ratio > MAX_REST_RATIO:
        add("too_many_rests", "warning", f"{rest_ratio:.0%} of the piece is rests")

    midis = [m for _, m, _ in pitched]
    metrics = {
        "note_count": float(len(pitched)),
        "in_key_ratio": round(in_key_ratio, 4),
        "downbeat_chord_tone_ratio": round(downbeat_ratio, 4),
        "max_leap_semitones": float(max_leap),
        "pitch_range_semitones": float(max(midis) - min(midis)),
        "rest_ratio": round(rest_ratio, 4),
    }
    passed = not any(issue.severity == "error" for issue in issues)
    return ValidationReport(passed=passed, issues=issues, metrics=metrics)
