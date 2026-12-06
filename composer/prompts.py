"""各节点的提示词。

system 提示词是固定文本，说明这一步的职责和校验规则；
会变化的内容（请求、规划、旋律、校验问题）都以 JSON 放在 user 消息里。
"""

from __future__ import annotations

import json

from composer import theory
from composer.schemas import (
    Arrangement,
    ComposeRequest,
    CompositionPlan,
    Melody,
    ValidationReport,
)

_CHORD_VOCABULARY = (
    "Chord symbols are a root (A-G, optionally # or b) followed by a quality: "
    "nothing for major, m, dim, aug, sus2, sus4, 6, m6, 7, maj7, m7, dim7 or m7b5."
)

PLANNER = f"""You are the planning step of a music composition pipeline. A user describes a \
short piece; you decide its key, metre, tempo, length, sections and harmony. Later steps write \
the melody and accompaniment from your plan, and a rule-based checker validates the result, so \
the plan has to be internally consistent.

Requirements:
- key is "<tonic> major" or "<tonic> minor", for example "D minor" or "Bb major".
- time_signature is one of 4/4, 3/4, 2/4, 6/8.
- bars is between 2 and 32.
- chord_progression has exactly one chord symbol per bar and ends on the tonic chord. \
{_CHORD_VOCABULARY}
- The bar counts of the sections add up to bars.
- Any of key, time_signature, tempo_bpm or bars that the request already fixes must be copied \
unchanged."""

MELODY = """You are the melody step of a music composition pipeline. Write a single-line melody \
for the given instrument that follows the plan.

Format: `bars` has one entry per bar of the plan. Each note has a `pitch` in scientific notation \
(C4 is middle C; use # and b for accidentals; "rest" for a rest) and a `duration` in quarter \
notes, chosen from 0.25, 0.5, 0.75, 1, 1.5, 2, 3, 4.

A rule-based checker rejects the melody unless all of the following hold:
- every bar's durations add up to exactly the bar length given in the input;
- every pitch lies within the instrument range given in the input;
- the melody stays in the key (a few chromatic notes are tolerated; in minor the raised 6th and \
7th count as in key);
- the first note of most bars is a tone of that bar's chord;
- no leap between consecutive notes is larger than an octave;
- the last note is the tonic.

Within those limits, make it musical: a clear contour, some rhythmic variety, and motifs that \
return across sections."""

ARRANGER = f"""You are the arrangement step of a music composition pipeline. Choose the \
accompaniment texture and confirm the harmony for the melody you are given.

- pattern: "block" holds one chord per bar (hymn-like); "arpeggio" plays flowing eighth notes; \
"bass_and_chord" puts a bass note on the first beat and chords on the others (suits waltzes and \
dances).
- chords: exactly one chord symbol per bar. Normally keep the plan's progression and change a \
chord only where the melody clearly implies a different one. The last chord is the tonic chord. \
{_CHORD_VOCABULARY}"""

REVISER = """You are the revision step of a music composition pipeline. A rule-based checker \
found problems in the melody. Return the complete corrected melody.

Fix every issue whose severity is "error". Fix warnings when doing so does not hurt the line. \
Change as little as possible elsewhere so the piece keeps its character.

The same checker runs again on your result with these rules: every bar's durations add up to \
the bar length; durations come from 0.25, 0.5, 0.75, 1, 1.5, 2, 3, 4; every pitch is inside the \
instrument range; the melody stays in the key; the first note of most bars is a tone of that \
bar's chord; no leap exceeds an octave; the last note is the tonic.

In change_notes, say briefly what you changed."""


REVISER_AGENT = """You are the revision step of a music composition pipeline, working with tools \
on a draft melody. A rule-based checker found the problems listed in the first message.

Work like this: read the bars that have errors with get_bars, rewrite only those bars with \
replace_bar, run check_melody to see what is left, and call finish once no errors remain. \
Changing one bar can create a new problem at the boundary with its neighbour (for example a \
leap of more than an octave into the next bar), so read the neighbouring bars too and check \
again after editing. Fix warnings only when it is easy and does not hurt the line. Keep the \
rest of the melody as it is so the piece keeps its character.

The checker's rules: every bar's durations add up to the bar length; durations come from 0.25, \
0.5, 0.75, 1, 1.5, 2, 3, 4; every pitch is inside the instrument range; most notes are in the \
key; the first note of most bars is a tone of that bar's chord; no leap between consecutive \
notes exceeds 12 semitones, including across bar lines; the last note is the tonic."""


