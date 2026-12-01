"""乐谱渲染：伴奏织体的时值、生成的文件能被 music21 重新读回。"""

from __future__ import annotations

import itertools

import pytest
from music21 import converter, note

from composer import render, theory
from tests.conftest import make_arrangement, make_melody, make_plan

PATTERNS = ["block", "arpeggio", "bass_and_chord"]
TIME_SIGNATURES = ["4/4", "3/4", "2/4", "6/8"]


@pytest.mark.parametrize("pattern, time_signature", list(itertools.product(PATTERNS, TIME_SIGNATURES)))
def test_every_accompaniment_pattern_fills_the_bar_exactly(pattern, time_signature):
    length = theory.bar_length(time_signature)
    for symbol in ("C", "Am", "G7", "Bb", "F#dim"):
        events = render._accompaniment_bar(symbol, pattern, length, time_signature)
        assert sum(e.quarterLength for e in events) == length


def test_bass_and_chord_starts_with_a_single_bass_note():
    events = render._accompaniment_bar("Am", "bass_and_chord", 3.0, "3/4")
    assert isinstance(events[0], note.Note)
    assert events[0].pitch.midi == 36 + 9
    assert len(events) == 3


def test_unparseable_chord_becomes_a_rest():
    events = render._accompaniment_bar("???", "block", 4.0, "4/4")
    assert len(events) == 1 and isinstance(events[0], note.Rest)


def test_written_files_parse_back_with_the_right_shape(tmp_path, good_rows):
    plan = make_plan(title="Round trip")
    files = render.write_files(
        plan, make_melody(good_rows), make_arrangement(pattern="arpeggio"), "violin", tmp_path, "abc"
    )
    assert files == {"midi": "abc.mid", "musicxml": "abc.musicxml"}

    score = converter.parse(str(tmp_path / "abc.musicxml"))
    assert len(score.parts) == 2
    melody_part, accompaniment = score.parts
    assert len(melody_part.getElementsByClass("Measure")) == plan.bars
    assert len(accompaniment.getElementsByClass("Measure")) == plan.bars
    pitches = [n.pitch.midi for n in melody_part.recurse().notes]
    assert pitches == [60, 62, 64, 67, 69, 67, 65, 67, 71, 74, 72]
    # 标题写进了 <work-title> 和 <movement-title>，music21 读回后放在 bestTitle
    assert score.metadata.bestTitle == "Round trip"
    assert score.metadata.composer == "Music Agent Composer"

    midi = converter.parse(str(tmp_path / "abc.mid"))
    assert len(list(midi.recurse().notes)) > 0


def test_rests_and_bad_pitches_do_not_break_rendering(tmp_path, good_rows):
    good_rows[0] = [("rest", 1), ("H9", 1), ("E4", 1), ("G4", 1)]
    files = render.write_files(
        make_plan(), make_melody(good_rows), make_arrangement(), "flute", tmp_path, "def"
    )
    assert (tmp_path / files["midi"]).stat().st_size > 0
    assert (tmp_path / files["musicxml"]).stat().st_size > 0
