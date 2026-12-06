---
name: song-form
description: How to give a short melody a clear form - repeated and varied sections (A A' B A), motif reuse and contrast - and how to repair a section that should repeat or contrast. Use when a structure critic reports repeat or contrast problems, or when a request asks for sections, a refrain, or a return of the opening.
metadata:
  author: music-agent-composer
  version: "1.0"
---

# Song form

Short melodies are clearer when their sections relate to each other:

- **A**: the opening idea, built on one motif (a rhythm plus a contour, one or two bars long).
- **A (repeat)**: the same bars again. Exact repeats make the piece easy to remember.
- **A' (varied repeat)**: same rhythm and first half, a different ending (often changing the cadence from open to closed).
- **B (contrast)**: a different register, rhythm or direction. It should not copy A.

## Repairing a repeat

1. Read the original section and the section that should repeat it (`get_bars`).
2. For an exact repeat, copy the original bars note for note into the repeat.
3. For a varied repeat, copy the first half and rewrite only the last bar or two, keeping the rhythm.
4. Fix the cadence last (see the cadence-writing skill), so the copy ends the way its own section requires.

## Repairing a contrast

1. Change at least two of: register (move up or down a third or more), rhythm (longer or shorter values), direction (falling instead of rising).
2. Keep the key and the chords, so the contrast does not break the rules.

## Check

The critic's form report shows repeated sections with high similarity (exact repeat at least 0.9, variation at least 0.5) and different sections below 0.7.
