"""乐理解析与规则校验。"""

from __future__ import annotations

import pytest

from composer import theory
from tests.conftest import make_arrangement, make_melody, make_plan


def rules(report, severity=None):
    return {i.rule for i in report.issues if severity is None or i.severity == severity}


# ---------- 解析 ----------


@pytest.mark.parametrize(
    "name, midi",
    [("C4", 60), ("Bb3", 58), ("F#5", 78), ("b4", 71), ("bb4", 70), ("G3", 55), ("A0", 21)],
)
def test_parse_pitch(name, midi):
    assert theory.parse_pitch(name).midi == midi


@pytest.mark.parametrize("name", ["H2", "C", "", "C#", "4C", "Cx4"])
def test_parse_pitch_rejects_garbage(name):
    with pytest.raises(theory.TheoryError):
        theory.parse_pitch(name)


def test_midi_to_name_round_trips():
    for midi in range(21, 109):
        assert theory.parse_pitch(theory.midi_to_name(midi)).midi == midi


def test_parse_key():
    assert theory.parse_key("Bb major").tonic.pitchClass == 10
    key = theory.parse_key("f# minor")
    assert (key.tonic.pitchClass, key.mode) == (6, "minor")
    with pytest.raises(theory.TheoryError):
        theory.parse_key("H major")
    with pytest.raises(theory.TheoryError):
        theory.parse_key("C")


def test_minor_scale_allows_raised_sixth_and_seventh():
    pcs = theory.scale_pitch_classes(theory.parse_key("A minor"))
    assert {6, 8} <= pcs  # F# 和 G#
    assert 1 not in pcs  # C# 仍然是调外音


def test_tonic_chord_symbol():
    assert theory.tonic_chord_symbol(theory.parse_key("A minor")) == "Am"
    assert theory.tonic_chord_symbol(theory.parse_key("Bb major")) == "Bb"


@pytest.mark.parametrize(
    "symbol, root, pcs",
    [
        ("C", 0, {0, 4, 7}),
        ("Am", 9, {9, 0, 4}),
        ("G7", 7, {7, 11, 2, 5}),
        ("Bb", 10, {10, 2, 5}),
        ("F#dim", 6, {6, 9, 0}),
        ("C/E", 0, {0, 4, 7}),
        ("Dm7b5", 2, {2, 5, 8, 0}),
    ],
)
def test_parse_chord(symbol, root, pcs):
    chord = theory.parse_chord(symbol)
    assert chord.root_pc == root
    assert chord.pitch_classes == pcs


@pytest.mark.parametrize("symbol", ["Cfoo", "H", "", "m7"])
def test_parse_chord_rejects_garbage(symbol):
    with pytest.raises(theory.TheoryError):
        theory.parse_chord(symbol)


def test_bar_length():
    assert theory.bar_length("4/4") == 4
    assert theory.bar_length("3/4") == 3
    assert theory.bar_length("2/4") == 2
    assert theory.bar_length("6/8") == 3
    with pytest.raises(theory.TheoryError):
        theory.bar_length("5/4")


# ---------- 校验 ----------


def test_good_melody_passes_with_no_issues(plan, good_rows, arrangement):
    report = theory.validate(plan, make_melody(good_rows), arrangement)
    assert report.passed
    assert report.issues == []
    assert report.metrics["in_key_ratio"] == 1.0
    assert report.metrics["downbeat_chord_tone_ratio"] == 1.0
    assert report.metrics["max_leap_semitones"] == 4.0
    assert report.metrics["note_count"] == 11.0


def test_bar_duration_error_names_the_bar(plan, good_rows, arrangement):
    good_rows[1].append(("F4", 1))
    report = theory.validate(plan, make_melody(good_rows), arrangement)
    assert not report.passed
    issue = next(i for i in report.issues if i.rule == "bar_duration")
    assert issue.bar == 2
    assert "5" in issue.message and "4" in issue.message


def test_invalid_duration(plan, good_rows, arrangement):
    good_rows[0] = [("C4", 0.3), ("D4", 0.7), ("E4", 1), ("G4", 2)]
    report = theory.validate(plan, make_melody(good_rows), arrangement)
    assert "invalid_duration" in rules(report, "error")


def test_out_of_range_depends_on_instrument(plan, good_rows, arrangement):
    good_rows[0][1] = ("C3", 1)  # 低于小提琴的 G3
    melody = make_melody(good_rows)
    assert "out_of_range" in rules(theory.validate(plan, melody, arrangement, "violin"), "error")
    assert "out_of_range" not in rules(theory.validate(plan, melody, arrangement, "piano"))


