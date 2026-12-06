"""music21 自带的真实民歌，转成本项目的旋律格式。

两个用处：
- 验证大模型评审：拿真实曲子当“好的原版”，人为破坏后看评审能不能挑出原版（composer/judge.py）；
- 参考曲检索：作曲前找一两首拍号、调式相近的真曲子给模型参考（composer/memory.py）。

来源是 music21 安装包里的 Essen 民歌集和 O'Neill 爱尔兰曲集（ABC 记谱），不需要联网。
只保留能放进本项目格式的曲子：拍号是 4/4、3/4、2/4、6/8 之一，时值都在允许列表里，
从第一个完整小节起至少有 8 个完整小节（弱起小节跳过，连音符、连线的小节不要）。
每小节配一个和弦：在调内的大三、小三和弦里，选和这一小节的音重合最多的（强拍的音加倍算）。

结果缓存在 data/folk_tunes.json，第一次生成要解析几十个文件，之后直接读缓存。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from pydantic import BaseModel

from composer import theory
from composer.schemas import Arrangement, Bar, CompositionPlan, Melody, Note, Section

CACHE = Path("data/folk_tunes.json")
BARS = 8
SOURCES = ("essenFolksong", "oneills1850")


class Tune(BaseModel):
    id: str
    title: str
    source: str
    key: str
    time_signature: str
    chords: list[str]
    melody: Melody

    def plan(self) -> CompositionPlan:
        return CompositionPlan(
            title=self.title,
            key=self.key,
            time_signature=self.time_signature,
            tempo_bpm=100,
            bars=len(self.melody.bars),
            mood="folk",
            sections=[Section(name="A", bars=len(self.melody.bars))],
            chord_progression=self.chords,
        )

    def arrangement(self) -> Arrangement:
        return Arrangement(pattern="block", chords=self.chords)


# 候选和弦按优先级排：打平时先选主、下属、属三个主要和弦
_ROMAN = [(0, ""), (5, ""), (7, ""), (9, "m"), (2, "m"), (4, "m")]  # 大调的 I IV V vi ii iii
_ROMAN_MINOR = [(0, "m"), (5, "m"), (7, ""), (8, ""), (3, ""), (10, "")]  # 小调的 i iv V VI III VII
_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]


def choose_chords(melody: Melody, key_text: str) -> list[str]:
    key = theory.parse_key(key_text)
    tonic = key.tonic.pitchClass
    pool = _ROMAN if key.mode == "major" else _ROMAN_MINOR
    chords = []
    for bar in melody.bars:
        weights: dict[int, float] = {}
        for index, item in enumerate(bar.notes):
            if theory.is_rest(item.pitch):
                continue
            pc = theory.parse_pitch(item.pitch).pitchClass
            weights[pc] = weights.get(pc, 0.0) + item.duration * (2.0 if index == 0 else 1.0)
        best, best_score = None, -1.0
        for offset, quality in pool:
            root = (tonic + offset) % 12
            symbol = _NAMES[root] + quality
            tones = theory.parse_chord(symbol).pitch_classes
            score = sum(w for pc, w in weights.items() if pc in tones)
            if score > best_score:
                best, best_score = symbol, score
        chords.append(best or _NAMES[tonic] + ("" if key.mode == "major" else "m"))
    return chords


def _convert(score, source: str, number: int) -> Optional[Tune]:
    from music21 import note as m21note

    parts = score.parts if score.parts else [score]
    part = parts[0]
    measures = list(part.getElementsByClass("Measure"))
    if not measures:
        return None
    ts = part.recurse().getElementsByClass("TimeSignature").first()
    if ts is None or ts.ratioString not in theory.ALLOWED_TIME_SIGNATURES:
        return None
    length = theory.bar_length(ts.ratioString)

    bars: list[Bar] = []
    for measure in measures:
        notes: list[Note] = []
        total = 0.0
        ok = True
        for element in measure.notesAndRests:
            duration = float(element.duration.quarterLength)
            if element.duration.tuplets or (element.tie is not None) or not theory.is_allowed_duration(duration):
                ok = False
                break
            if isinstance(element, m21note.Rest):
                notes.append(Note(pitch="rest", duration=duration))
            elif isinstance(element, m21note.Note):
                notes.append(Note(pitch=element.pitch.nameWithOctave.replace("-", "b"), duration=duration))
            else:  # 和弦之类，不是单旋律
                ok = False
                break
            total += duration
        complete = ok and notes and abs(total - length) < 1e-6
        if not complete:
            if bars:  # 已经开始收集了，遇到不完整的小节就停
                break
            continue  # 弱起小节或开头不合格的小节，跳过
        bars.append(Bar(notes=notes))
        if len(bars) == BARS:
            break
    if len(bars) < BARS:
        return None

    melody = Melody(bars=bars)
    try:
        for bar in melody.bars:
            for item in bar.notes:
                if not theory.is_rest(item.pitch):
                    theory.parse_pitch(item.pitch)
        analysed = score.analyze("key")
        key_text = f"{analysed.tonic.name.replace('-', 'b')} {analysed.mode}"
        theory.parse_key(key_text)
    except (theory.TheoryError, Exception):  # noqa: BLE001 - 解析失败的曲子直接跳过
        return None
    title = (score.metadata.title if score.metadata and score.metadata.title else f"{source} {number}").strip()
    return Tune(
        id=f"{source}-{number}",
        title=title,
        source=source,
        key=key_text,
        time_signature=ts.ratioString,
        chords=choose_chords(melody, key_text),
        melody=melody,
    )


def build(limit_per_source: int = 200) -> list[Tune]:
    import music21
    from music21 import converter

    root = Path(os.path.dirname(music21.__file__)) / "corpus"
    tunes: list[Tune] = []
    for source in SOURCES:
        count = 0
        for path in sorted((root / source).glob("*.abc")):
            try:
                opus = converter.parse(str(path))
            except Exception:  # noqa: BLE001
                continue
            scores = opus.scores if hasattr(opus, "scores") else [opus]
            for index, score in enumerate(scores):
                tune = _convert(score, source, len(tunes))
                if tune is not None:
                    tunes.append(tune)
                    count += 1
                if count >= limit_per_source:
                    break
            if count >= limit_per_source:
                break
    return tunes


def load(path: Path = CACHE, rebuild: bool = False) -> list[Tune]:
    if path.exists() and not rebuild:
        return [Tune.model_validate(item) for item in json.loads(path.read_text(encoding="utf-8"))]
    tunes = build()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps([t.model_dump() for t in tunes], ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return tunes


if __name__ == "__main__":
    tunes = load(rebuild=True)
    from collections import Counter

    print(len(tunes), "tunes")
    print(Counter(t.source for t in tunes), Counter(t.time_signature for t in tunes))
    print(Counter(theory.parse_key(t.key).mode for t in tunes))
