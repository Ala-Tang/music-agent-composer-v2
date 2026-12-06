"""“有没有照要求写”：属性抽取和逐项比对。"""

from __future__ import annotations

import json

from composer.adherence import Expectations, extract, score
from composer.evaluate import DEFAULT_CASES, load_cases
from tests.conftest import GOOD_ROWS, make_melody, make_plan


def by_name(checks):
    return {c.attribute: c for c in checks}


def test_extract_reads_plan_and_analyses_the_notes():
    attrs = extract(make_plan(), make_melody(GOOD_ROWS))
    assert attrs.declared_key == "C major"
    assert attrs.detected_key == "C major"
    assert attrs.detected_candidates[0] == "C major" and len(attrs.detected_candidates) == 2
    assert (attrs.time_signature, attrs.tempo_bpm, attrs.bars) == ("4/4", 100, 4)
    assert attrs.pitch_range_semitones == 14  # C4 到 D5
    assert attrs.pitch_classes_used == ["C", "D", "E", "F", "G", "A", "B"]


def test_everything_matching_passes():
    attrs = extract(make_plan(), make_melody(GOOD_ROWS))
    checks = score(
        Expectations(key="C major", mode="major", time_signature="4/4", tempo_min=90, tempo_max=110, bars=4, max_range_semitones=14),
        attrs,
    )
    assert all(c.passed for c in checks)
    assert set(by_name(checks)) == {"key", "key_detected", "mode", "mode_detected", "time_signature", "tempo", "bars", "range"}


def test_mismatches_fail_with_what_was_found():
    attrs = extract(make_plan(time_signature="4/4", tempo_bpm=140), make_melody(GOOD_ROWS))
    checks = by_name(score(Expectations(time_signature="3/4", tempo_max=100, bars=8, max_range_semitones=7), attrs))
    assert not checks["time_signature"].passed and checks["time_signature"].actual == "4/4"
    assert not checks["tempo"].passed and checks["tempo"].expected == "0-100"
    assert not checks["bars"].passed and checks["bars"].actual == "4"
    assert not checks["range"].passed


def test_relative_key_is_partial_credit_only():
    attrs = extract(make_plan(key="A minor"), make_melody(GOOD_ROWS))
    check = by_name(score(Expectations(key="C major"), attrs))["key"]
    assert not check.passed and check.partial  # 关系大小调：CKD 口径算对，CK 口径算错
    unrelated = by_name(score(Expectations(key="E major"), attrs))["key"]
    assert not unrelated.passed and not unrelated.partial


def test_enharmonic_spellings_are_the_same_key():
    attrs = extract(make_plan(key="Eb major"), make_melody(GOOD_ROWS))
    assert by_name(score(Expectations(key="D# major"), attrs))["key"].passed


def test_pitch_class_whitelist():
    attrs = extract(make_plan(), make_melody(GOOD_ROWS))
    check = by_name(score(Expectations(pitch_classes=["C", "D", "E", "G", "A"]), attrs))["pitch_classes"]
    assert not check.passed and check.actual == "also F,B"
    penta = [[("C4", 2), ("D4", 2)], [("E4", 2), ("G4", 2)], [("A4", 2), ("G4", 2)], [("C5", 4)]]
    ok = by_name(score(Expectations(pitch_classes=["C", "D", "E", "G", "A"]), extract(make_plan(), make_melody(penta))))
    assert ok["pitch_classes"].passed


def test_no_expectations_means_no_checks():
    assert score(Expectations(), extract(make_plan(), make_melody(GOOD_ROWS))) == []


def test_bundled_cases_carry_expectations_and_a_hard_set():
    cases = load_cases(DEFAULT_CASES)
    hard = [c for c in cases if "hard" in c.tags]
    assert len(hard) == 16
    for case in hard:
        # 难用例的要求只写在提示词里，不靠固定字段，考的是模型读没读懂
        assert case.expect is not None
        assert case.key is None and case.time_signature is None and case.bars is None and case.tempo_bpm is None
    raw = json.loads(DEFAULT_CASES.read_text(encoding="utf-8"))
    assert sum("expect" in c for c in raw) == 39
