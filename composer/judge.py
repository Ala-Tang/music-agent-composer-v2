"""大模型评审（LLM-as-judge），以及“评审靠不靠谱”的检验。

规则校验只能查确定的错（时值、音域、跳进……），查不了“旋律有没有结构”“像不像要求的风格”。
这部分交给大模型评审，但评审本身也会错，所以先检验它再用它。

评分维度借自 CoComposer（arXiv 2509.00132）的评审 Agent：旋律结构、和声、节奏、
乐器写法、曲式，再加一项“是否符合要求”。每项 1 到 5 分，带一句理由。

检验评审的方法借自 arXiv 2601.22764 用“有音乐意义的破坏”造偏好对的思路：
拿真实民歌当原版，做四种破坏，让评审在（原版，破坏版）里二选一，看它多常选对：
- shuffle_bars：打乱小节顺序（每个小节本身没变，规则校验通常还能过，考的是结构感）；
- out_of_key：三成的音升高半音，跑出调外；
- no_cadence：最后一个音改到二级音，不落主音；
- flat_contour：所有音换成主音（节奏不变，规则全过，但没有旋律可言）。
每对按 AB 和 BA 两种顺序各问一次，同时检查位置偏差：调换顺序后结论应当一致。

ABC-Eval（arXiv 2509.23350）测出大模型找乐谱错误的 F1 不到 27%，所以确定性的错误
仍然交给规则校验，评审只负责规则管不到的部分。
"""

from __future__ import annotations

import random
from typing import Literal, Optional

from pydantic import BaseModel, Field

from composer import theory
from composer.schemas import Arrangement, Bar, CompositionPlan, Melody, Note
from composer.tools import MelodyWorkspace

Dimension = Literal["structure", "harmony", "rhythm", "idiom", "form", "prompt_match"]
DIMENSIONS: tuple[str, ...] = ("structure", "harmony", "rhythm", "idiom", "form", "prompt_match")


class DimensionScore(BaseModel):
    score: int = Field(description="1 (poor) to 5 (excellent)")
    reason: str = Field(description="One short sentence")


class RubricScores(BaseModel):
    structure: DimensionScore = Field(description="Melodic structure: motifs, repetition and variation, direction")
    harmony: DimensionScore = Field(description="How well the melody fits the chords and the key")
    rhythm: DimensionScore = Field(description="Rhythmic interest and coherence")
    idiom: DimensionScore = Field(description="Whether it suits the instrument and is singable or playable")
    form: DimensionScore = Field(description="Phrasing and an ending that resolves")
    prompt_match: DimensionScore = Field(description="How well it matches what the request asked for")

    def mean(self) -> float:
        return round(sum(getattr(self, d).score for d in DIMENSIONS) / len(DIMENSIONS), 3)


class PairVerdict(BaseModel):
    better: Literal["A", "B"]
    reason: str = Field(description="One or two sentences")


JUDGE_SCORE = """You are an experienced composition teacher grading a short single-line melody. \
Score each dimension from 1 (poor) to 5 (excellent) and give one short reason per dimension. \
Judge the music itself: motifs and their development, fit with the chords, rhythm, how natural it \
is for the instrument, phrasing and the ending. For prompt_match, compare the piece with the request. \
Be strict: a melody that only repeats one note, wanders without direction, or ends unresolved \
should not score above 2 on the affected dimensions."""

JUDGE_PAIR = """You are an experienced composition teacher. You will see two versions of a short \
single-line melody, A and B, in the same key, meter and chords. Decide which one is the better \
piece of music: clearer melodic shape and phrasing, better fit with the key and chords, a \
convincing ending. The order of A and B is random; do not prefer either position. Answer A or B."""


def describe(plan: CompositionPlan, melody: Melody, arrangement: Arrangement, instrument: str) -> str:
    """给评审看的乐谱文字：每小节的和弦、和弦音和音符（就是 get_bars 工具的输出）。"""
    workspace = MelodyWorkspace(plan, melody, arrangement, instrument)
    return workspace.get_bars(1, len(melody.bars)).text


def score_piece(backend, *, prompt: str, plan, melody, arrangement, instrument: str) -> RubricScores:
    user = f"Request: {prompt}\nInstrument: {instrument}\n\n{describe(plan, melody, arrangement, instrument)}"
    return backend.generate(
        task="judge",
        schema=RubricScores,
        system=JUDGE_SCORE,
        user=user,
        context={"plan": plan, "melody": melody, "arrangement": arrangement, "instrument": instrument},
    )


