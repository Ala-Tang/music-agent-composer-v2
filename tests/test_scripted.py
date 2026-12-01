"""离线规则后端：规划的启发式、旋律生成、规则修订。"""

from __future__ import annotations

import itertools

import pytest

from composer import theory
from composer.llm import LLMError
from composer.schemas import Arrangement, ComposeRequest, CompositionPlan, Melody, Revision
from composer.scripted import ScriptedBackend, _decompose, repair
from tests.conftest import make_arrangement, make_melody

TIME_SIGNATURES = ["4/4", "3/4", "2/4", "6/8"]
INSTRUMENTS = ["violin", "flute", "piano", "voice"]


def run(backend, task, schema, **context):
    return backend.generate(task=task, schema=schema, system="", user="", context=context)


def draft(backend, request):
    plan = run(backend, "plan", CompositionPlan, request=request)
    melody = run(backend, "melody", Melody, request=request, plan=plan)
    arrangement = run(backend, "arrange", Arrangement, request=request, plan=plan, melody=melody)
    return plan, melody, arrangement


# ---------- 规划 ----------


def test_plan_reads_hints_from_the_prompt():
    backend = ScriptedBackend()
    waltz = run(backend, "plan", CompositionPlan, request=ComposeRequest(prompt="a calm waltz"))
    assert (waltz.time_signature, waltz.tempo_bpm) == ("3/4", 72)
    sad = run(backend, "plan", CompositionPlan, request=ComposeRequest(prompt="忧伤的旋律"))
    assert sad.key.endswith("minor")
    lively = run(backend, "plan", CompositionPlan, request=ComposeRequest(prompt="欢快的舞曲"))
    assert lively.tempo_bpm == 132


def test_plan_honours_fixed_request_fields():
    request = ComposeRequest(
        prompt="anything", key="Bb major", time_signature="6/8", tempo_bpm=60, bars=6
    )
    plan = run(ScriptedBackend(), "plan", CompositionPlan, request=request)
    assert (plan.key, plan.time_signature, plan.tempo_bpm, plan.bars) == ("Bb major", "6/8", 60, 6)
    assert len(plan.chord_progression) == 6
    assert sum(s.bars for s in plan.sections) == 6


def test_progression_ends_with_a_dominant_to_tonic_cadence():
    minor = run(
        ScriptedBackend(), "plan", CompositionPlan, request=ComposeRequest(prompt="x", key="A minor")
    )
    assert minor.chord_progression[-2:] == ["E", "Am"]  # 小调的属和弦用大三和弦
    major = run(
        ScriptedBackend(), "plan", CompositionPlan, request=ComposeRequest(prompt="x", key="Bb major")
    )
    assert major.chord_progression[-2:] == ["F", "Bb"]


def test_unknown_task_and_wrong_schema_raise():
    backend = ScriptedBackend()
    with pytest.raises(LLMError):
        run(backend, "nonsense", Melody, request=ComposeRequest(prompt="x"))
    with pytest.raises(LLMError):
        run(backend, "plan", Melody, request=ComposeRequest(prompt="x"))


# ---------- 旋律：大量组合下的不变量 ----------


@pytest.mark.parametrize(
    "time_signature, instrument", list(itertools.product(TIME_SIGNATURES, INSTRUMENTS))
)
def test_clean_draft_always_validates(time_signature, instrument):
    """不注入错误时，任何种子、拍号、乐器、调性下的第一稿都应直接通过校验。"""
    for seed in range(20):
        for key in ("D major", "A minor", "Bb major", "F# minor"):
            request = ComposeRequest(
                prompt="x", key=key, time_signature=time_signature, instrument=instrument, seed=seed
            )
            plan, melody, arrangement = draft(ScriptedBackend(), request)
            report = theory.validate(plan, melody, arrangement, instrument)
            assert report.passed, (seed, key, [i.message for i in report.errors])


