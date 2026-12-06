"""曲式规划 + 分段并行作曲 + 结构评审：一个真正的多 Agent 流程（pipeline="form"）。

    planner -> form_planner -> 并行写各段（LangGraph Send） -> 写变奏段 -> 拼接
            -> arranger -> validator <-> reviser（修订 Agent）
            -> structure_critic（结构评审 Agent） -> 有修改要求就交给 reviser 再改 -> renderer

为什么这样拆（参考 Anthropic 的多 Agent 研究系统，"orchestrator-workers" 模式）：
- 规划者先定曲式（A A' B A 之类）、每段几小节、每段怎么收尾、贯穿全曲的动机；
- 每段由一个“写段落”的 worker 单独写，互不干扰，可以并行；给 worker 的说明包含四样：
  目标、输出格式、约束、边界（只写这一段，不管别的段）——这是 Anthropic 那篇文章强调的，
  说明含糊会让 worker 重复工作或越界；
- 同一字母的段（第二个 A）由代码直接复制，变奏段（A'）在第二波里拿 A 当参照来写；
- 最后由结构评审 Agent 用确定性工具检查曲式，发现问题就给出具体到小节的修改要求，
  交给已有的修订 Agent 去改。

为什么需要结构评审：第二轮实验里大模型评审对“小节被打乱”这种结构问题最不敏感（Sonnet 80%），
所以结构检查尽量用确定性的度量，评审 Agent 读这些度量再下结论。
"""

from __future__ import annotations

import difflib
from typing import Any, Optional

from composer import theory
from composer.schemas import Bar, CompositionPlan, Critique, FormPlan, FormSection, Melody, Note, StructureFix
from composer.tools import ToolResult, MelodyWorkspace

# ---------- 段名 ----------


def base_label(label: str) -> str:
    """A' 和 A'' 的基础段是 A。"""
    return label.rstrip("'").strip() or label


def is_variation(label: str) -> bool:
    return label.strip().endswith("'")


def normalize_form(form: FormPlan, total_bars: int) -> FormPlan:
    """规划者给的小节数加起来不等于总小节数时，退回一个按总长切分的简单曲式。

    另外两条修正：最后一段必须收在主音上；同名段如果长度或收尾方式和第一次出现时不同，
    就不能直接复制，改成变奏段（加一撇），由 worker 拿原段当参照重写。
    """
    sections = [s for s in form.sections if s.bars >= 1]
    if not (sections and sum(s.bars for s in sections) == total_bars and len(sections) <= 8):
        sections = list(default_form(total_bars, motif=form.motif).sections)
    last = sections[-1]
    if last.cadence != "authentic":
        sections[-1] = last.model_copy(update={"cadence": "authentic"})
    first_seen: dict[str, FormSection] = {}
    fixed: list[FormSection] = []
    for section in sections:
        label = section.label
        while label in first_seen and (
            first_seen[label].cadence != section.cadence or first_seen[label].bars != section.bars
        ):
            label += "'"
        first_seen.setdefault(label, section)
        fixed.append(section.model_copy(update={"label": label}))
    return form.model_copy(update={"sections": fixed})


def default_form(total_bars: int, motif: str = "a stepwise rising figure") -> FormPlan:
    if total_bars >= 8 and total_bars % 4 == 0:
        unit = total_bars // 4
        labels = [("A", "half", "statement"), ("A'", "half", "varied repeat"), ("B", "half", "contrast"), ("A", "authentic", "return")]
        return FormPlan(motif=motif, sections=[FormSection(label=l, bars=unit, cadence=c, role=r) for l, c, r in labels])
    if total_bars >= 4 and total_bars % 2 == 0:
        half = total_bars // 2
        return FormPlan(
            motif=motif,
            sections=[
                FormSection(label="A", bars=half, cadence="half", role="question"),
                FormSection(label="A'", bars=half, cadence="authentic", role="answer"),
            ],
        )
    return FormPlan(motif=motif, sections=[FormSection(label="A", bars=total_bars, cadence="authentic", role="whole piece")])


# ---------- 确定性的结构度量 ----------


def _pitched(melody: Melody) -> list[tuple[int, float]]:
    out = []
    for bar in melody.bars:
        for item in bar.notes:
            if theory.is_rest(item.pitch):
                continue
            try:
                out.append((theory.parse_pitch(item.pitch).midi, item.duration))
            except theory.TheoryError:
                pass
    return out


