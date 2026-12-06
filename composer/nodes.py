"""工作流的六个节点，以及校验后的路由函数。

每个节点读取状态里需要的字段，只返回自己负责更新的字段。
大模型的输出先经过 Pydantic 的结构校验，再经过这里的业务约束修正
（normalize_plan、_safe_chords），最后才进入下一个节点。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from composer import form as formlib
from composer import memory, prompts, render, theory
from composer.agent import DEFAULT_MAX_TOOL_CALLS, run_agent
from composer.llm import LLMBackend
from composer.schemas import (
    Arrangement,
    AttemptRecord,
    ComposeRequest,
    CompositionPlan,
    FormPlan,
    FullDraft,
    Melody,
    Revision,
    Section,
)
from composer.state import ComposerState
from composer.tools import TOOLSETS, MelodyWorkspace, describe_issues

REVISER_MODES = ("agent", "oneshot")


@dataclass(frozen=True)
class WorkflowOptions:
    """工作流的可选做法，评测时用来做对比实验。默认值就是推荐的做法。"""

    reviser: str = "agent"  # agent：调用工具的修订 Agent；oneshot：一次调用重写整段
    feedback: str = "rules"  # 修订 Agent 看到的问题：rules 规则编号；advice 可读建议
    toolset: str = "basic"  # basic：四个工具；analysis：再加三个只返回摘要的分析工具
    pipeline: str = "staged"  # staged：规划、旋律、编配三步；single：一次写完；form：曲式规划 + 分段并行 + 结构评审
    exemplars: int = 0  # 写旋律前检索几段真实民歌给模型参考（0 是不检索）
    max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS

    def __post_init__(self) -> None:
        checks = {
            "reviser": (self.reviser, REVISER_MODES),
            "feedback": (self.feedback, ("rules", "advice")),
            "toolset": (self.toolset, tuple(TOOLSETS)),
            "pipeline": (self.pipeline, ("staged", "single", "form")),
        }
        for name, (value, allowed) in checks.items():
            if value not in allowed:
                raise ValueError(f"{name} must be one of {allowed}, got {value!r}")
        if not 0 <= self.exemplars <= 3:
            raise ValueError("exemplars must be between 0 and 3")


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
    def __init__(
        self,
        backend: LLMBackend,
        output_dir: Path,
        reviser: str = "agent",
        max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS,
        options: WorkflowOptions | None = None,
    ) -> None:
        if options is None:
            options = WorkflowOptions(reviser=reviser, max_tool_calls=max_tool_calls)
        self.backend = backend
        self.output_dir = output_dir
        self.options = options
        self.reviser_mode = options.reviser
        self.max_tool_calls = options.max_tool_calls

    @staticmethod
    def _store(runtime):
        return getattr(runtime, "store", None) if runtime is not None else None

    def planner(self, state: ComposerState, runtime=None) -> dict:
        request = state["request"]
        block = memory.memory_block(self._store(runtime), request.user_id)
        plan = self.backend.generate(
            task="plan",
            schema=CompositionPlan,
            system=prompts.PLANNER,
            user=prompts.planner_user(request, memory=block),
            context={"request": request, "memory": block},
        )
        return {"plan": normalize_plan(plan, request)}

    def composer(self, state: ComposerState) -> dict:
        request, plan = state["request"], state["plan"]
        references = (
            memory.find_exemplars(plan, k=self.options.exemplars, seed=request.seed)
            if self.options.exemplars
            else []
        )
        melody = self.backend.generate(
            task="melody",
            schema=Melody,
            system=prompts.MELODY,
            user=prompts.melody_user(request, plan, exemplars=memory.exemplar_block(references)),
            context={"request": request, "plan": plan, "references": references},
        )
        return {"melody": melody, "references": references}

    # ---------- 曲式流水线 ----------

    def form_planner(self, state: ComposerState) -> dict:
        request, plan = state["request"], state["plan"]
        form = self.backend.generate(
            task="form",
            schema=FormPlan,
            system=formlib.FORM_PLANNER,
            user=prompts._dump({"request": request.prompt, "plan": plan.model_dump()}),
            context={"request": request, "plan": plan},
        )
        return {"form": formlib.normalize_form(form, plan.bars)}

    def write_section(self, payload: dict) -> dict:
        """写一段。由 LangGraph 的 Send 并行调用，payload 里只有这一段需要的东西。"""
        request, plan, form = payload["request"], payload["plan"], payload["form"]
        label, reference = payload["label"], payload.get("reference")
        section = next(s for s in form.sections if s.label == label)
        chords = formlib.section_chords(plan, form, label)
        melody = self.backend.generate(
            task="section",
            schema=Melody,
            system=formlib.SECTION_WRITER,
            user=formlib.section_brief(request, plan, form, section, chords, reference),
            context={"request": request, "plan": plan, "form": form, "section": section, "chords": chords, "reference": reference},
        )
        return {"sections": {label: melody}}

    def plan_variations(self, state: ComposerState) -> dict:
        return {}

    def assemble(self, state: ComposerState) -> dict:
        return {"melody": formlib.assemble(state["form"], state.get("sections") or {})}

    def structure_critic(self, state: ComposerState) -> dict:
        """结构评审 Agent：用曲式检查工具看结构，给出结论或具体到小节的修改要求。"""
        request = state["request"]
        workspace = formlib.StructureWorkspace(
            state["plan"], state["melody"], state["arrangement"], request.instrument, state["form"]
        )
        run = run_agent(
            self.backend,  # type: ignore[arg-type]
            workspace,
            system=formlib.CRITIC,
            user=prompts._dump({"request": request.prompt, "form": state["form"].model_dump()}),
            max_tool_calls=8,
            agent_name="structure-critic",
            tools=formlib.CRITIC_TOOL_SPECS,
        )
        critique = workspace.critique
        return {
            "critique": critique,
            "critique_done": True,
            "critique_pending": bool(critique is not None and not critique.ok),
            "revision_trace": run.trace,
        }

    def single(self, state: ComposerState) -> dict:
        """一次调用写完规划、旋律、编配（对比实验用：和三步流水线比）。"""
        request = state["request"]
        draft = self.backend.generate(
            task="single",
            schema=FullDraft,
            system=prompts.SINGLE,
            user=prompts.single_user(request),
            context={"request": request},
        )
        plan = normalize_plan(draft.plan, request)
        return {"plan": plan, "melody": draft.melody, "arrangement": _safe_chords(draft.arrangement, plan)}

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
        if self.reviser_mode == "agent":
            return self._revise_with_tools(state)
        return self._revise_oneshot(state)

    def _revise_with_tools(self, state: ComposerState) -> dict:
        """修订 Agent：模型用工具查看、改写、复查旋律，harness 管预算和收尾。"""
        request, plan = state["request"], state["plan"]
        arrangement, report = state["arrangement"], state["report"]
        workspace = MelodyWorkspace(
            plan, state["melody"], arrangement, request.instrument, feedback=self.options.feedback
        )
        issues = describe_issues(report, workspace)
        critique = state.get("critique")
        if state.get("critique_pending") and critique is not None:
            # 结构评审提了修改：把要求放进问题清单，并要求至少改到其中一个小节
            issues = (issues + "\n\n" if not report.passed else "") + formlib.critique_text(critique)
            workspace.required_edit_bars = {
                b for fix in critique.fixes for b in range(fix.bar_start, fix.bar_end + 1)
            }
        system = prompts.REVISER_AGENT
        if self.options.toolset == "skills":
            # Skills 第一层：只把名字和说明放进系统提示词，正文由 load_skill 按需取
            from composer.skills import catalog, load_skills

            system = f"{system}\n\n{catalog(load_skills())}"
        run = run_agent(
            self.backend,  # type: ignore[arg-type]  # 后端同时实现了 next_turn
            workspace,
            system=system,
            user=prompts.reviser_agent_user(request, plan, arrangement, report, issues_text=issues),
            max_tool_calls=self.max_tool_calls,
            tools=TOOLSETS[self.options.toolset],
        )
        return {
            "melody": run.melody,
            "revision_count": state.get("revision_count", 0) + 1,
            "revision_trace": run.trace,
            "critique_pending": False,
        }

    def _revise_oneshot(self, state: ComposerState) -> dict:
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

    def renderer(self, state: ComposerState, runtime=None) -> dict:
        store, request = self._store(runtime), state["request"]
        if store is not None and request.user_id:
            # 情景记忆：记下这次写了什么，下次规划时让模型换着写
            memory.record_piece(store, request.user_id, request.prompt, state["plan"])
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