@pytest.mark.parametrize(
    "time_signature, instrument", list(itertools.product(TIME_SIGNATURES, INSTRUMENTS))
)
def test_flawed_draft_fails_then_one_repair_fixes_it(time_signature, instrument):
    for seed in range(10):
        request = ComposeRequest(
            prompt="x", time_signature=time_signature, instrument=instrument, seed=seed
        )
        backend = ScriptedBackend(inject_flaws=True)
        plan, melody, arrangement = draft(backend, request)
        before = theory.validate(plan, melody, arrangement, instrument)
        assert {"bar_duration", "out_of_range", "no_cadence"} <= {i.rule for i in before.errors}

        revision = run(
            backend,
            "revise",
            Revision,
            request=request,
            plan=plan,
            melody=melody,
            arrangement=arrangement,
            report=before,
        )
        after = theory.validate(plan, revision.melody, arrangement, instrument)
        assert after.passed, (seed, [i.message for i in after.errors])
        assert revision.change_notes


def test_same_seed_same_melody_different_seed_different_melody():
    def melody_for(seed):
        return draft(ScriptedBackend(), ComposeRequest(prompt="x", seed=seed))[1]

    assert melody_for(3) == melody_for(3)
    assert melody_for(3) != melody_for(4)


# ---------- 修订 ----------


def test_decompose_uses_only_allowed_durations():
    assert _decompose(2.75) == [2.0, 0.75]
    assert _decompose(4.0) == [4.0]
    for quarters in range(1, 17):
        parts = _decompose(quarters * 0.25)
        assert sum(parts) == quarters * 0.25
        assert all(theory.is_allowed_duration(p) for p in parts)


def test_repair_pads_short_bars_and_trims_long_ones(plan, good_rows, arrangement):
    good_rows[0] = [("C4", 1), ("D4", 1)]  # 少两拍
    good_rows[1] = [("A4", 2), ("G4", 1), ("F4", 1), ("E4", 2)]  # 多两拍
    good_rows[2] = [("G4", 3), ("B4", 2)]  # 第二个音跨出小节
    melody = make_melody(good_rows)
    report = theory.validate(plan, melody, arrangement)
    repaired, changes = repair(plan, melody, arrangement, "violin", report)

    for bar in repaired.bars:
        assert sum(n.duration for n in bar.notes) == 4
    assert [n.pitch for n in repaired.bars[0].notes] == ["C4", "D4", "rest"]
    assert [n.pitch for n in repaired.bars[1].notes] == ["A4", "G4", "F4"]
    assert [(n.pitch, n.duration) for n in repaired.bars[2].notes] == [("G4", 3.0), ("B4", 1.0)]
    assert theory.validate(plan, repaired, arrangement).passed
    assert changes


def test_repair_fixes_bar_count_bad_pitches_and_odd_durations(plan, arrangement):
    melody = make_melody(
        [
            [("C4", 0.3), ("H9", 1), ("E4", 1), ("G4", 1)],  # 怪时值、解析不了的音
            [("A4", 4)],
        ]
    )  # 只有两小节
    report = theory.validate(plan, melody, arrangement)
    repaired, _ = repair(plan, melody, arrangement, "violin", report)
    assert len(repaired.bars) == 4
    assert theory.validate(plan, repaired, arrangement).passed


def test_repair_snaps_harmony_and_key_only_when_those_rules_failed(plan, arrangement):
    rows = [
        [("D4", 1), ("C#4", 1), ("D#4", 1), ("F#4", 1)],
        [("G4", 2), ("G#4", 1), ("A#4", 1)],
        [("A4", 1), ("B4", 1), ("D5", 2)],
        [("C5", 4)],
    ]
    melody = make_melody(rows)
    report = theory.validate(plan, melody, arrangement)
    assert {"too_chromatic", "weak_harmony"} <= {i.rule for i in report.errors}
    repaired, changes = repair(plan, melody, arrangement, "violin", report)
    after = theory.validate(plan, repaired, arrangement)
    assert after.passed
    assert after.metrics["in_key_ratio"] == 1.0
    assert after.metrics["downbeat_chord_tone_ratio"] == 1.0


def test_repair_leaves_a_valid_melody_alone(plan, good_rows, arrangement):
    melody = make_melody(good_rows)
    report = theory.validate(plan, melody, arrangement)
    repaired, changes = repair(plan, melody, make_arrangement(), "violin", report)
    assert repaired == melody
    assert changes == []
