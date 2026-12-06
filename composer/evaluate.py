"""批量评测：用一组提示词跑完整工作流，统计规则校验的通过率。

    uv run python -m composer.evaluate                      # 离线规则后端
    uv run python -m composer.evaluate --flaws              # 离线后端故意先写错
    uv run --env-file .env python -m composer.evaluate --backend claude --limit 3

评分用的是工作流自己的规则校验器（composer/theory.py），不让大模型打分。
它回答“写出来的旋律守不守规则、修订循环能挽回多少”，不回答“好不好听”。

每个用例跑完立刻写一行到 results.jsonl；用同一个 --name 再跑会跳过已完成的，
中途断了可以接着跑。调用本身没成功（限流、断网、没有凭据）记在 errors.jsonl，
不计入通过率，重跑时会再试。
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Callable, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field

from composer import adherence
from composer.graph import compose
from composer.nodes import WorkflowOptions
from composer.llm import ClaudeBackend, LLMBackend, LLMError
from composer.schemas import ComposeRequest, InstrumentName, TimeSignature
from composer.scripted import ScriptedBackend

DEFAULT_CASES = Path("evals/cases.json")
DEFAULT_RESULTS_DIR = Path("evals/results")
# 这几种 LLMError 是模型输出的问题，算作该用例失败；其余是调用问题，不计分。
MODEL_FAILURES = ("refusal", "truncated", "invalid_output", "budget")
# 每个用例至少调用三次大模型（规划、旋律、编配），每修订一次多一次。
BASE_CALLS = 3

BackendFactory = Callable[[], LLMBackend]


# ---------- 用例与结果 ----------


class EvalCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    prompt: str
    bars: Optional[int] = None
    key: Optional[str] = None
    time_signature: Optional[TimeSignature] = None
    tempo_bpm: Optional[int] = None
    instrument: InstrumentName = "violin"
    tags: list[str] = Field(default_factory=list)
    # 提示词提出的要求（调性、拍号、速度、小节数、音域……），用来评“有没有照要求写”
    expect: Optional[adherence.Expectations] = None

    def to_request(self, *, max_revisions: int = 2, seed: int = 0) -> ComposeRequest:
        return ComposeRequest(
            prompt=self.prompt,
            bars=self.bars,
            key=self.key,
            time_signature=self.time_signature,
            tempo_bpm=self.tempo_bpm,
            instrument=self.instrument,
            max_revisions=max_revisions,
            seed=seed,
        )


class CaseResult(BaseModel):
    """一个用例跑一次的评分。写进 results.jsonl。"""

    case_id: str
    rep: int
    prompt: str
    tags: list[str]
    instrument: str
    status: Literal["ok", "refusal", "truncated", "invalid_output", "budget", "crash"]
    first_pass: bool
    final_pass: bool
    revisions: int = 0
    first_failed_rules: list[str] = Field(default_factory=list)
    final_failed_rules: list[str] = Field(default_factory=list)
    warnings: int = 0
    metrics: dict[str, float] = Field(default_factory=dict)
    plan: Optional[dict] = None
    files: dict[str, str] = Field(default_factory=dict)
    backend: str
    served_models: list[str] = Field(default_factory=list)
    usage: dict[str, int] = Field(default_factory=dict)
    latency_s: float
    detail: Optional[str] = None
    # 修订 Agent 的工具调用：总次数、被工具拒绝的次数（一次性修订时都是 0）
    tool_calls: int = 0
    rejected_tool_calls: int = 0
    revision_trace: list[dict] = Field(default_factory=list)
    # 有没有照要求写：逐项比对结果；用例没标要求时为空
    adherence: list[dict] = Field(default_factory=list)
    attributes: Optional[dict] = None
    expects: bool = False  # 用例标了要求；没正常完成时据此算“要求没满足”
    # 写旋律时参考的民歌，以及和参考旋律最长相同音程片段的占比（查照抄）
    references: list[str] = Field(default_factory=list)
    reference_overlap: Optional[float] = None
    # 一次写多稿时（--best-of N）：写了几稿，以及最好和最差两稿组成的偏好对
    candidates: int = 1
    preference: Optional[dict] = None
    # 结构：phrase_score 对所有做法都算（乐句结尾、小节衔接、开头）；form_score 只有曲式流水线才有
    phrase_score: Optional[float] = None
    form_score: Optional[float] = None
    critique_fixes: Optional[int] = None
    # 大模型评审给最终结果的打分（每项 1 到 5）和评审自己的用量；没开评审时为空
    judge: Optional[dict] = None
    judge_usage: dict[str, int] = Field(default_factory=dict)


class EvalError(BaseModel):
    """调用没成功的一次尝试。写进 errors.jsonl，不计入通过率。"""

    case_id: str
    rep: int
    kind: str
    message: str
    usage: dict[str, int] = Field(default_factory=dict)
    latency_s: float


Outcome = Union[CaseResult, EvalError]


def load_cases(path: Path) -> list[EvalCase]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    cases = [EvalCase.model_validate(item) for item in raw]
    counts = Counter(case.id for case in cases)
    duplicates = sorted(case_id for case_id, n in counts.items() if n > 1)
    if duplicates:
        raise ValueError(f"duplicate case ids: {', '.join(duplicates)}")
    for case in cases:
        case.to_request()  # 写错的调性、小节数在这里就报出来，而不是跑到一半
    return cases


# ---------- 跑用例 ----------


def run_case(
    case: EvalCase,
    rep: int,
    make_backend: BackendFactory,
    *,
    max_revisions: int = 2,
    output_dir: Path = Path("outputs/eval"),
    reviser: str = "agent",
    judge: Optional[BackendFactory] = None,
    options: Optional[WorkflowOptions] = None,
    best_of: int = 1,
) -> Outcome:
    options = options or WorkflowOptions(reviser=reviser)
    backend = make_backend()
    request = case.to_request(max_revisions=max_revisions, seed=rep)
    started = time.perf_counter()

    def failed(status: str, detail: str) -> CaseResult:
        return CaseResult(
            case_id=case.id,
            rep=rep,
            prompt=case.prompt,
            tags=case.tags,
            instrument=case.instrument,
            status=status,
            first_pass=False,
            final_pass=False,
            backend=backend.name,
            served_models=sorted(getattr(backend, "served_models", ())),
            usage=dict(getattr(backend, "usage", {})),
            latency_s=round(time.perf_counter() - started, 2),
            detail=detail,
            expects=case.expect is not None,
        )

    # 一次写 best_of 稿（借自 NotaGen 的 CLaMP-DPO：多写几稿、按评分挑最好的，好坏两稿存成偏好对）。
    # 排序：先看规则是否通过，再看满足了多少要求，再看评审均分，最后看错误数。
    candidates: list[tuple[tuple, object, dict, dict]] = []
    last_error: Optional[LLMError] = None
    for index in range(max(1, best_of)):
        attempt = request if index == 0 else request.model_copy(update={"seed": request.seed * 1000 + index})
        try:
            response = compose(attempt, backend=backend, output_dir=output_dir, options=options)
        except LLMError as exc:
            if exc.kind not in MODEL_FAILURES:
                return EvalError(
                    case_id=case.id,
                    rep=rep,
                    kind=exc.kind,
                    message=str(exc),
                    usage=dict(getattr(backend, "usage", {})),
                    latency_s=round(time.perf_counter() - started, 2),
                )
            last_error = exc
            continue
        except Exception as exc:  # noqa: BLE001
            # 工作流自己崩了：对调用方来说就是这次作曲失败，所以计入通过率，不藏起来。
            last_error = LLMError(f"{type(exc).__name__}: {exc}", kind="crash")
            continue
        adherence_part = _adherence(case, response)
        judge_part = _judge(judge, case, response)
        met = sum(c["passed"] for c in adherence_part["adherence"])
        judged = (judge_part.get("judge") or {}).get("mean", 0.0)
        rank = (response.validation.passed, met, judged, -len(response.validation.errors))
        candidates.append((rank, response, adherence_part, judge_part))

    if not candidates:
        assert last_error is not None
        return failed(last_error.kind, str(last_error))

    candidates.sort(key=lambda c: c[0], reverse=True)
    _, response, adherence_part, judge_part = candidates[0]
    judge_usage = Counter()
    for *_, part in candidates:
        judge_usage.update(part.get("judge_usage", {}))
    if judge_part:
        judge_part = {**judge_part, "judge_usage": dict(judge_usage)}
    preference = None
    if len(candidates) > 1 and candidates[0][0] != candidates[-1][0]:
        worst_rank, worst = candidates[-1][0], candidates[-1][1]
        preference = {
            "case_id": case.id,
            "rep": rep,
            "prompt": case.prompt,
            "chosen": {"rank": list(candidates[0][0]), "plan": response.plan.model_dump(), "melody": response.melody.model_dump()},
            "rejected": {"rank": list(worst_rank), "plan": worst.plan.model_dump(), "melody": worst.melody.model_dump()},
        }

    first, last, plan = response.history[0], response.history[-1], response.plan
    return CaseResult(
        case_id=case.id,
        rep=rep,
        prompt=case.prompt,
        tags=case.tags,
        instrument=case.instrument,
        status="ok",
        first_pass=first.passed,
        final_pass=response.validation.passed,
        revisions=response.revisions,
        first_failed_rules=first.rules_failed,
        final_failed_rules=last.rules_failed,
        warnings=len(response.validation.warnings),
        metrics=response.validation.metrics,
        plan={
            "title": plan.title,
            "key": plan.key,
            "time_signature": plan.time_signature,
            "tempo_bpm": plan.tempo_bpm,
            "bars": plan.bars,
        },
        files=response.files,
        backend=response.backend,
        served_models=sorted(getattr(backend, "served_models", ())),
        usage=dict(getattr(backend, "usage", {})),
        latency_s=round(time.perf_counter() - started, 2),
        tool_calls=len(response.revision_trace),
        rejected_tool_calls=sum(1 for step in response.revision_trace if not step.ok),
        revision_trace=[step.model_dump() for step in response.revision_trace],
        references=response.references,
        reference_overlap=response.reference_overlap,
        phrase_score=_phrase_score(response),
        form_score=(response.structure or {}).get("score"),
        critique_fixes=len(response.critique.fixes) if response.critique else None,
        candidates=len(candidates),
        preference=preference,
        **adherence_part,
        **judge_part,
    )


def _judge(judge: Optional[BackendFactory], case: EvalCase, response) -> dict:
    if judge is None:
        return {}
    from composer.judge import score_piece

    critic = judge()
    try:
        scores = score_piece(
            critic,
            prompt=case.prompt,
            plan=response.plan,
            melody=response.melody,
            arrangement=response.arrangement,
            instrument=case.instrument,
        )
    except LLMError as exc:
        return {"judge": {"error": exc.kind}, "judge_usage": dict(getattr(critic, "usage", {}))}
    return {
        "judge": {**{d: getattr(scores, d).score for d in ("structure", "harmony", "rhythm", "idiom", "form", "prompt_match")}, "mean": scores.mean()},
        "judge_usage": dict(getattr(critic, "usage", {})),
    }


def _phrase_score(response) -> Optional[float]:
    from composer.form import phrase_score

    try:
        return phrase_score(response.melody, response.plan)
    except Exception:  # noqa: BLE001 - 调性解析不了之类，不影响其他指标
        return None


def success(result: "CaseResult") -> bool:
    """一次运行算成功：规则最终通过，并且标了的要求全部满足。"""
    if result.status != "ok" or not result.final_pass:
        return False
    return all(c["passed"] for c in result.adherence)


def _adherence(case: EvalCase, response) -> dict:
    attrs = adherence.extract(response.plan, response.melody)
    checks = adherence.score(case.expect, attrs) if case.expect else []
    return {
        "adherence": [c.model_dump() for c in checks],
        "attributes": attrs.model_dump(),
        "expects": case.expect is not None,
    }


def _load_results(run_dir: Path) -> list[CaseResult]:
    path = run_dir / "results.jsonl"
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [CaseResult.model_validate_json(line) for line in lines if line.strip()]


def _append(run_dir: Optional[Path], filename: str, record: BaseModel) -> None:
    if run_dir is None:
        return
    with (run_dir / filename).open("a", encoding="utf-8") as handle:
        handle.write(record.model_dump_json() + "\n")


def _progress_line(outcome: Outcome) -> str:
    if isinstance(outcome, EvalError):
        return f"{outcome.case_id} rep{outcome.rep}  ERROR {outcome.kind}: {outcome.message}"
    if outcome.status != "ok":
        return f"{outcome.case_id} rep{outcome.rep}  {outcome.status.upper()}: {outcome.detail}"
    first = "pass" if outcome.first_pass else "FAIL(" + ",".join(outcome.first_failed_rules) + ")"
    final = "pass" if outcome.final_pass else "FAIL(" + ",".join(outcome.final_failed_rules) + ")"
    return (
        f"{outcome.case_id} rep{outcome.rep}  first={first}  final={final}  "
        f"revisions={outcome.revisions}  {outcome.latency_s:.1f}s"
    )


def run_eval(
    cases: list[EvalCase],
    make_backend: BackendFactory,
    *,
    reps: int = 1,
    max_revisions: int = 2,
    workers: int = 1,
    output_dir: Path = Path("outputs/eval"),
    run_dir: Optional[Path] = None,
    reviser: str = "agent",
    judge: Optional[BackendFactory] = None,
    progress: Optional[Callable[[str], None]] = None,
    options: Optional[WorkflowOptions] = None,
    best_of: int = 1,
) -> tuple[list[CaseResult], list[EvalError]]:
    """跑完所有 (用例, 第几遍)，返回计分的结果和没计分的调用错误。

    传了 run_dir 就边跑边落盘，并跳过里面已经有结果的 (用例, 第几遍)。
    """
    order = {case.id: index for index, case in enumerate(cases)}
    results: list[CaseResult] = []
    if run_dir is not None:
        run_dir.mkdir(parents=True, exist_ok=True)
        results = [r for r in _load_results(run_dir) if r.case_id in order and r.rep < reps]
    done = {(r.case_id, r.rep) for r in results}
    todo = [(case, rep) for rep in range(reps) for case in cases if (case.id, rep) not in done]
    errors: list[EvalError] = []

    # 凭据不对时剩下的用例也一定失败，所以第一次遇到就让还没开始的用例直接跳过。
    abort = threading.Event()

    def guarded(case: EvalCase, rep: int) -> Optional[Outcome]:
        if abort.is_set():
            return None
        outcome = run_case(
            case,
            rep,
            make_backend,
            max_revisions=max_revisions,
            output_dir=output_dir,
            reviser=reviser,
            judge=judge,
            options=options,
            best_of=best_of,
        )
        if isinstance(outcome, EvalError) and outcome.kind == "credentials":
            abort.set()
        return outcome

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = [pool.submit(guarded, case, rep) for case, rep in todo]
        for finished, future in enumerate(as_completed(futures), start=1):
            outcome = future.result()
            if outcome is None:
                continue
            if progress is not None:
                progress(f"[{finished}/{len(todo)}] {_progress_line(outcome)}")
            if isinstance(outcome, EvalError):
                errors.append(outcome)
                _append(run_dir, "errors.jsonl", outcome)
            else:
                results.append(outcome)
                _append(run_dir, "results.jsonl", outcome)
                if outcome.preference is not None and run_dir is not None:
                    # 偏好对单独存一份，将来可以直接拿来做 DPO 之类的偏好训练
                    with (run_dir / "preferences.jsonl").open("a", encoding="utf-8") as handle:
                        handle.write(json.dumps(outcome.preference, ensure_ascii=False) + "\n")

    results.sort(key=lambda r: (r.rep, order[r.case_id]))
    return results, errors


# ---------- 汇总 ----------


def wilson(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """比例的 Wilson 置信区间（默认 95%）。样本少时比正态近似靠谱。"""
    if total == 0:
        return (0.0, 1.0)
    p = successes / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def _rate(successes: int, total: int) -> dict:
    low, high = wilson(successes, total)
    return {
        "count": successes,
        "total": total,
        "rate": round(successes / total, 4) if total else None,
        "ci95": [round(low, 4), round(high, 4)],
    }


def summarize(results: list[CaseResult], errors: list[EvalError]) -> dict:
    total = len(results)
    completed = [r for r in results if r.status == "ok"]
    needed_revision = [r for r in completed if not r.first_pass]

    by_tag: dict[str, dict] = {}
    for tag in dict.fromkeys(tag for r in results for tag in r.tags):
        tagged = [r for r in results if tag in r.tags]
        scored = [r for r in tagged if r.adherence]
        by_tag[tag] = {
            "cases": len(tagged),
            "first_pass_rate": round(sum(r.first_pass for r in tagged) / len(tagged), 4),
            "final_pass_rate": round(sum(r.final_pass for r in tagged) / len(tagged), 4),
            "adherence_rate": (
                round(sum(all(c["passed"] for c in r.adherence) for r in scored) / len(scored), 4) if scored else None
            ),
        }

    metric_names = sorted({name for r in completed for name in r.metrics})
    mean_metrics = {
        name: round(statistics.fmean(r.metrics[name] for r in completed if name in r.metrics), 4)
        for name in metric_names
    }
    # 有没有照要求写：每项要求单独算准确率；"all" 是一个用例的全部要求都满足
    adherence_rows: dict[str, list[bool]] = {}
    partial_rows: dict[str, list[bool]] = {}
    all_met: list[bool] = []
    for r in completed:
        if not r.adherence:
            continue
        all_met.append(all(c["passed"] for c in r.adherence))
        for c in r.adherence:
            adherence_rows.setdefault(c["attribute"], []).append(c["passed"])
            partial_rows.setdefault(c["attribute"], []).append(c["passed"] or c.get("partial", False))
    # 没正常完成的用例（拒答、截断、崩溃）如果标了要求，算全部没满足
    all_met += [False for r in results if r.status != "ok" and r.expects]
    adherence_summary = {
        "all": _rate(sum(all_met), len(all_met)),
        "by_attribute": {
            name: {**_rate(sum(rows), len(rows)), "partial_rate": round(sum(partial_rows[name]) / len(rows), 4)}
            for name, rows in adherence_rows.items()
        },
    }

    # 端到端：pass@k 是同一用例 k 次里至少一次成功，pass^k 是 k 次全部成功（衡量稳定性）
    by_case: dict[str, list[bool]] = {}
    for r in results:
        by_case.setdefault(r.case_id, []).append(success(r))
    k = max((len(v) for v in by_case.values()), default=0)
    full = [v for v in by_case.values() if len(v) == k]
    trajectory = {
        "k": k,
        "pass_at_k": _rate(sum(any(v) for v in full), len(full)),
        "pass_all_k": _rate(sum(all(v) for v in full), len(full)),
        "single_run": _rate(sum(sum(v) for v in full), sum(len(v) for v in full)),
    }
    steps = [step for r in results for step in r.revision_trace]
    trajectory["tool_calls"] = len(steps)
    trajectory["tool_error_rate"] = round(sum(not st["ok"] for st in steps) / len(steps), 4) if steps else None
    trajectory["finish_rejected"] = sum(1 for st in steps if st["tool"] == "finish" and not st["ok"])
    phrase = [r.phrase_score for r in completed if r.phrase_score is not None]
    forms = [r.form_score for r in completed if r.form_score is not None]
    structure_summary = {
        "phrase_score": round(statistics.fmean(phrase), 4) if phrase else None,
        "form_score": round(statistics.fmean(forms), 4) if forms else None,
        "critiques_with_fixes": sum(1 for r in completed if r.critique_fixes),
    }

    judged = [r.judge for r in completed if r.judge and "mean" in r.judge]
    judge_summary = (
        {key: round(statistics.fmean(j[key] for j in judged), 3) for key in judged[0]} | {"pieces": len(judged)}
        if judged
        else None
    )
    judge_usage = Counter()
    for r in results:
        judge_usage.update(r.judge_usage)

    usage = Counter()
    for record in [*results, *errors]:
        usage.update(record.usage)
    latencies = [r.latency_s for r in results]

    return {
        "cases": total,
        "errors": len(errors),
        "first_pass": _rate(sum(r.first_pass for r in results), total),
        "final_pass": _rate(sum(r.final_pass for r in results), total),
        "rescue": _rate(sum(r.final_pass for r in needed_revision), len(needed_revision)),
        "mean_revisions": round(statistics.fmean(r.revisions for r in results), 3) if results else None,
        "tool_calls": sum(r.tool_calls for r in results),
        "rejected_tool_calls": sum(r.rejected_tool_calls for r in results),
        "status_counts": dict(Counter(r.status for r in results)),
        "first_failed_rules": dict(Counter(rule for r in results for rule in r.first_failed_rules).most_common()),
        "final_failed_rules": dict(Counter(rule for r in results for rule in r.final_failed_rules).most_common()),
        "mean_metrics": mean_metrics,
        "adherence": adherence_summary,
        "judge": judge_summary,
        "trajectory": trajectory,
        "structure": structure_summary,
        "judge_usage": dict(judge_usage),
        "by_tag": by_tag,
        "usage": {key: usage.get(key, 0) for key in ("calls", "input_tokens", "output_tokens")},
        "latency_s": {
            "mean": round(statistics.fmean(latencies), 2) if latencies else None,
            "median": round(statistics.median(latencies), 2) if latencies else None,
            "max": round(max(latencies), 2) if latencies else None,
        },
        "backends": sorted({r.backend for r in results}),
        "served_models": sorted({model for r in results for model in r.served_models}),
        "error_kinds": dict(Counter(e.kind for e in errors)),
    }


def _pct(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def _rate_text(rate: dict) -> str:
    if not rate["total"]:
        return "n/a"
    low, high = rate["ci95"]
    return f"{rate['count']}/{rate['total']} = {_pct(rate['rate'])} (95% CI {low * 100:.1f}-{high * 100:.1f}%)"


def headline(summary: dict) -> str:
    rescue = summary["rescue"]
    rescued = f"{rescue['count']}/{rescue['total']}" if rescue["total"] else "none needed"
    return (
        f"first-draft pass {_rate_text(summary['first_pass'])} | "
        f"final pass {_rate_text(summary['final_pass'])} | "
        f"rescued by revision {rescued} | uncounted errors {summary['errors']}"
        + (f" | all requirements met {_rate_text(summary['adherence']['all'])}" if summary.get("adherence", {}).get("all", {}).get("total") else "")
    )


def render_report(summary: dict, results: list[CaseResult], errors: list[EvalError], meta: dict) -> str:
    """Markdown 报告。"""
    lines = [
        f"# 评测报告：{meta.get('name', '')}",
        "",
        f"- 后端：{', '.join(summary['backends']) or meta.get('backend', '')}",
        f"- 用例：{meta.get('case_count', '?')} 个，每个跑 {meta.get('reps', 1)} 遍，"
        f"最多修订 {meta.get('max_revisions', '?')} 次，修订方式 {meta.get('reviser', 'oneshot')}",
        f"- 时间：{meta.get('started_at', '')}",
    ]
    if summary["served_models"]:
        lines.append(f"- 实际应答的模型：{', '.join(summary['served_models'])}")
    lines += [
        "",
        "## 结论",
        "",
        "| 指标 | 结果 |",
        "| --- | --- |",
        f"| 第一稿通过率 | {_rate_text(summary['first_pass'])} |",
        f"| 修订后通过率 | {_rate_text(summary['final_pass'])} |",
        f"| 第一稿没过、经修订通过 | {_rate_text(summary['rescue'])} |",
        f"| 平均修订次数 | {summary['mean_revisions']} |",
        f"| 修订 Agent 工具调用 | {summary.get('tool_calls', 0)} 次，其中被工具拒绝 {summary.get('rejected_tool_calls', 0)} 次 |",
        f"| 没计分的调用错误 | {summary['errors']} |",
        "",
        "通过率的分母是全部计分的用例；拒答、输出被截断、输出不合结构、工作流崩溃都算没通过。"
        "限流、断网、凭据问题不计分。",
    ]

    not_ok = {k: v for k, v in summary["status_counts"].items() if k != "ok"}
    if not_ok:
        lines += ["", "没有正常完成的用例：" + "，".join(f"{k} {v} 个" for k, v in not_ok.items()) + "。"]

    if summary["first_failed_rules"]:
        lines += ["", "## 第一稿没过的规则", "", "| 规则 | 用例数 |", "| --- | --- |"]
        lines += [f"| `{rule}` | {count} |" for rule, count in summary["first_failed_rules"].items()]
    if summary["final_failed_rules"]:
        lines += ["", "## 修订后仍没过的规则", "", "| 规则 | 用例数 |", "| --- | --- |"]
        lines += [f"| `{rule}` | {count} |" for rule, count in summary["final_failed_rules"].items()]

    adh = summary.get("adherence") or {}
    if adh.get("all", {}).get("total"):
        lines += [
            "",
            "## 有没有照要求写",
            "",
            f"全部要求都满足的用例：{_rate_text(adh['all'])}",
            "",
            "| 要求 | 满足 | 关系大小调也算对（CKD 口径） |",
            "| --- | --- | --- |",
        ]
        lines += [
            f"| `{name}` | {_rate_text(row)} | {_pct(row['partial_rate'])} |"
            for name, row in adh["by_attribute"].items()
        ]
        lines += [
            "",
            "`key`、`mode` 看的是规划节点写下的调性；`key_detected`、`mode_detected` 是 music21 从旋律的音里分析出来的调性"
            "（短旋律分析噪声大，`key_detected` 以要求的调在前两个候选里为准）。",
        ]

    if summary.get("judge"):
        j = summary["judge"]
        lines += [
            "",
            f"## 大模型评审（{j['pieces']} 首，每项 1 到 5 分）",
            "",
            "| 结构 | 和声 | 节奏 | 乐器写法 | 曲式 | 符合要求 | 平均 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
            f"| {j['structure']} | {j['harmony']} | {j['rhythm']} | {j['idiom']} | {j['form']} | {j['prompt_match']} | {j['mean']} |",
        ]

    traj = summary.get("trajectory") or {}
    if traj.get("k"):
        lines += [
            "",
            "## 端到端",
            "",
            "一次运行算成功：规则最终通过，并且标了的要求全部满足。",
            "",
            f"- 单次成功率：{_rate_text(traj['single_run'])}",
            f"- pass@{traj['k']}（{traj['k']} 次里至少一次成功）：{_rate_text(traj['pass_at_k'])}",
            f"- pass^{traj['k']}（{traj['k']} 次全部成功）：{_rate_text(traj['pass_all_k'])}",
            f"- Agent 工具调用 {traj['tool_calls']} 次，被工具拒绝的比例 {traj['tool_error_rate']}，"
            f"finish 被拒 {traj['finish_rejected']} 次",
        ]
    struct = summary.get("structure") or {}
    if struct.get("phrase_score") is not None:
        lines += ["", f"结构分（乐句结尾、小节衔接、开头，0 到 1）：{struct['phrase_score']}"]
        if struct.get("form_score") is not None:
            lines += [f"曲式检查分（0 到 1）：{struct['form_score']}；结构评审提出修改的用例 {struct['critiques_with_fixes']} 个"]

    lines += ["", "## 按标签", "", "| 标签 | 用例数 | 第一稿通过率 | 修订后通过率 | 全部要求满足 |", "| --- | --- | --- | --- | --- |"]
    lines += [
        f"| {tag} | {row['cases']} | {_pct(row['first_pass_rate'])} | {_pct(row['final_pass_rate'])} | {_pct(row.get('adherence_rate'))} |"
        for tag, row in summary["by_tag"].items()
    ]

    if summary["mean_metrics"]:
        lines += ["", "## 校验指标均值（正常完成的用例，最终稿）", "", "| 指标 | 均值 |", "| --- | --- |"]
        lines += [f"| `{name}` | {value} |" for name, value in summary["mean_metrics"].items()]

    usage, latency = summary["usage"], summary["latency_s"]
    lines += [
        "",
        "## 用量与耗时",
        "",
        f"- 大模型调用 {usage['calls']} 次，输入 {usage['input_tokens']} tokens，输出 {usage['output_tokens']} tokens",
        f"- 单个用例耗时：平均 {latency['mean']} 秒，中位数 {latency['median']} 秒，最长 {latency['max']} 秒",
        "",
        "## 逐条结果",
        "",
        "| 用例 | 遍 | 标签 | 第一稿 | 最终 | 修订 | 第一稿没过的规则 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        first = "通过" if r.first_pass else "未过"
        final = "通过" if r.final_pass else "未过"
        if r.status != "ok":
            first = final = r.status
        rules = ", ".join(f"`{rule}`" for rule in r.first_failed_rules)
        lines.append(
            f"| {r.case_id} | {r.rep} | {' '.join(r.tags)} | {first} | {final} | {r.revisions} | {rules} |"
        )

    if errors:
        lines += ["", "## 没计分的调用错误", "", "| 用例 | 遍 | 类型 | 信息 |", "| --- | --- | --- | --- |"]
        lines += [f"| {e.case_id} | {e.rep} | {e.kind} | {e.message} |" for e in errors]

    lines += [
        "",
        "## 这份评测量的是什么",
        "",
        "评分器是工作流自带的规则校验器，量的是旋律是否符合时值、音域、跳进、调内音、和弦音、"
        "终止这些规则，以及修订循环能把多少不合格的第一稿改合格。它不衡量旋律好不好听。",
        "",
    ]
    return "\n".join(lines)


# ---------- 命令行 ----------


class HybridBackend:
    """修订专项评测用：初稿由离线后端写（故意带错），修订交给另一个后端（通常是 Claude）。

    真实模型的第一稿大多直接通过，需要修订的用例太少，比不出不同修订做法的差别。
    这样每个用例都一定要修订，修订环节单独拿出来比。
    """

    DRAFT_TASKS = ("plan", "melody", "arrange", "single")

    def __init__(self, drafter, reviser) -> None:
        self.drafter, self.reviser = drafter, reviser
        self.name = f"{drafter.name}+{reviser.name}"

    @property
    def usage(self):
        return getattr(self.reviser, "usage", {})

    @property
    def served_models(self):
        return getattr(self.reviser, "served_models", set())

    def generate(self, *, task, **kwargs):
        target = self.drafter if task in self.DRAFT_TASKS else self.reviser
        return target.generate(task=task, **kwargs)

    def next_turn(self, **kwargs):
        return self.reviser.next_turn(**kwargs)


def _backend(args: argparse.Namespace) -> tuple[str, BackendFactory]:
    if args.backend == "claude":
        template = ClaudeBackend(
            model=args.model, effort=args.effort, max_cost_usd=args.max_cost, cache=not args.no_cache
        )
        if args.drafts == "scripted-flaws":
            return (
                "flawed-drafts+" + template.name.replace(":", "-"),
                lambda: HybridBackend(ScriptedBackend(inject_flaws=True), template.fresh()),
            )
        return template.name.replace(":", "-"), template.fresh
    label = "scripted-flaws" if args.flaws else "scripted"
    return label, lambda: ScriptedBackend(inject_flaws=args.flaws)


def _options(args: argparse.Namespace) -> WorkflowOptions:
    return WorkflowOptions(
        reviser=args.reviser,
        feedback=args.feedback,
        toolset=args.toolset,
        pipeline=args.pipeline,
        exemplars=args.exemplars,
    )


def _judge_factory(args: argparse.Namespace) -> Optional[BackendFactory]:
    if args.judge == "claude":
        template = ClaudeBackend(model=args.judge_model, effort="low")
        return template.fresh
    if args.judge == "scripted":
        return ScriptedBackend
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="composer.evaluate", description="Batch evaluation of the composing workflow"
    )
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES, help="用例文件（JSON 数组）")
    parser.add_argument("--backend", default="scripted", choices=["scripted", "claude"])
    parser.add_argument("--flaws", action="store_true", help="离线后端故意先写错，用来看修订循环")
    parser.add_argument("--model", help="仅 claude 后端；默认读 COMPOSER_MODEL")
    parser.add_argument("--effort", help="仅 claude 后端；默认读 COMPOSER_EFFORT")
    parser.add_argument("--reps", type=int, default=1, help="每个用例跑几遍")
    parser.add_argument("--limit", type=int, help="只跑前 N 个用例")
    parser.add_argument("--only", help="只跑这些用例，逗号分隔的 id")
    parser.add_argument("--max-revisions", type=int, default=2)
    parser.add_argument("--judge", choices=["scripted", "claude"], help="用大模型评审给每个结果打分")
    parser.add_argument("--feedback", default="rules", choices=["rules", "advice"], help="修订 Agent 看到的问题写法")
    parser.add_argument("--toolset", default="basic", choices=["basic", "analysis", "skills"], help="修订 Agent 的工具")
    parser.add_argument(
        "--pipeline", default="staged", choices=["staged", "single", "form"], help="三步流水线、一次写完、或曲式多 Agent"
    )
    parser.add_argument("--exemplars", type=int, default=0, help="写旋律前检索几段真实民歌参考（0 到 3）")
    parser.add_argument("--best-of", type=int, default=1, help="每个用例写几稿，挑最好的一稿计分")
    parser.add_argument("--max-cost", type=float, help="每个用例的费用上限（美元），用完就停")
    parser.add_argument("--no-cache", action="store_true", help="关掉提示词缓存（对比实验用）")
    parser.add_argument("--trace", type=Path, help="把链路追踪写进这个 JSONL 文件")
    parser.add_argument(
        "--drafts",
        default="same",
        choices=["same", "scripted-flaws"],
        help="scripted-flaws：初稿由离线后端故意写错，只让 --backend 做修订（修订专项评测）",
    )
    parser.add_argument("--judge-model", help="评审用的模型；应和作曲用的模型不同，避免自己给自己打分")
    parser.add_argument(
        "--reviser",
        default="agent",
        choices=["agent", "oneshot"],
        help="agent：调用工具的修订 Agent；oneshot：一次调用重写整段旋律",
    )
    parser.add_argument("--workers", type=int, default=1, help="并发跑几个用例")
    parser.add_argument("--name", help="这次评测的名字；用已有的名字会接着上次跑")
    parser.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS_DIR)
    parser.add_argument("--out", type=Path, default=Path("outputs/eval"), help="生成的乐谱文件放哪")
    parser.add_argument("--dry-run", action="store_true", help="只列出要跑什么，不调用任何后端")
    args = parser.parse_args(argv)

    cases = load_cases(args.cases)
    if args.only:
        wanted = [item.strip() for item in args.only.split(",") if item.strip()]
        unknown = sorted(set(wanted) - {case.id for case in cases})
        if unknown:
            parser.error(f"unknown case ids: {', '.join(unknown)}")
        cases = [case for case in cases if case.id in wanted]
    if args.limit is not None:
        cases = cases[: args.limit]

    attempts = len(cases) * args.reps
    low, high = attempts * BASE_CALLS, attempts * (BASE_CALLS + args.max_revisions)
    print(f"{len(cases)} cases x {args.reps} reps = {attempts} runs, {low}-{high} model calls")
    if args.dry_run:
        for case in cases:
            print(f"  {case.id:<24} {' '.join(case.tags)}")
        return 0

    if args.trace:
        from composer.observability import setup_tracing

        setup_tracing(args.trace)
    label, make_backend = _backend(args)
    name = args.name or f"{label}-{datetime.now():%Y%m%d-%H%M%S}"
    run_dir = args.results_dir / name
    meta = {
        "name": name,
        "backend": label,
        "cases_file": str(args.cases),
        "case_count": len(cases),
        "reps": args.reps,
        "max_revisions": args.max_revisions,
        "reviser": args.reviser,
        "options": vars(_options(args)),
        "best_of": args.best_of,
        "drafts": args.drafts,
        "judge": args.judge_model or args.judge,
        "workers": args.workers,
        "started_at": datetime.now().isoformat(timespec="seconds"),
    }

    results, errors = run_eval(
        cases,
        make_backend,
        reps=args.reps,
        max_revisions=args.max_revisions,
        workers=args.workers,
        output_dir=args.out,
        run_dir=run_dir,
        progress=print,
        reviser=args.reviser,
        judge=_judge_factory(args),
        options=_options(args),
        best_of=args.best_of,
    )
    summary = summarize(results, errors)
    (run_dir / "summary.json").write_text(
        json.dumps({"meta": meta, "summary": summary}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (run_dir / "report.md").write_text(render_report(summary, results, errors, meta), encoding="utf-8")

    print()
    print(headline(summary))
    print(f"report    {run_dir / 'report.md'}")
    if errors and not results:
        print(f"error: nothing was scored; first error: {errors[0].message}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
