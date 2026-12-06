---
name: leap-recovery
description: How to repair leaps larger than an octave in a melody, including leaps across bar lines, without breaking bar durations or the cadence. Use when the checker reports leap_too_large or when a replace_bar creates a new leap next to the edited bar.
metadata:
  author: music-agent-composer
  version: "1.0"
---

# Leap recovery

A leap is the distance between two consecutive pitched notes. The checker rejects any leap above 12 semitones, including the jump from the last note of one bar to the first note of the next.

## Steps

1. Read the bar with the leap **and both neighbours** (`get_bars` with start = bar - 1, end = bar + 1). Most failed repairs fix one side of a bar line and create a new leap on the other side.
2. Decide which note is the outlier: usually the one that is far from the notes around it, not the one in the middle of a stepwise line.
3. Move the outlier by an octave toward its neighbour. This keeps the pitch class, so the key, the chord tones and the cadence stay correct.
4. If an octave move would leave the instrument range, replace the outlier with the nearest chord tone of that bar instead.
5. Keep every duration exactly as it was. Rewriting a bar's rhythm while fixing pitches is the most common way to introduce a `bar_duration` error.
6. After a big leap that you keep (up to an octave), move in the opposite direction by step: that "recovery" is what makes a leap sound intentional.

## Check

Call `check_melody` after editing. If a new leap appears at the next bar line, repeat step 1 for that bar.
