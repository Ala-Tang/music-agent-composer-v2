"""工作流的六个节点，以及校验后的路由函数。

每个节点读取状态里需要的字段，只返回自己负责更新的字段。
大模型的输出先经过 Pydantic 的结构校验，再经过这里的业务约束修正
（normalize_plan、_safe_chords），最后才进入下一个节点。
"""

from __future__ import annotations

from pathlib import Path

from composer import prompts, render, theory
from composer.llm import LLMBackend
from composer.schemas import (
    Arrangement,
    AttemptRecord,
    ComposeRequest,
    CompositionPlan,
    Melody,
    Revision,
    Section,
)
from composer.state import ComposerState


def normalize_plan(plan: CompositionPlan, request: ComposeRequest) -> CompositionPlan:
    """把规划结果收拢到系统支持的范围内，并以请求里写死的参数为准。"""
    key_text = request.key or plan.key
    try:
        key = theory.parse_key(key_text)
    except theory.TheoryError:
        key_text = "C major"
        key = theory.parse_key(key_text)

    time_signature = request.time_signature or plan.time_signature
    if time_signature not in theory.ALLOWED_TIME_SIGNATURES:
        time_signature = "4/4"

    tempo = request.tempo_bpm or max(40, min(220, plan.tempo_bpm))
    bars = request.bars or max(2, min(32, plan.bars))

    # 和弦：解析不了的换成主和弦；长度不等于小节数就循环补齐或截断（结尾和弦不改，校验时报 final_chord）
    tonic = theory.tonic_chord_symbol(key)
    chords: list[str] = []
    for symbol in plan.chord_progression:
        try:
            theory.parse_chord(symbol)
            chords.append(symbol)
        except theory.TheoryError:
            chords.append(tonic)
    if not chords:
        chords = [tonic]
    chords = [chords[i % len(chords)] for i in range(bars)]

    sections = plan.sections
    if sum(section.bars for section in sections) != bars:
        sections = [Section(name="A", bars=bars)]

    return plan.model_copy(
        update={
            "key": key_text,
            "time_signature": time_signature,
            "tempo_bpm": tempo,
            "bars": bars,
            "chord_progression": chords,
            "sections": sections,
        }
    )


def _safe_chords(arrangement: Arrangement, plan: CompositionPlan) -> Arrangement:
    """编配节点给出的和弦如果数量不对或解析不了，退回规划里的和弦进行。"""
    if len(arrangement.chords) != plan.bars:
        return arrangement.model_copy(update={"chords": list(plan.chord_progression)})
    try:
        for symbol in arrangement.chords:
            theory.parse_chord(symbol)
    except theory.TheoryError:
        return arrangement.model_copy(update={"chords": list(plan.chord_progression)})
    return arrangement


class ComposerNodes:
    def __init__(self, backend: LLMBackend, output_dir: Path) -> None:
        self.backend = backend
        self.output_dir = output_dir

    def planner(self, state: ComposerState) -> dict:
        request = state["request"]
        plan = self.backend.generate(
            task="plan",
            schema=CompositionPlan,
            system=prompts.PLANNER,
            user=prompts.planner_user(request),
            context={"request": request},
        )
        return {"plan": normalize_plan(plan, request)}

    def composer(self, state: ComposerState) -> dict:
        request, plan = state["request"], state["plan"]
        melody = self.backend.generate(
            task="melody",
            schema=Melody,
            system=prompts.MELODY,
            user=prompts.melody_user(request, plan),
            context={"request": request, "plan": plan},
        )
        return {"melody": melody}

    def arranger(self, state: ComposerState) -> dict:
        request, plan, melody = state["request"], state["plan"], state["melody"]
        arrangement = self.backend.generate(
            task="arrange",
            schema=Arrangement,
            system=prompts.ARRANGER,
            user=prompts.arranger_user(request, plan, melody),
            context={"request": request, "plan": plan, "melody": melody},
        )
        return {"arrangement": _safe_chords(arrangement, plan)}

    def validator(self, state: ComposerState) -> dict:
        report = theory.validate(
            state["plan"], state["melody"], state["arrangement"], state["request"].instrument
        )
        record = AttemptRecord(
            attempt=len(state.get("history", [])) + 1,
            passed=report.passed,
            error_count=len(report.errors),
            warning_count=len(report.warnings),
            rules_failed=sorted({issue.rule for issue in report.errors}),
        )
        return {"report": report, "history": [record]}

    def reviser(self, state: ComposerState) -> dict:
        request, plan = state["request"], state["plan"]
        melody, arrangement, report = state["melody"], state["arrangement"], state["report"]
        revision = self.backend.generate(
            task="revise",
            schema=Revision,
            system=prompts.REVISER,
            user=prompts.reviser_user(request, plan, melody, arrangement, report),
            context={
                "request": request,
                "plan": plan,
                "melody": melody,
                "arrangement": arrangement,
                "report": report,
            },
        )
        return {"melody": revision.melody, "revision_count": state.get("revision_count", 0) + 1}

    def renderer(self, state: ComposerState) -> dict:
        files = render.write_files(
            plan=state["plan"],
            melody=state["melody"],
            arrangement=state["arrangement"],
            instrument=state["request"].instrument,
            output_dir=self.output_dir,
            stem=state["run_id"],
        )
        return {"files": files}


def route_after_validation(state: ComposerState) -> str:
    """校验通过，或者修订次数用完，就去渲染；否则进入修订。"""
    if state["report"].passed:
        return "renderer"
    if state.get("revision_count", 0) >= state["request"].max_revisions:
        return "renderer"
    return "reviser"
