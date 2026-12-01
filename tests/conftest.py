"""测试共用的构造函数：一份已知合格的 C 大调四小节小曲，以及改写它的工具。"""

from __future__ import annotations

import copy

import pytest

from composer.schemas import Arrangement, Bar, CompositionPlan, Melody, Note, Section

# C 大调，4/4，和弦 C F G C。每小节首音都是和弦音，全部级进，结尾落主音。
GOOD_ROWS = [
    [("C4", 1), ("D4", 1), ("E4", 1), ("G4", 1)],
    [("A4", 2), ("G4", 1), ("F4", 1)],
    [("G4", 1), ("B4", 1), ("D5", 2)],
    [("C5", 4)],
]


def make_plan(**overrides) -> CompositionPlan:
    fields = dict(
        title="Test piece",
        key="C major",
        time_signature="4/4",
        tempo_bpm=100,
        bars=4,
        mood="plain",
        sections=[Section(name="A", bars=4)],
        chord_progression=["C", "F", "G", "C"],
    )
    fields.update(overrides)
    return CompositionPlan(**fields)


def make_melody(rows) -> Melody:
    return Melody(
        bars=[Bar(notes=[Note(pitch=p, duration=float(d)) for p, d in row]) for row in rows]
    )


def make_arrangement(chords=("C", "F", "G", "C"), pattern="block") -> Arrangement:
    return Arrangement(pattern=pattern, chords=list(chords))


@pytest.fixture
def good_rows():
    return copy.deepcopy(GOOD_ROWS)


@pytest.fixture
def plan():
    return make_plan()


@pytest.fixture
def arrangement():
    return make_arrangement()