def test_leap_larger_than_an_octave(plan, good_rows, arrangement):
    good_rows[0] = [("C4", 1), ("E5", 1), ("D5", 1), ("C5", 1)]
    good_rows[1] = [("A4", 2), ("G4", 1), ("F4", 1)]
    report = theory.validate(plan, make_melody(good_rows), arrangement)
    issue = next(i for i in report.issues if i.rule == "leap_too_large")
    assert issue.bar == 1
    assert report.metrics["max_leap_semitones"] == 16.0


def test_an_exact_octave_leap_is_allowed(plan, good_rows, arrangement):
    good_rows[0] = [("C4", 1), ("C5", 1), ("B4", 1), ("A4", 1)]
    report = theory.validate(plan, make_melody(good_rows), arrangement)
    assert "leap_too_large" not in rules(report)


def test_last_note_must_resolve(plan, good_rows, arrangement):
    good_rows[3] = [("D5", 4)]
    report = theory.validate(plan, make_melody(good_rows), arrangement)
    assert "no_cadence" in rules(report, "error")


def test_ending_on_the_third_is_only_a_warning(plan, good_rows, arrangement):
    good_rows[3] = [("E5", 4)]
    report = theory.validate(plan, make_melody(good_rows), arrangement)
    assert report.passed
    assert "cadence_weak" in rules(report, "warning")


def test_too_chromatic(plan, good_rows, arrangement):
    good_rows[0] = [("C4", 1), ("C#4", 1), ("D#4", 1), ("F#4", 1)]
    report = theory.validate(plan, make_melody(good_rows), arrangement)
    assert "too_chromatic" in rules(report, "error")
    assert "out_of_key" in rules(report, "warning")


def test_single_chromatic_note_is_only_a_warning(plan, good_rows, arrangement):
    good_rows[0][2] = ("Eb4", 1)
    report = theory.validate(plan, make_melody(good_rows), arrangement)
    assert report.passed
    warning = next(i for i in report.issues if i.rule == "out_of_key")
    assert warning.bar == 1 and "Eb4" in warning.message


def test_weak_harmony_when_bars_start_off_the_chord(plan, arrangement):
    rows = [
        [("D4", 1), ("C4", 1), ("E4", 1), ("G4", 1)],  # C 和弦，首音 D
        [("G4", 2), ("A4", 1), ("F4", 1)],  # F 和弦，首音 G
        [("A4", 1), ("B4", 1), ("D5", 2)],  # G 和弦，首音 A
        [("C5", 4)],
    ]
    report = theory.validate(plan, make_melody(rows), arrangement)
    assert "weak_harmony" in rules(report, "error")
    assert report.metrics["downbeat_chord_tone_ratio"] == 0.25


def test_bar_starting_with_a_rest_is_not_counted_as_a_downbeat(plan, good_rows, arrangement):
    good_rows[1] = [("rest", 1), ("A4", 1), ("G4", 1), ("F4", 1)]
    report = theory.validate(plan, make_melody(good_rows), arrangement)
    assert report.passed
    assert report.metrics["rest_ratio"] == round(1 / 16, 4)


def test_bar_and_chord_count_mismatch(plan, good_rows):
    report = theory.validate(plan, make_melody(good_rows[:3]), make_arrangement(["C", "F", "C"]))
    assert {"bar_count", "chord_count"} <= rules(report, "error")


def test_unparseable_chord_and_pitch(plan, good_rows):
    good_rows[0][1] = ("H4", 1)
    report = theory.validate(
        plan, make_melody(good_rows), make_arrangement(["C", "Fwhat", "G", "C"])
    )
    assert {"pitch_parse", "chord_parse"} <= rules(report, "error")


def test_empty_bar_and_no_notes(plan, arrangement):
    rows = [[], [("rest", 4)], [("rest", 4)], [("rest", 4)]]
    report = theory.validate(plan, make_melody(rows), arrangement)
    assert {"empty_bar", "no_notes"} <= rules(report, "error")


def test_invalid_plan_is_reported_not_raised(good_rows, arrangement):
    report = theory.validate(make_plan(key="H major"), make_melody(good_rows), arrangement)
    assert not report.passed
    assert rules(report) == {"plan_invalid"}


def test_too_many_rests_warning(plan, arrangement):
    rows = [[("C4", 1), ("rest", 3)], [("A4", 1), ("rest", 3)], [("G4", 1), ("rest", 3)], [("C5", 1), ("rest", 3)]]
    report = theory.validate(plan, make_melody(rows), arrangement)
    assert "too_many_rests" in rules(report, "warning")
