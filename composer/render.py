"""把规划、旋律和编配渲染成 music21 的乐谱，并写出 MIDI 和 MusicXML。

旋律声部直接来自 Melody；伴奏声部由代码按 Arrangement.pattern 把每小节的
和弦展开成具体的音，大模型只负责选织体和和弦，不负责写伴奏的每一个音。
"""

from __future__ import annotations

import threading
from pathlib import Path

from music21 import chord as m21chord
from music21 import instrument as m21instrument
from music21 import clef, metadata, meter, note, stream, tempo

from composer import theory
from composer.schemas import Arrangement, CompositionPlan, Melody

_INSTRUMENTS = {
    "violin": m21instrument.Violin,
    "flute": m21instrument.Flute,
    "piano": m21instrument.Piano,
    "voice": m21instrument.Soprano,
}

_CHORD_BASE = 48  # 和弦根音放在 C3 起的八度
_BASS_BASE = 36  # 低音放在 C2 起的八度

# music21 的导出不保证线程安全。HTTP 服务和并发评测都会从多个线程调用 write_files，
# 所以写文件这一步串行执行；它比大模型调用快得多，不影响吞吐。
_WRITE_LOCK = threading.Lock()


def _melody_part(plan: CompositionPlan, melody: Melody, instrument: str) -> stream.Part:
    part = stream.Part(id="melody")
    part.insert(0, _INSTRUMENTS[instrument]())
    key = theory.parse_key(plan.key)
    for number, bar in enumerate(melody.bars, start=1):
        measure = stream.Measure(number=number)
        if number == 1:
            measure.timeSignature = meter.TimeSignature(plan.time_signature)
            measure.keySignature = key
            measure.insert(0, tempo.MetronomeMark(number=plan.tempo_bpm))
        for item in bar.notes:
            if theory.is_rest(item.pitch):
                measure.append(note.Rest(quarterLength=item.duration))
                continue
            try:
                pitch = theory.parse_pitch(item.pitch)
            except theory.TheoryError:
                # 校验没通过但修订次数用完时可能走到这里：写成休止，保证文件仍可生成
                measure.append(note.Rest(quarterLength=item.duration))
                continue
            measure.append(note.Note(pitch, quarterLength=item.duration))
        part.append(measure)
    return part


def _accompaniment_bar(symbol: str, pattern: str, length: float, time_signature: str) -> list:
    try:
        parsed = theory.parse_chord(symbol)
    except theory.TheoryError:
        return [note.Rest(quarterLength=length)]
    voicing = [_CHORD_BASE + parsed.root_pc + interval for interval in parsed.intervals]

    if pattern == "arpeggio":
        order = [0, 1, 2, 1]
        count = int(round(length / 0.5))
        return [
            note.Note(voicing[order[i % 4] % len(voicing)], quarterLength=0.5) for i in range(count)
        ]

    if pattern == "bass_and_chord":
        beat = 1.5 if time_signature == "6/8" else 1.0
        beats = int(round(length / beat))
        events: list = [note.Note(_BASS_BASE + parsed.root_pc, quarterLength=beat)]
        events.extend(m21chord.Chord(voicing, quarterLength=beat) for _ in range(beats - 1))
        return events

    return [m21chord.Chord(voicing, quarterLength=length)]  # block


def _accompaniment_part(plan: CompositionPlan, arrangement: Arrangement) -> stream.Part:
    part = stream.Part(id="accompaniment")
    part.insert(0, m21instrument.Piano())
    length = theory.bar_length(plan.time_signature)
    key = theory.parse_key(plan.key)
    for number, symbol in enumerate(arrangement.chords, start=1):
        measure = stream.Measure(number=number)
        if number == 1:
            # 伴奏在 C2–C4 一带，用低音谱号，五线谱上才不会挂一串加线
            measure.insert(0, clef.BassClef())
            measure.timeSignature = meter.TimeSignature(plan.time_signature)
            measure.keySignature = key
        for event in _accompaniment_bar(symbol, arrangement.pattern, length, plan.time_signature):
            measure.append(event)
        part.append(measure)
    return part


def build_score(
    plan: CompositionPlan, melody: Melody, arrangement: Arrangement, instrument: str
) -> stream.Score:
    score = stream.Score()
    score.insert(0, metadata.Metadata())
    score.metadata.title = plan.title
    score.metadata.composer = "Music Agent Composer"
    score.insert(0, _melody_part(plan, melody, instrument))
    score.insert(0, _accompaniment_part(plan, arrangement))
    return score


def write_files(
    plan: CompositionPlan,
    melody: Melody,
    arrangement: Arrangement,
    instrument: str,
    output_dir: Path,
    stem: str,
) -> dict[str, str]:
    """写出 <stem>.mid 和 <stem>.musicxml，返回 {"midi": 文件名, "musicxml": 文件名}。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    midi_name, xml_name = f"{stem}.mid", f"{stem}.musicxml"
    with _WRITE_LOCK:
        score = build_score(plan, melody, arrangement, instrument)
        score.write("midi", fp=str(output_dir / midi_name))
        score.write("musicxml", fp=str(output_dir / xml_name))
    return {"midi": midi_name, "musicxml": xml_name}