def _shape(melody: Melody) -> list[tuple[int, float]]:
    """（音程，时值）序列：移调后形状不变，用来比较两段像不像。"""
    notes = _pitched(melody)
    return [(b[0] - a[0], b[1]) for a, b in zip(notes, notes[1:])]


def similarity(a: Melody, b: Melody) -> float:
    sa, sb = _shape(a), _shape(b)
    if not sa or not sb:
        return 0.0
    return round(difflib.SequenceMatcher(None, sa, sb, autojunk=False).ratio(), 3)


def _cadence_ok(melody: Melody, plan: CompositionPlan, cadence: str) -> tuple[bool, str]:
    notes = _pitched(melody)
    if not notes:
        return False, "no notes"
    key = theory.parse_key(plan.key)
    tonic = key.tonic.pitchClass
    last = notes[-1][0] % 12
    name = theory.midi_to_name(notes[-1][0])
    if cadence == "authentic":
        return last == tonic, name
    dominant = {(tonic + 7) % 12, (tonic + 11) % 12, (tonic + 2) % 12}  # V 和弦的根音、三音、五音
    return last in dominant, name


def sections_of(melody: Melody, form: FormPlan) -> list[tuple[FormSection, Melody, int]]:
    """按曲式把旋律切成段：（段，旋律，起始小节号）。"""
    out, start = [], 0
    for section in form.sections:
        out.append((section, Melody(bars=melody.bars[start : start + section.bars]), start + 1))
        start += section.bars
    return out


def structure_report(melody: Melody, plan: CompositionPlan, form: FormPlan) -> dict[str, Any]:
    """曲式检查：每段收尾对不对、同名段像不像、不同段有没有对比。分数 0 到 1。"""
    if sum(s.bars for s in form.sections) != len(melody.bars):
        return {"score": 0.0, "checks": [], "problems": ["the melody length does not match the form"]}
    parts = sections_of(melody, form)
    checks: list[dict[str, Any]] = []
    for section, part, start in parts:
        ok, ending = _cadence_ok(part, plan, section.cadence)
        checks.append(
            {
                "check": "cadence",
                "section": section.label,
                "bars": f"{start}-{start + section.bars - 1}",
                "ok": ok,
                "detail": f"{section.cadence} cadence wanted, ends on {ending}",
            }
        )
    for i, (s1, p1, b1) in enumerate(parts):
        for s2, p2, b2 in parts[i + 1 :]:
            sim = similarity(p1, p2)
            same_base = base_label(s1.label) == base_label(s2.label)
            if same_base:
                # 同名段（或变奏）要像：完全重复 >= 0.9，变奏 >= 0.5
                threshold = 0.5 if (is_variation(s1.label) or is_variation(s2.label)) else 0.9
                ok = sim >= threshold
                want = f"similar (>= {threshold})"
            else:
                ok = sim < 0.7  # 不同段要有对比
                want = "contrasting (< 0.7)"
            checks.append(
                {
                    "check": "repeat" if same_base else "contrast",
                    "section": f"{s1.label} vs {s2.label}",
                    "bars": f"{b1}-{b1 + s1.bars - 1} / {b2}-{b2 + s2.bars - 1}",
                    "ok": ok,
                    "detail": f"similarity {sim}, wanted {want}",
                }
            )
    score = round(sum(c["ok"] for c in checks) / len(checks), 3) if checks else 1.0
    problems = [f"{c['check']} {c['section']} (bars {c['bars']}): {c['detail']}" for c in checks if not c["ok"]]
    return {"score": score, "checks": checks, "problems": problems}


def phrase_score(melody: Melody, plan: CompositionPlan, phrase: int = 4) -> float:
    """不需要曲式规划的结构分，三项各占三分之一：每个乐句（默认 4 小节）的结尾落在主和弦音上的比例、
    相邻小节之间衔接平顺（跨小节线不超过纯五度）的比例、开头是否落在主和弦音上。
    用来检验确定性度量能不能分辨“小节被打乱”。"""
    key = theory.parse_key(plan.key)
    triad = theory.tonic_triad(key)
    bars = melody.bars
    ends, smooth = [], []
    for index in range(phrase - 1, len(bars), phrase):
        notes = _pitched(Melody(bars=[bars[index]]))
        if notes:
            ends.append(notes[-1][0] % 12 in triad)
    for left, right in zip(bars, bars[1:]):
        a, b = _pitched(Melody(bars=[left])), _pitched(Melody(bars=[right]))
        if a and b:
            smooth.append(abs(b[0][0] - a[-1][0]) <= 7)
    first = _pitched(Melody(bars=bars[:1]))
    part_a = sum(ends) / len(ends) if ends else 0.0
    part_b = sum(smooth) / len(smooth) if smooth else 0.0
    part_c = 1.0 if first and first[0][0] % 12 in triad else 0.0  # 开头落在主和弦音上
    return round((part_a + part_b + part_c) / 3, 4)


