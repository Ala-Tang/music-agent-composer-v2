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

    def __init__(self, seed: int = 0, inject_flaws: bool = False, agent_fumbles: bool = False) -> None:
        self.seed = seed
        self.inject_flaws = inject_flaws
        # 为 True 时，修订 Agent 第一次改小节会故意写错时值，用来测试“工具报错 -> 自己改正”。
        self.agent_fumbles = agent_fumbles

    # ---------- 曲式流水线 ----------

    def _form(self, context: dict[str, Any]):
        from composer.form import default_form

        return default_form(context["plan"].bars)

    def _section(self, context: dict[str, Any]) -> Melody:
        """写一段：变奏段复制参照段再改结尾；新段按这一段的和弦单独写。最后按要求的终止调整结尾音。"""
        plan, section, request = context["plan"], context["section"], context["request"]
        reference = context.get("reference")
        if reference is not None:
            melody = reference.model_copy(deep=True)
        else:
            sub = plan.model_copy(
                update={"bars": section.bars, "chord_progression": list(context["chords"]) or [theory.tonic_chord_symbol(theory.parse_key(plan.key))] * section.bars}
            )
            salt = sum(ord(c) for c in section.label)
            melody = self._melody({"plan": sub, "request": request.model_copy(update={"seed": request.seed + salt})})
        key = theory.parse_key(plan.key)
        tonic = key.tonic.pitchClass
        target_pc = tonic if section.cadence == "authentic" else (tonic + 7) % 12
        bars = [bar.model_copy(deep=True) for bar in melody.bars]
        for b in range(len(bars) - 1, -1, -1):
            notes = bars[b].notes
            for n in range(len(notes) - 1, -1, -1):
                if theory.is_rest(notes[n].pitch):
                    continue
                midi = theory.parse_pitch(notes[n].pitch).midi
                nearest = min((m for m in range(midi - 6, midi + 7) if m % 12 == target_pc), key=lambda m: abs(m - midi))
                notes[n] = Note(pitch=theory.midi_to_name(nearest), duration=notes[n].duration)
                return Melody(bars=bars)
        return Melody(bars=bars)

    def _single(self, context: dict[str, Any]):
        """一步写完：离线后端就是把三步按顺序做一遍。"""
        from composer.nodes import normalize_plan
        from composer.schemas import FullDraft

        request = context["request"]
        plan = normalize_plan(self._plan({"request": request}), request)
        melody = self._melody({"request": request, "plan": plan})
        arrangement = self._arrange({"request": request, "plan": plan, "melody": melody})
        return FullDraft(plan=plan, melody=melody, arrangement=arrangement)

    @staticmethod
    def _critic_turn(turn: int, workspace):
        """离线的结构评审：先看曲式报告，再按报告里的第一个问题提修改要求。"""
        import re

        from composer.agent import AgentTurn, ToolCall
        from composer.form import structure_report

        if turn == 1:
            name, tool_input = "form_report", {}
        else:
            report = structure_report(workspace.melody, workspace.plan, workspace.form)
            fixes = []
            for problem in report["problems"][:1]:
                match = re.search(r"bars (\d+)-(\d+)", problem)
                if match:
                    fixes.append({"bar_start": int(match.group(1)), "bar_end": int(match.group(2)), "instruction": problem})
            name = "submit_critique"
            tool_input = {"ok": not fixes, "summary": f"form score {report['score']}", "fixes": fixes}
        call = ToolCall(id=f"critic_{turn}", name=name, input=tool_input)
        return AgentTurn(tool_calls=[call], content=[{"type": "tool_use", "id": call.id, "name": name, "input": tool_input}])

    # ---------- 离线评审：只看规则能看到的东西，用来测评审流程本身 ----------

    @staticmethod
    def _quality(plan, melody, arrangement, instrument) -> float:
        """规则错误越少、用到的音越多、落在主音上，分越高。看不出小节顺序被打乱。"""
        report = theory.validate(plan, melody, arrangement, instrument)
        distinct = len({n.pitch for bar in melody.bars for n in bar.notes if not theory.is_rest(n.pitch)})
        return -10.0 * len(report.errors) - 2.0 * len(report.warnings) + min(distinct, 8)

    def _judge(self, context: dict[str, Any]):
        from composer.judge import DimensionScore, RubricScores

        quality = self._quality(context["plan"], context["melody"], context["arrangement"], context["instrument"])
        value = max(1, min(5, round(3 + quality / 4)))
        entry = DimensionScore(score=value, reason="offline heuristic")
        return RubricScores(structure=entry, harmony=entry, rhythm=entry, idiom=entry, form=entry, prompt_match=entry)

    def _compare(self, context: dict[str, Any]):
        from composer.judge import PairVerdict

        args = (context["plan"], context["arrangement"], context["instrument"])
        qa = self._quality(args[0], context["a"], args[1], args[2])
        qb = self._quality(args[0], context["b"], args[1], args[2])
        # 打平时选 A：故意留一个位置偏差，测试“调换顺序后是否一致”能把它查出来
        return PairVerdict(better="A" if qa >= qb else "B", reason=f"heuristic {qa:g} vs {qb:g}")

    # ---------- 修订 Agent 的离线策略 ----------

    def next_turn(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        workspace: Any,
    ) -> Any:
        """按固定套路出招：查错 -> 读出错的小节 -> 改 -> 再查 -> 交卷。

        和 Claude 走同一个 harness、同一套工具，只是“想下一步做什么”这件事
        由规则代替模型。用 repair() 算出改好的旋律，再拆成逐小节的 replace_bar。
        """
        from composer.agent import AgentTurn, ToolCall

        turn = sum(1 for m in messages if m["role"] == "assistant") + 1
        from composer.form import StructureWorkspace

        if isinstance(workspace, StructureWorkspace):
            return self._critic_turn(turn, workspace)

        def make(calls: list[tuple[str, dict[str, Any]]]) -> AgentTurn:
            tool_calls = [
                ToolCall(id=f"call_{turn}_{i}", name=name, input=tool_input)
                for i, (name, tool_input) in enumerate(calls)
            ]
            content = [
                {"type": "tool_use", "id": c.id, "name": c.name, "input": c.input} for c in tool_calls
            ]
            return AgentTurn(tool_calls=tool_calls, content=content)

        report = workspace.validate()
        if workspace.required_edit_bars and not (workspace.edited_bars & workspace.required_edit_bars) and turn > 1:
            # 结构评审要求改的小节：离线策略只是原样重写一遍第一个，用来走通流程
            bar = min(workspace.required_edit_bars)
            notes = [n.model_dump() for n in workspace.melody.bars[bar - 1].notes]
            return make([("replace_bar", {"bar": bar, "notes": notes})])
        if turn == 1:
            return make([("check_melody", {})])
        if turn == 2:
            bars = sorted({i.bar for i in report.errors if i.bar is not None}) or [1, len(workspace.melody.bars)]
            return make([("get_bars", {"start": min(bars), "end": max(bars)})])
        if turn == 3 and self.agent_fumbles:
            first = workspace.melody.bars[0]
            bad = [{"pitch": n.pitch, "duration": 0.3} for n in first.notes]
            return make([("replace_bar", {"bar": 1, "notes": bad})])
        if report.passed:
            return make([("finish", {"summary": "fixed the bars the checker reported"})])
        repaired, _ = repair(
            plan=workspace.plan,
            melody=workspace.melody,
            arrangement=workspace.arrangement,
            instrument=workspace.instrument,
            report=report,
        )
        edits = [
            (
                "replace_bar",
                {"bar": index, "notes": [n.model_dump() for n in new.notes]},
            )
            for index, (old, new) in enumerate(zip(workspace.melody.bars, repaired.bars), start=1)
            if old != new
        ]
        # 一轮里同时发出多个 replace_bar（并行工具调用），改完下一轮再查。
        return make(edits + [("check_melody", {})])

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
            "single": self._single,
            "form": self._form,
            "section": self._section,
            "judge": self._judge,
            "compare": self._compare,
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