def reviser_agent_user(
    request: ComposeRequest,
    plan: CompositionPlan,
    arrangement: Arrangement,
    report: ValidationReport,
    issues_text: str = "",
) -> str:
    """第一条消息只给约束和问题清单，不给整段旋律：要看哪几个小节，让 Agent 自己去查。

    issues_text 是按反馈方式（规则编号或可读建议）写好的问题清单；不给就用规则编号。
    """
    from composer.tools import format_issues

    return (
        _dump(
            {
                **_constraints(plan, request.instrument),
                "key": plan.key,
                "time_signature": plan.time_signature,
                "bars": plan.bars,
                "chords": arrangement.chords,
            }
        )
        + "\n\nProblems found by the checker:\n"
        + (issues_text or format_issues(report))
    )


def _dump(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _constraints(plan: CompositionPlan, instrument: str) -> dict:
    low, high = theory.INSTRUMENT_RANGES[instrument]
    return {
        "instrument": instrument,
        "instrument_range": [theory.midi_to_name(low), theory.midi_to_name(high)],
        "bar_length_in_quarter_notes": theory.bar_length(plan.time_signature),
    }


def planner_user(request: ComposeRequest, memory: str = "") -> str:
    fixed = request.model_dump(
        include={"key", "time_signature", "tempo_bpm", "bars"}, exclude_none=True
    )
    text = _dump({"request": request.prompt, "instrument": request.instrument, "fixed": fixed})
    return f"{text}\n\n{memory}" if memory else text


def melody_user(request: ComposeRequest, plan: CompositionPlan, exemplars: str = "") -> str:
    text = _dump(
        {
            "request": request.prompt,
            **_constraints(plan, request.instrument),
            "plan": plan.model_dump(),
        }
    )
    return f"{text}\n\n{exemplars}" if exemplars else text


SINGLE = """You are a composer. In one step, plan and write a short piece from the user's request: \
the plan (title, key, time signature, tempo, number of bars, mood, sections, one chord symbol per \
bar), a single-line melody, and an accompaniment pattern with one chord per bar.

Read the request carefully: if it names a key, meter, tempo, length or range, follow it exactly. \
Values under "fixed" must be used as given.

The melody must follow these rules: every bar's durations add up to the bar length; durations \
come from 0.25, 0.5, 0.75, 1, 1.5, 2, 3, 4; every pitch is inside the instrument range; most \
notes are in the key; the first note of most bars is a tone of that bar's chord; no leap between \
consecutive notes exceeds an octave; the last note is the tonic. Keys look like "D minor" or \
"Bb major"; time signatures are one of 4/4, 3/4, 2/4, 6/8; pitches look like "C4", "F#5", "Bb3"."""


def single_user(request: ComposeRequest) -> str:
    fixed = request.model_dump(
        include={"key", "time_signature", "tempo_bpm", "bars"}, exclude_none=True
    )
    low, high = theory.INSTRUMENT_RANGES[request.instrument]
    return _dump(
        {
            "request": request.prompt,
            "instrument": request.instrument,
            "instrument_range": [theory.midi_to_name(low), theory.midi_to_name(high)],
            "fixed": fixed,
        }
    )


def arranger_user(request: ComposeRequest, plan: CompositionPlan, melody: Melody) -> str:
    return _dump(
        {"request": request.prompt, "plan": plan.model_dump(), "melody": melody.model_dump()}
    )


def reviser_user(
    request: ComposeRequest,
    plan: CompositionPlan,
    melody: Melody,
    arrangement: Arrangement,
    report: ValidationReport,
) -> str:
    return _dump(
        {
            **_constraints(plan, request.instrument),
            "key": plan.key,
            "chords": arrangement.chords,
            "melody": melody.model_dump(),
            "issues": [issue.model_dump(exclude_none=True) for issue in report.issues],
        }
    )
