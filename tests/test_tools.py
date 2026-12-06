"""修订 Agent 的工具：读草稿、改草稿、复查、交卷，以及各种错误参数的处理。"""

from __future__ import annotations

from composer.tools import TOOL_SPECS, MelodyWorkspace
from tests.conftest import make_melody


def workspace(plan, arrangement, rows, instrument="violin"):
    return MelodyWorkspace(plan, make_melody(rows), arrangement, instrument)


def test_tool_specs_are_strict_and_closed():
    names = [spec["name"] for spec in TOOL_SPECS]
    assert names == ["get_bars", "replace_bar", "check_melody", "finish"]
    for spec in TOOL_SPECS:
        schema = spec["input_schema"]
        assert spec["strict"] is True
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) == set(schema["properties"])


def test_workspace_edits_a_copy(plan, arrangement, good_rows):
    original = make_melody(good_rows)
    ws = MelodyWorkspace(plan, original, arrangement, "violin")
    ws.run("replace_bar", {"bar": 4, "notes": [{"pitch": "C4", "duration": 4}]})
    assert original.bars[3].notes[0].pitch == "C5"
    assert ws.melody.bars[3].notes[0].pitch == "C4"


def test_get_bars_shows_notes_midi_chord_tones_and_fill(plan, arrangement, good_rows):
    good_rows[1] = [("A4", 2), ("G4", 1)]  # 少一拍
    result = workspace(plan, arrangement, good_rows).run("get_bars", {"start": 1, "end": 2})
    assert not result.is_error
    assert "bar 1: chord C (tones C, E, G); fills the bar; C4(60)/1" in result.text
    assert "bar 2: chord F" in result.text and "adds up to 3" in result.text


def test_get_bars_rejects_bad_ranges(plan, arrangement, good_rows):
    ws = workspace(plan, arrangement, good_rows)
    assert ws.run("get_bars", {"start": 0, "end": 2}).is_error
    assert ws.run("get_bars", {"start": 1, "end": 9}).is_error
    assert ws.run("get_bars", {"start": 3, "end": 2}).is_error


def test_replace_bar_rejects_invalid_input_and_leaves_the_draft_alone(plan, arrangement, good_rows):
    ws = workspace(plan, arrangement, good_rows)
    before = ws.melody.model_copy(deep=True)
    cases = [
        {"bar": 2, "notes": [{"pitch": "H4", "duration": 4}]},  # 音高写错
        {"bar": 2, "notes": [{"pitch": "C4", "duration": 0.3}, {"pitch": "C4", "duration": 3.7}]},
        {"bar": 2, "notes": [{"pitch": "C4", "duration": 3}]},  # 不够一小节
        {"bar": 7, "notes": [{"pitch": "C4", "duration": 4}]},  # 小节号越界
        {"bar": 2, "notes": []},
    ]
    for tool_input in cases:
        result = ws.run("replace_bar", tool_input)
        assert result.is_error, tool_input
    assert ws.melody == before
    assert ws.edits == 0
    assert "not one of" not in ws.run("replace_bar", cases[1]).text  # 说的是不允许，不是 Python 报错
    assert "durations add up to 3" in ws.run("replace_bar", cases[2]).text


def test_replace_bar_reports_errors_next_to_the_edit(plan, arrangement, good_rows):
    ws = workspace(plan, arrangement, good_rows)
    # 第 2 小节结尾放一个很低的音，和第 3 小节开头 G4 之间跳了两个八度
    result = ws.run(
        "replace_bar",
        {"bar": 2, "notes": [{"pitch": "A4", "duration": 2}, {"pitch": "G4", "duration": 1}, {"pitch": "F3", "duration": 1}]},
    )
    assert not result.is_error
    assert "leap_too_large (bar 2)" in result.text or "leap_too_large (bar 3)" in result.text
    assert ws.edits == 1
    assert ws.melody.bars[1].notes[-1].pitch == "F3"


def test_replace_bar_accepts_rests(plan, arrangement, good_rows):
    ws = workspace(plan, arrangement, good_rows)
    result = ws.run(
        "replace_bar",
        {"bar": 2, "notes": [{"pitch": "A4", "duration": 2}, {"pitch": "Rest", "duration": 2}]},
    )
    assert not result.is_error
    assert ws.melody.bars[1].notes[1].pitch == "rest"


def test_check_melody_and_finish(plan, arrangement, good_rows):
    good_rows[3] = [("D5", 4)]  # 不落主音，也不在主三和弦里
    ws = workspace(plan, arrangement, good_rows)

    check = ws.run("check_melody", {})
    assert check.text.startswith("1 error(s) remain") and "no_cadence (bar 4)" in check.text

    refused = ws.run("finish", {"summary": "done"})
    assert refused.is_error and not refused.finished
    assert "no_cadence" in refused.text

    ws.run("replace_bar", {"bar": 4, "notes": [{"pitch": "C5", "duration": 4}]})
    assert ws.run("check_melody", {}).text.startswith("PASSED")
    accepted = ws.run("finish", {"summary": "ended on the tonic"})
    assert accepted.finished and not accepted.is_error
    assert accepted.text == "accepted: ended on the tonic"


def test_unknown_tool_and_bad_arguments_are_errors_not_exceptions(plan, arrangement, good_rows):
    ws = workspace(plan, arrangement, good_rows)
    unknown = ws.run("delete_everything", {})
    assert unknown.is_error and "available" in unknown.text
    missing = ws.run("get_bars", {"start": 1})
    assert missing.is_error and missing.text.startswith("bad arguments for get_bars")
