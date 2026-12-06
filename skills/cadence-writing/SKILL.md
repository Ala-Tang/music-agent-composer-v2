---
name: cadence-writing
description: How to end a phrase or a piece convincingly - authentic cadences on the tonic and half cadences on the dominant - and how to approach the final note. Use when the checker reports no_cadence or cadence_weak, or when a structure critic asks a section to end open or closed.
metadata:
  author: music-agent-composer
  version: "1.0"
---

# Cadence writing

A cadence is how a phrase ends. Two kinds matter here:

| Kind | Last note | Sounds |
|---|---|---|
| Authentic (closed) | The tonic of the key | Finished. The last section of a piece must end this way. |
| Half (open) | The root, third or fifth of the dominant chord (V) | Like a question; good for the end of a first phrase. |

In C major the tonic is C and the dominant chord is G-B-D. In A minor the tonic is A and the dominant chord is E-G#-B.

## Steps

1. Find the last pitched note of the phrase (`get_bars` on the phrase's last bar).
2. For an authentic cadence, change it to the tonic in the nearest octave; for a half cadence, to the nearest dominant chord tone.
3. Approach the final note by step from above or below (scale degree 2 to 1, or 7 to 1). A leap straight into the final note sounds abrupt.
4. Give the final note a long duration (half note or longer) if the bar allows, and keep the bar's total duration unchanged.
5. The bar's chord should agree: an authentic cadence sits on the tonic chord, a half cadence on the dominant chord.

## Check

`check_melody` must show no `no_cadence` error. For structure fixes, the critic's form report should show the section's cadence as ok.