def compare(backend, *, plan, a: Melody, b: Melody, arrangement, instrument: str) -> PairVerdict:
    user = (
        f"Instrument: {instrument}\n\nVersion A:\n{describe(plan, a, arrangement, instrument)}"
        f"\n\nVersion B:\n{describe(plan, b, arrangement, instrument)}"
    )
    return backend.generate(
        task="compare",
        schema=PairVerdict,
        system=JUDGE_PAIR,
        user=user,
        context={"plan": plan, "a": a, "b": b, "arrangement": arrangement, "instrument": instrument},
    )


# ---------- 破坏 ----------


def _pitched_positions(melody: Melody) -> list[tuple[int, int]]:
    return [
        (b, n)
        for b, bar in enumerate(melody.bars)
        for n, item in enumerate(bar.notes)
        if not theory.is_rest(item.pitch)
    ]


def _with_pitch(melody: Melody, changes: dict[tuple[int, int], str]) -> Melody:
    return Melody(
        bars=[
            Bar(notes=[Note(pitch=changes.get((b, n), item.pitch), duration=item.duration) for n, item in enumerate(bar.notes)])
            for b, bar in enumerate(melody.bars)
        ]
    )


def shuffle_bars(melody: Melody, plan: CompositionPlan, rng: random.Random) -> Melody:
    """打乱除最后一小节以外的小节顺序（保证确实变了）。"""
    middle = list(range(len(melody.bars) - 1))
    order = middle[:]
    while order == middle and len(middle) > 1:
        rng.shuffle(order)
    return Melody(bars=[melody.bars[i] for i in order] + [melody.bars[-1]])


def out_of_key(melody: Melody, plan: CompositionPlan, rng: random.Random, fraction: float = 0.3) -> Melody:
    positions = _pitched_positions(melody)
    chosen = rng.sample(positions, max(1, round(len(positions) * fraction)))
    changes = {}
    for b, n in chosen:
        midi = theory.parse_pitch(melody.bars[b].notes[n].pitch).midi + 1
        changes[(b, n)] = theory.midi_to_name(midi)
    return _with_pitch(melody, changes)


def no_cadence(melody: Melody, plan: CompositionPlan, rng: random.Random) -> Melody:
    key = theory.parse_key(plan.key)
    second = (key.tonic.pitchClass + 2) % 12
    b, n = _pitched_positions(melody)[-1]
    midi = theory.parse_pitch(melody.bars[b].notes[n].pitch).midi
    target = min((m for m in range(midi - 6, midi + 7) if m % 12 == second), key=lambda m: abs(m - midi))
    return _with_pitch(melody, {(b, n): theory.midi_to_name(target)})


def flat_contour(melody: Melody, plan: CompositionPlan, rng: random.Random) -> Melody:
    key = theory.parse_key(plan.key)
    positions = _pitched_positions(melody)
    first = theory.parse_pitch(melody.bars[positions[0][0]].notes[positions[0][1]].pitch).midi
    tonic = min((m for m in range(first - 6, first + 7) if m % 12 == key.tonic.pitchClass), key=lambda m: abs(m - first))
    return _with_pitch(melody, {pos: theory.midi_to_name(tonic) for pos in positions})


DEGRADATIONS = {
    "shuffle_bars": shuffle_bars,
    "out_of_key": out_of_key,
    "no_cadence": no_cadence,
    "flat_contour": flat_contour,
}


class PairResult(BaseModel):
    tune_id: str
    degradation: str
    original_first: bool  # True 表示原版放在 A
    chose_original: bool
    reason: str


def validate_judge(
    backend,
    tunes,
    *,
    degradations: Optional[list[str]] = None,
    seed: int = 0,
    instrument: str = "violin",
) -> list[PairResult]:
    """对每首曲子、每种破坏，按两种顺序各问一次评审。"""
    rng = random.Random(seed)
    results: list[PairResult] = []
    for tune in tunes:
        plan, arrangement = tune.plan(), tune.arrangement()
        for name in degradations or list(DEGRADATIONS):
            damaged = DEGRADATIONS[name](tune.melody, plan, rng)
            if damaged == tune.melody:
                continue
            for original_first in (True, False):
                a, b = (tune.melody, damaged) if original_first else (damaged, tune.melody)
                verdict = compare(backend, plan=plan, a=a, b=b, arrangement=arrangement, instrument=instrument)
                chose_original = (verdict.better == "A") == original_first
                results.append(
                    PairResult(
                        tune_id=tune.id,
                        degradation=name,
                        original_first=original_first,
                        chose_original=chose_original,
                        reason=verdict.reason,
                    )
                )
    return results


