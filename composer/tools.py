"""修订 Agent 能调用的工具，以及工具操作的那份旋律草稿。

工具只做两件事：读草稿（get_bars、check_melody）和改草稿（replace_bar）。
所有改动都落在 MelodyWorkspace 里的一份副本上，Agent 调用 finish 之后，
harness 才把这份副本交回工作流。

每个工具返回 ToolResult：text 是给模型看的结果；is_error=True 表示这次调用
没有生效（参数不对、小节号越界、音高写错等），模型会在下一轮看到错误原因并自己改正。
工具的说明和参数格式在 TOOL_SPECS 里，这就是模型看到的全部“使用说明书”。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from composer import theory
from composer.schemas import Arrangement, Bar, CompositionPlan, Issue, Melody, Note, ValidationReport

# 给模型的工具定义（Anthropic Messages API 的 tools 参数格式）。
# strict=True 让 API 保证 input 一定符合 input_schema，所以 schema 里要写
# additionalProperties: false，并把所有字段列进 required。
TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "get_bars",
        "description": (
            "Show the current notes of bars start..end (1-based, inclusive), with each note's "
            "MIDI number, the bar's chord and its chord tones, and whether the durations fill "
            "the bar. Read the bars you are about to change before changing them."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "start": {"type": "integer", "description": "First bar, 1-based"},
                "end": {"type": "integer", "description": "Last bar, 1-based, inclusive"},
            },
            "required": ["start", "end"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "replace_bar",
        "description": (
            "Replace every note of one bar. Pitches are scientific pitch names such as C4, F#5 "
            'or Bb3, or "rest". Durations are in quarter notes and must be one of 0.25, 0.5, '
            "0.75, 1, 1.5, 2, 3, 4, adding up to the bar length. The call is rejected, and the "
            "draft left unchanged, if a pitch or duration is invalid or the bar does not add up."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "bar": {"type": "integer", "description": "Bar to replace, 1-based"},
                "notes": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "pitch": {"type": "string"},
                            "duration": {"type": "number"},
                        },
                        "required": ["pitch", "duration"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["bar", "notes"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "check_melody",
        "description": (
            "Run the full rule checker on the current draft and list every remaining error and "
            "warning with its bar number. Use it after your changes to confirm they worked."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "finish",
        "description": (
            "Hand the draft back when check_melody reports no errors. If errors remain, the "
            "call is rejected with the list of what is still wrong."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "summary": {"type": "string", "description": "One or two sentences on what you changed"},
            },
            "required": ["summary"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]

# 分析工具（toolset="analysis" 时加上）：只返回几句结论，不返回原始音符，省上下文。
# 思路借自 CSyMR（arXiv 2601.11556）：工具把分析结果压成自然语言摘要再交给模型。
ANALYSIS_TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "analyze_key",
        "description": (
            "Analyse which key the notes of the draft actually suggest (Krumhansl key profiles), "
            "compared with the intended key. Returns two or three sentences."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        "strict": True,
    },
    {
        "name": "interval_profile",
        "description": (
            "Summarise the melodic motion: share of steps, skips and leaps, the largest leaps with "
            "their bars, and the overall range. Returns a few sentences, not the notes."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        "strict": True,
    },
    {
        "name": "harmony_check",
        "description": (
            "For bars start..end, say whether each bar's first note and its notes overall fit the "
            "bar's chord. Returns one short line per bar."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "start": {"type": "integer", "description": "First bar, 1-based"},
                "end": {"type": "integer", "description": "Last bar, 1-based, inclusive"},
            },
            "required": ["start", "end"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]

from composer.skills import LOAD_SKILL_SPEC  # noqa: E402

TOOLSETS = {
    "basic": TOOL_SPECS,
    "analysis": TOOL_SPECS + ANALYSIS_TOOL_SPECS,
    "skills": TOOL_SPECS + [LOAD_SKILL_SPEC],  # 加一个 load_skill：说明按需加载
}
TOOL_NAMES = frozenset(spec["name"] for spec in TOOL_SPECS + ANALYSIS_TOOL_SPECS + [LOAD_SKILL_SPEC])


@dataclass
class ToolResult:
    text: str
    is_error: bool = False
    finished: bool = False  # 只有被接受的 finish 会置为 True


def format_issues(report: ValidationReport) -> str:
    """把校验报告压成几行文字。只列问题，不列整段旋律，省上下文。"""
    if not report.issues:
        return "no errors, no warnings"
    lines = []
    for issue in report.issues:
        where = f"bar {issue.bar}" if issue.bar is not None else "whole piece"
        lines.append(f"- {issue.severity} {issue.rule} ({where}): {issue.message}")
    return "\n".join(lines)


_LEAP_RE = re.compile(r"from (\S+) to (\S+) exceeds")
_RANGE_RE = re.compile(r"^(\S+) is outside the \S+ range (\S+)-(\S+)")
_LAST_RE = re.compile(r"last note (\S+) ")


def advise(issue: Issue, workspace: "MelodyWorkspace") -> str:
    """把一条规则问题改写成音乐人看得懂、能照着改的建议。

    借自 Libretto（arXiv 2606.22708）：反馈写成人能读懂的话，而不是规则编号。
    认不出的规则就原样给出规则的说明。
    """
    where = f"Bar {issue.bar}: " if issue.bar is not None else ""
    if issue.rule == "leap_too_large" and (m := _LEAP_RE.search(issue.message)):
        first, second = m.group(1), m.group(2)
        a, b = theory.parse_pitch(first).midi, theory.parse_pitch(second).midi
        moved = b - 12 if b > a else b + 12
        return (
            f"{where}the jump from {first} to {second} is {abs(b - a)} semitones, more than an octave. "
            f"Move {second} an octave toward {first} (to {theory.midi_to_name(moved)}), or approach it in smaller steps."
        )
    if issue.rule == "out_of_range" and (m := _RANGE_RE.search(issue.message)):
        name, low, high = m.groups()
        midi = theory.parse_pitch(name).midi
        moved = midi + 12 if midi < theory.parse_pitch(low).midi else midi - 12
        side = "below" if midi < theory.parse_pitch(low).midi else "above"
        return (
            f"{where}{name} is {side} what the {workspace.instrument} can play ({low}-{high}). "
            f"Move it an octave to {theory.midi_to_name(moved)}."
        )
    if issue.rule == "bar_duration" and issue.bar is not None:
        bar = workspace.melody.bars[issue.bar - 1]
        total = sum(n.duration for n in bar.notes)
        diff = total - workspace.bar_length
        verb = "shorten" if diff > 0 else "lengthen"
        return (
            f"{where}the notes last {total:g} beats but the bar holds {workspace.bar_length:g}. "
            f"{verb.capitalize()} the notes by {abs(diff):g} beats in total, for example {verb} the last note."
        )
    if issue.rule == "no_cadence":
        key = theory.parse_key(workspace.plan.key)
        tonic = key.tonic.name.replace("-", "b")
        last = _LAST_RE.search(issue.message)
        ending = f"on {last.group(1)}" if last else "away from the tonic"
        return f"{where}the piece ends {ending}, which sounds unfinished. End the last note on {tonic}, the tonic of {workspace.plan.key}."
    if issue.rule == "too_chromatic":
        return (
            f"{where}{issue.message}. Replace the notes outside {workspace.plan.key} with the nearest notes of the scale."
        )
    if issue.rule == "weak_harmony":
        return (
            f"{where}{issue.message}. Start more bars on a note of that bar's chord (get_bars lists the chord tones)."
        )
    if issue.rule == "invalid_duration":
        return f"{where}{issue.message}. Use only these lengths: 0.25, 0.5, 0.75, 1, 1.5, 2, 3 or 4 beats."
    return f"{where}{issue.message}."


def describe_issues(report: ValidationReport, workspace: "MelodyWorkspace") -> str:
    """按工作区的反馈方式列出问题：rules 是规则编号加原始说明，advice 是可读建议。"""
    if workspace.feedback == "rules":
        return format_issues(report)
    if not report.issues:
        return "no errors, no warnings"
    lines = []
    for issue in report.issues:
        label = "must fix" if issue.severity == "error" else "optional"
        lines.append(f"- [{label}] {advise(issue, workspace)}")
    return "\n".join(lines)


class MelodyWorkspace:
    """一份可修改的旋律草稿，加上校验它需要的全部上下文。"""

    def __init__(
        self,
        plan: CompositionPlan,
        melody: Melody,
        arrangement: Arrangement,
        instrument: str,
        feedback: str = "rules",
    ) -> None:
        self.plan = plan
        self.arrangement = arrangement
        self.instrument = instrument
        self.feedback = feedback  # rules：规则编号；advice：可读建议
        self.melody = melody.model_copy(deep=True)
        self.bar_length = theory.bar_length(plan.time_signature)
        self.edits = 0  # 成功的 replace_bar 次数
        self.edited_bars: set[int] = set()
        # 结构评审要求改的小节。规则已经通过时，模型可能什么都不改就交卷；
        # 设了这个，就要求至少改过其中一个小节才接受 finish。
        self.required_edit_bars: set[int] = set()
        # 保留目前最好的一稿（借自 Libretto）：错误最少，其次警告最少。
        # Agent 用完预算或最后一改改坏了时，交回的是这一稿而不是最后一稿。
        self.best_melody = self.melody
        self.best_score = self._score(self.validate())

    @staticmethod
    def _score(report: ValidationReport) -> tuple[int, int]:
        return (len(report.errors), len(report.warnings))

    def _remember_if_best(self, report: ValidationReport) -> None:
        score = self._score(report)
        if score < self.best_score:
            self.best_melody, self.best_score = self.melody, score

    # ---------- 供 harness 和离线策略直接调用 ----------

    def validate(self) -> ValidationReport:
        return theory.validate(self.plan, self.melody, self.arrangement, self.instrument)

    def run(self, name: str, tool_input: dict[str, Any]) -> ToolResult:
        """按名字分派到具体工具。参数不对、工具名不存在都返回错误结果，不抛异常。"""
        handlers = {
            "get_bars": self.get_bars,
            "replace_bar": self.replace_bar,
            "check_melody": self.check_melody,
            "finish": self.finish,
            "analyze_key": self.analyze_key,
            "interval_profile": self.interval_profile,
            "harmony_check": self.harmony_check,
            "load_skill": self.load_skill,
        }
        handler = handlers.get(name)
        if handler is None:
            return ToolResult(f"unknown tool '{name}'; available: {sorted(TOOL_NAMES)}", is_error=True)
        try:
            return handler(**tool_input)
        except TypeError as exc:  # 缺参数或多了参数
            return ToolResult(f"bad arguments for {name}: {exc}", is_error=True)

    # ---------- 工具 ----------

    def _check_bar_number(self, bar: Any) -> str | None:
        if not isinstance(bar, int) or not 1 <= bar <= len(self.melody.bars):
            return f"bar must be an integer from 1 to {len(self.melody.bars)}, got {bar!r}"
        return None

    def get_bars(self, start: int, end: int) -> ToolResult:
        for value in (start, end):
            problem = self._check_bar_number(value)
            if problem:
                return ToolResult(problem, is_error=True)
        if end < start:
            return ToolResult(f"end ({end}) is before start ({start})", is_error=True)

        lines = [f"key {self.plan.key}, {self.plan.time_signature}, bar length {self.bar_length:g}"]
        for number in range(start, end + 1):
            bar = self.melody.bars[number - 1]
            chord = self.arrangement.chords[number - 1] if number <= len(self.arrangement.chords) else "?"
            try:
                tones = sorted(
                    {theory.midi_to_name(60 + pc)[:-1] for pc in theory.parse_chord(chord).pitch_classes}
                )
            except theory.TheoryError:
                tones = []
            notes = []
            total = 0.0
            for note in bar.notes:
                total += note.duration
                if theory.is_rest(note.pitch):
                    notes.append(f"rest/{note.duration:g}")
                    continue
                try:
                    midi = theory.parse_pitch(note.pitch).midi
                    notes.append(f"{note.pitch}({midi})/{note.duration:g}")
                except theory.TheoryError:
                    notes.append(f"{note.pitch}(invalid)/{note.duration:g}")
            fill = "fills the bar" if abs(total - self.bar_length) < 1e-6 else f"adds up to {total:g}"
            lines.append(
                f"bar {number}: chord {chord} (tones {', '.join(tones) or '?'}); {fill}; "
                + " ".join(notes)
            )
        return ToolResult("\n".join(lines))

    def replace_bar(self, bar: int, notes: list[dict[str, Any]]) -> ToolResult:
        problem = self._check_bar_number(bar)
        if problem:
            return ToolResult(problem, is_error=True)
        if not notes:
            return ToolResult("a bar needs at least one note or rest", is_error=True)

        parsed: list[Note] = []
        problems: list[str] = []
        total = 0.0
        for index, raw in enumerate(notes, start=1):
            pitch = str(raw.get("pitch", "")).strip()
            duration = raw.get("duration")
            if not isinstance(duration, (int, float)) or not theory.is_allowed_duration(float(duration)):
                problems.append(f"note {index}: duration {duration!r} is not allowed")
                continue
            if not theory.is_rest(pitch):
                try:
                    theory.parse_pitch(pitch)
                except theory.TheoryError as exc:
                    problems.append(f"note {index}: {exc}")
                    continue
            parsed.append(Note(pitch="rest" if theory.is_rest(pitch) else pitch, duration=float(duration)))
            total += float(duration)
        if not problems and abs(total - self.bar_length) > 1e-6:
            problems.append(f"durations add up to {total:g}, the bar needs {self.bar_length:g}")
        if problems:
            return ToolResult(
                f"bar {bar} not changed:\n" + "\n".join(f"- {p}" for p in problems), is_error=True
            )

        bars = list(self.melody.bars)
        bars[bar - 1] = Bar(notes=parsed)
        self.melody = Melody(bars=bars)
        self.edits += 1
        self.edited_bars.add(bar)
        report = self.validate()
        self._remember_if_best(report)
        # 只报这次改动牵涉到的问题（本小节和相邻小节），完整结果让模型自己调 check_melody。
        nearby = [issue for issue in report.errors if issue.bar is not None and abs(issue.bar - bar) <= 1]
        if nearby:
            if self.feedback == "advice":
                detail = "\n".join(f"- {advise(i, self)}" for i in nearby)
            else:
                detail = "\n".join(f"- {i.rule} (bar {i.bar}): {i.message}" for i in nearby)
            return ToolResult(f"bar {bar} replaced. Errors in this bar or next to it:\n{detail}")
        return ToolResult(f"bar {bar} replaced. No errors in this bar or next to it.")

    def check_melody(self) -> ToolResult:
        report = self.validate()
        self._remember_if_best(report)
        status = "PASSED" if report.passed else f"{len(report.errors)} error(s) remain"
        return ToolResult(f"{status}\n{describe_issues(report, self)}")

    def finish(self, summary: str) -> ToolResult:
        report = self.validate()
        self._remember_if_best(report)
        if self.required_edit_bars and not (self.edited_bars & self.required_edit_bars):
            wanted = ", ".join(str(b) for b in sorted(self.required_edit_bars))
            return ToolResult(
                f"not finished: the structure critic asked for changes in bars {wanted}, and none of them was edited",
                is_error=True,
            )
        if not report.passed:
            # 护栏：模型说“改完了”不算数，以校验结果为准。
            if self.feedback == "advice":
                remaining = "\n".join(f"- {advise(i, self)}" for i in report.errors)
            else:
                remaining = "\n".join(f"- {i.rule} (bar {i.bar}): {i.message}" for i in report.errors)
            return ToolResult("not finished: errors remain\n" + remaining, is_error=True)
        return ToolResult(f"accepted: {summary}", finished=True)

    def load_skill(self, name: str) -> ToolResult:
        from composer.skills import load_skills, read_skill

        if not hasattr(self, "_skills"):
            self._skills = load_skills()
        result = read_skill(self._skills, name)
        if not result.is_error:
            self.skills_loaded = getattr(self, "skills_loaded", []) + [name]
        return result

    # ---------- 分析工具：只返回结论 ----------

    def _pitched(self) -> list[tuple[int, int]]:
        """(小节号, MIDI)"""
        out = []
        for number, bar in enumerate(self.melody.bars, start=1):
            for item in bar.notes:
                if theory.is_rest(item.pitch):
                    continue
                try:
                    out.append((number, theory.parse_pitch(item.pitch).midi))
                except theory.TheoryError:
                    pass
        return out

    def analyze_key(self) -> ToolResult:
        from composer.adherence import extract

        attrs = extract(self.plan, self.melody)
        if attrs.detected_key is None:
            return ToolResult("Too few notes to analyse the key.")
        agrees = any(c.lower() == self.plan.key.lower() for c in attrs.detected_candidates)
        verdict = "consistent with" if agrees else "NOT consistent with"
        runner_up = attrs.detected_candidates[1] if len(attrs.detected_candidates) > 1 else "none"
        return ToolResult(
            f"The notes suggest {attrs.detected_key} (correlation {attrs.detected_confidence}), "
            f"runner-up {runner_up}. This is {verdict} the intended key {self.plan.key}."
        )

    def interval_profile(self) -> ToolResult:
        notes = self._pitched()
        if len(notes) < 2:
            return ToolResult("Too few notes for an interval profile.")
        moves = [(bar, abs(b - a)) for (_, a), (bar, b) in zip(notes, notes[1:])]
        steps = sum(1 for _, m in moves if m <= 2)
        skips = sum(1 for _, m in moves if 3 <= m <= 5)
        leaps = len(moves) - steps - skips
        repeated = sum(1 for _, m in moves if m == 0)
        largest = sorted(moves, key=lambda x: -x[1])[:3]
        midis = [m for _, m in notes]
        return ToolResult(
            f"{len(moves)} moves: {steps / len(moves):.0%} steps (0-2 semitones, {repeated} repeated notes), "
            f"{skips / len(moves):.0%} skips (3-5), {leaps / len(moves):.0%} leaps (6+). "
            f"Largest: {', '.join(f'{m} semitones into bar {bar}' for bar, m in largest)}. "
            f"Range {theory.midi_to_name(min(midis))}-{theory.midi_to_name(max(midis))} ({max(midis) - min(midis)} semitones)."
        )

    def harmony_check(self, start: int, end: int) -> ToolResult:
        for value in (start, end):
            problem = self._check_bar_number(value)
            if problem:
                return ToolResult(problem, is_error=True)
        if end < start:
            return ToolResult(f"end ({end}) is before start ({start})", is_error=True)
        lines = []
        for number in range(start, end + 1):
            symbol = self.arrangement.chords[number - 1] if number <= len(self.arrangement.chords) else None
            try:
                tones = theory.parse_chord(symbol).pitch_classes if symbol else frozenset()
            except theory.TheoryError:
                tones = frozenset()
            pitched = []
            for item in self.melody.bars[number - 1].notes:
                if theory.is_rest(item.pitch):
                    continue
                try:
                    pitched.append(theory.parse_pitch(item.pitch))
                except theory.TheoryError:
                    pass
            if not pitched or not tones:
                lines.append(f"bar {number}: nothing to check")
                continue
            first_ok = pitched[0].pitchClass in tones
            share = sum(p.pitchClass in tones for p in pitched) / len(pitched)
            lines.append(
                f"bar {number} ({symbol}): starts on {'a chord tone' if first_ok else 'a non-chord tone'}, "
                f"{share:.0%} of its notes are chord tones"
            )
        return ToolResult("\n".join(lines))
