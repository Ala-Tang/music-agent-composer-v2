"""大模型评审：评分结构、四种破坏、评审检验的统计，以及评测脚本里的评审打分。全部离线。"""

from __future__ import annotations

import random

from composer import corpus
from composer.evaluate import load_cases, run_eval, summarize, DEFAULT_CASES
from composer.judge import (
    DEGRADATIONS,
    DIMENSIONS,
    PairResult,
    compare,
    describe,
    score_piece,
    summarize_validation,
    validate_judge,
)
from composer import theory
from composer.scripted import ScriptedBackend
from tests.conftest import GOOD_ROWS, make_arrangement, make_melody, make_plan


def test_corpus_tunes_fit_the_project_format():
    tunes = corpus.load()
    assert len(tunes) >= 300
    assert {t.time_signature for t in tunes} == {"4/4", "3/4", "2/4", "6/8"}
    for tune in tunes[:40]:
        assert len(tune.melody.bars) == 8 and len(tune.chords) == 8
        length = theory.bar_length(tune.time_signature)
        assert all(abs(sum(n.duration for n in bar.notes) - length) < 1e-6 for bar in tune.melody.bars)
        theory.parse_key(tune.key)


def test_chords_follow_the_notes():
    melody = make_melody([[("C4", 2), ("E4", 2)], [("F4", 2), ("A4", 2)], [("G4", 2), ("B4", 2)], [("C5", 4)]])
    assert corpus.choose_chords(melody, "C major") == ["C", "F", "G", "C"]


def test_degradations_change_what_they_should():
    plan, melody = make_plan(), make_melody(GOOD_ROWS)
    rng = random.Random(0)
    shuffled = DEGRADATIONS["shuffle_bars"](melody, plan, rng)
    assert shuffled != melody and shuffled.bars[-1] == melody.bars[-1]
    assert sorted(b.model_dump_json() for b in shuffled.bars) == sorted(b.model_dump_json() for b in melody.bars)

    cadence = DEGRADATIONS["no_cadence"](melody, plan, rng)
    assert cadence.bars[-1].notes[-1].pitch == "D5"

    flat = DEGRADATIONS["flat_contour"](melody, plan, rng)
    assert {n.pitch for b in flat.bars for n in b.notes} == {"C4"}
    assert [n.duration for b in flat.bars for n in b.notes] == [n.duration for b in melody.bars for n in b.notes]

    sharpened = DEGRADATIONS["out_of_key"](melody, plan, rng)
    changed = [(a.pitch, b.pitch) for x, y in zip(melody.bars, sharpened.bars) for a, b in zip(x.notes, y.notes) if a != b]
    assert len(changed) == 3  # 11 个音的三成
    assert all(theory.parse_pitch(b).midi - theory.parse_pitch(a).midi == 1 for a, b in changed)


def test_describe_gives_the_judge_chords_and_notes():
    text = describe(make_plan(), make_melody(GOOD_ROWS), make_arrangement(), "violin")
    assert text.startswith("key C major, 4/4") and "bar 4: chord C" in text


def test_score_and_compare_go_through_the_backend():
    plan, arrangement = make_plan(), make_arrangement()
    good = make_melody(GOOD_ROWS)
    scores = score_piece(ScriptedBackend(), prompt="x", plan=plan, melody=good, arrangement=arrangement, instrument="violin")
    assert all(1 <= getattr(scores, d).score <= 5 for d in DIMENSIONS)
    bad = DEGRADATIONS["out_of_key"](good, plan, random.Random(1))
    assert compare(ScriptedBackend(), plan=plan, a=bad, b=good, arrangement=arrangement, instrument="violin").better == "B"


def test_validation_runs_both_orders_and_summarizes():
    tunes = corpus.load()[:3]
    results = validate_judge(ScriptedBackend(), tunes, degradations=["out_of_key", "flat_contour"])
    assert len(results) == 3 * 2 * 2
    assert {r.original_first for r in results} == {True, False}
    summary = summarize_validation(results)
    assert summary["accuracy"]["total"] == 12
    assert set(summary["by_degradation"]) == {"out_of_key", "flat_contour"}
    assert summary["position_consistency"]["total"] == 6


def test_position_bias_is_detected():
    # 永远选 A 的评审：一半对一半错，而且两种顺序下结论从不一致
    rows = []
    for tune in ("t1", "t2"):
        for first in (True, False):
            rows.append(PairResult(tune_id=tune, degradation="x", original_first=first, chose_original=first, reason=""))
    summary = summarize_validation(rows)
    assert summary["accuracy"]["rate"] == 0.5
    assert summary["position_consistency"]["count"] == 0
    assert summary["picked_a_share"] == 1.0


def test_evaluation_can_attach_judge_scores(tmp_path):
    cases = load_cases(DEFAULT_CASES)[:2]
    results, _ = run_eval(cases, ScriptedBackend, output_dir=tmp_path, judge=ScriptedBackend)
    assert all(set(r.judge) == set(DIMENSIONS) | {"mean"} for r in results)
    summary = summarize(results, [])
    assert summary["judge"]["pieces"] == 2 and 1 <= summary["judge"]["mean"] <= 5