def summarize_validation(results: list[PairResult]) -> dict:
    """准确率（选中原版的比例）按破坏类型分开算；一致性是同一对在两种顺序下结论相同的比例。"""
    from composer.evaluate import _rate

    by_type: dict[str, dict] = {}
    for name in dict.fromkeys(r.degradation for r in results):
        rows = [r for r in results if r.degradation == name]
        by_type[name] = _rate(sum(r.chose_original for r in rows), len(rows))
    pairs: dict[tuple[str, str], list[PairResult]] = {}
    for r in results:
        pairs.setdefault((r.tune_id, r.degradation), []).append(r)
    complete = [v for v in pairs.values() if len(v) == 2]
    consistent = sum(v[0].chose_original == v[1].chose_original for v in complete)
    a_picks = sum((r.original_first and r.chose_original) or (not r.original_first and not r.chose_original) for r in results)
    return {
        "accuracy": _rate(sum(r.chose_original for r in results), len(results)),
        "by_degradation": by_type,
        "position_consistency": _rate(consistent, len(complete)),
        "picked_a_share": round(a_picks / len(results), 4) if results else None,
    }


# ---------- 命令行：检验评审 ----------


def render_validation(summary: dict, meta: dict) -> str:
    from composer.evaluate import _rate_text

    lines = [
        f"# 评审检验：{meta['name']}",
        "",
        f"- 评审模型：{meta['judge']}",
        f"- 原版：music21 自带民歌 {meta['tunes']} 首（各取前 8 小节），每种破坏按 AB、BA 两种顺序各问一次",
        "",
        f"**选中原版的比例：{_rate_text(summary['accuracy'])}**",
        "",
        f"调换顺序后结论一致：{_rate_text(summary['position_consistency'])}；"
        f"选 A 的比例 {summary['picked_a_share']}（没有位置偏差时应接近 0.5）",
        "",
        "| 破坏方式 | 选中原版 |",
        "| --- | --- |",
    ]
    lines += [f"| `{name}` | {_rate_text(rate)} |" for name, rate in summary["by_degradation"].items()]
    return "\n".join(lines) + "\n"


def main(argv: Optional[list[str]] = None) -> int:
    import argparse
    import json
    from datetime import datetime
    from pathlib import Path

    from composer import corpus
    from composer.llm import ClaudeBackend
    from composer.scripted import ScriptedBackend

    parser = argparse.ArgumentParser(prog="python -m composer.judge", description="检验大模型评审能不能分辨原版和破坏版")
    parser.add_argument("--backend", default="scripted", choices=["scripted", "claude"])
    parser.add_argument("--model", help="评审用的模型（claude 后端）")
    parser.add_argument("--tunes", type=int, default=10, help="用几首民歌")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--name")
    parser.add_argument("--results-dir", type=Path, default=Path("evals/judge"))
    args = parser.parse_args(argv)

    tunes = corpus.load()
    rng = random.Random(args.seed)
    picked = rng.sample(tunes, min(args.tunes, len(tunes)))
    backend = ClaudeBackend(model=args.model) if args.backend == "claude" else ScriptedBackend()
    label = backend.name.replace(":", "-")
    name = args.name or f"{label}-{datetime.now():%Y%m%d-%H%M%S}"
    run_dir = args.results_dir / name
    run_dir.mkdir(parents=True, exist_ok=True)

    print(f"{len(picked)} tunes x {len(DEGRADATIONS)} degradations x 2 orders = {len(picked) * len(DEGRADATIONS) * 2} judge calls")
    results = validate_judge(backend, picked, seed=args.seed)
    summary = summarize_validation(results)
    meta = {"name": name, "judge": backend.name, "tunes": len(picked), "usage": getattr(backend, "usage", {})}
    (run_dir / "pairs.jsonl").write_text("".join(r.model_dump_json() + "\n" for r in results), encoding="utf-8")
    (run_dir / "summary.json").write_text(json.dumps({"meta": meta, "summary": summary}, ensure_ascii=False, indent=2), encoding="utf-8")
    (run_dir / "report.md").write_text(render_validation(summary, meta), encoding="utf-8")
    print(render_validation(summary, meta))
    print(f"usage {meta['usage']}")
    return 0


if __name__ == "__main__":
    # 用 python -m 运行时本文件是 __main__，和 composer.judge 是两份模块、两套类；
    # 转到 composer.judge 里跑，离线后端返回的 PairVerdict 才是同一个类
    from composer.judge import main as _main

    raise SystemExit(_main())