# ---------- 结构评审 Agent 的工具 ----------

CRITIC_TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "form_report",
        "description": (
            "Check the melody against its planned form: whether each section ends with the planned cadence, "
            "whether repeated sections match, and whether different sections contrast. Returns one line per check."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        "strict": True,
    },
    {
        "name": "get_bars",
        "description": "Show the notes of bars start..end (1-based, inclusive) with the chord of each bar.",
        "input_schema": {
            "type": "object",
            "properties": {"start": {"type": "integer"}, "end": {"type": "integer"}},
            "required": ["start", "end"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "submit_critique",
        "description": (
            "Finish the review. Set ok to true if the structure is sound. Otherwise list fixes, each with a bar "
            "range and a concrete instruction a composer can follow (which notes to change and how). At most 4 fixes."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "ok": {"type": "boolean"},
                "summary": {"type": "string"},
                "fixes": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "bar_start": {"type": "integer"},
                            "bar_end": {"type": "integer"},
                            "instruction": {"type": "string"},
                        },
                        "required": ["bar_start", "bar_end", "instruction"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["ok", "summary", "fixes"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]


class StructureWorkspace(MelodyWorkspace):
    """结构评审 Agent 的工作区：只读旋律、跑曲式检查、交评审结论，不改旋律。"""

    def __init__(self, plan, melody, arrangement, instrument, form: FormPlan) -> None:
        super().__init__(plan, melody, arrangement, instrument)
        self.form = form
        self.critique: Optional[Critique] = None

    def run(self, name: str, tool_input: dict[str, Any]) -> ToolResult:
        if name == "form_report":
            return self.form_report()
        if name == "submit_critique":
            try:
                return self.submit_critique(**tool_input)
            except TypeError as exc:
                return ToolResult(f"bad arguments for submit_critique: {exc}", is_error=True)
        if name == "get_bars":
            return super().run(name, tool_input)
        return ToolResult(f"unknown tool '{name}'", is_error=True)

    def form_report(self) -> ToolResult:
        report = structure_report(self.melody, self.plan, self.form)
        lines = [f"form score {report['score']} ({len(report['problems'])} problem(s))"]
        lines += [
            f"- {'ok ' if c['ok'] else 'BAD'} {c['check']} {c['section']} (bars {c['bars']}): {c['detail']}"
            for c in report["checks"]
        ]
        return ToolResult("\n".join(lines))

    def submit_critique(self, ok: bool, summary: str, fixes: list[dict[str, Any]]) -> ToolResult:
        total = len(self.melody.bars)
        clean = []
        for fix in fixes[:4]:
            try:
                item = StructureFix(**fix)
            except Exception as exc:  # noqa: BLE001
                return ToolResult(f"bad fix {fix}: {exc}", is_error=True)
            if not 1 <= item.bar_start <= item.bar_end <= total:
                return ToolResult(f"fix bars must be within 1-{total}: {fix}", is_error=True)
            clean.append(item)
        if not ok and not clean:
            return ToolResult("ok is false, so give at least one fix", is_error=True)
        self.critique = Critique(ok=ok and not clean, fixes=clean, summary=summary)
        return ToolResult("critique recorded", finished=True)


# ---------- 提示词 ----------

FORM_PLANNER = """You are the form planner of a music composition team. Given the request and the overall \
plan (key, meter, number of bars), decide the form of the melody: its sections in order, how many bars each \
has, and how each section ends. Use labels like A, B, C for new material, the same letter to repeat a section \
exactly, and a prime (A') for a varied repeat. The bars of all sections must add up exactly to the plan's \
number of bars. Short pieces can have one or two sections. A section that should sound open ends with a "half" \
cadence; the last section must end with an "authentic" cadence on the tonic. Describe one short motif that ties \
the sections together."""

SECTION_WRITER = """You write one section of a melody, as part of a team where each member writes a different \
section. Your brief has four parts:
1. Objective: write only the section named in the request, in its role, using the shared motif.
2. Output format: the bars of this section only, each bar's durations adding up to the bar length.
3. Constraints: stay in the key and the instrument range, start most bars on a tone of the bar's chord, no leap \
larger than an octave, end with the requested cadence ("authentic": last note is the tonic; "half": last note \
is the root, third or fifth of the dominant chord).
4. Boundaries: do not write other sections. If you are given a reference section (for a varied repeat), keep its \
rhythm and contour recognisable and change some notes, mostly near the end."""

CRITIC = """You are the structure critic of a music composition team. The melody already passes the basic \
music-theory rules; your job is its form. Call form_report to see whether each section ends with its planned \
cadence, whether repeated sections match and whether different sections contrast, read bars with get_bars if \
needed, then call submit_critique. Ask for fixes only for real structural problems shown by the report, with a \
bar range and a concrete instruction (for example: "bars 5-8 should repeat bars 1-4 exactly", or "end bar 4 on \
E4, the third of the dominant"). If the report shows no problems, submit ok=true with no fixes."""


def section_brief(request, plan: CompositionPlan, form: FormPlan, section: FormSection, chords: list[str], reference: Optional[Melody]) -> str:
    import json

    low, high = theory.INSTRUMENT_RANGES[request.instrument]
    payload = {
        "request": request.prompt,
        "key": plan.key,
        "time_signature": plan.time_signature,
        "bar_length_in_quarter_notes": theory.bar_length(plan.time_signature),
        "instrument": request.instrument,
        "instrument_range": [theory.midi_to_name(low), theory.midi_to_name(high)],
        "form": [f"{s.label} ({s.bars} bars, {s.cadence})" for s in form.sections],
        "motif": form.motif,
        "write_section": {"label": section.label, "bars": section.bars, "cadence": section.cadence, "role": section.role},
        "chords_for_this_section": chords,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if reference is not None:
        bars = " | ".join(" ".join(f"{n.pitch}/{n.duration:g}" for n in bar.notes) for bar in reference.bars)
        text += f"\n\nReference section to vary ({base_label(section.label)}): {bars}"
    return text


def section_chords(plan: CompositionPlan, form: FormPlan, label: str) -> list[str]:
    start = 0
    for section in form.sections:
        if section.label == label:
            return plan.chord_progression[start : start + section.bars]
        start += section.bars
    return []


def assemble(form: FormPlan, sections: dict[str, Melody]) -> Melody:
    """按曲式顺序拼起来；同名段直接复用写好的那一段。缺的段用休止补上（之后规则校验会报出来）。"""
    bars: list[Bar] = []
    for section in form.sections:
        part = sections.get(section.label) or sections.get(base_label(section.label))
        if part is None:
            part = Melody(bars=[Bar(notes=[Note(pitch="rest", duration=4.0)]) for _ in range(section.bars)])
        chunk = list(part.bars[: section.bars])
        while len(chunk) < section.bars:
            chunk.append(chunk[-1] if chunk else Bar(notes=[Note(pitch="rest", duration=4.0)]))
        bars.extend(chunk)
    return Melody(bars=bars)


def critique_text(critique: Critique) -> str:
    lines = ["The structure critic asks for these changes (the melody already passes the rules; keep it passing):"]
    lines += [f"- bars {f.bar_start}-{f.bar_end}: {f.instruction}" for f in critique.fixes]
    return "\n".join(lines)


# ---------- 离线检验：结构度量能不能分辨“小节被打乱” ----------


def detection_experiment(tunes, seed: int = 0) -> dict[str, Any]:
    """原版和打乱小节的版本各算 phrase_score，看原版得分更高的比例（等价于 AUROC 的成对形式）。"""
    import random

    from composer.judge import shuffle_bars

    rng = random.Random(seed)
    wins = ties = total = 0
    for tune in tunes:
        plan = tune.plan()
        shuffled = shuffle_bars(tune.melody, plan, rng)
        a, b = phrase_score(tune.melody, plan), phrase_score(shuffled, plan)
        total += 1
        wins += a > b
        ties += a == b
    return {"pairs": total, "original_higher": wins, "ties": ties, "auc": round((wins + 0.5 * ties) / total, 4) if total else None}


if __name__ == "__main__":
    from composer import corpus

    print(detection_experiment(corpus.load()))
