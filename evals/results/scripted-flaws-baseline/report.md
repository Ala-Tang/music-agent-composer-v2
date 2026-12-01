# 评测报告：scripted-flaws-baseline

- 后端：scripted
- 用例：24 个，每个跑 1 遍，最多修订 2 次
- 时间：2026-11-30T22:29:59

## 结论

| 指标 | 结果 |
| --- | --- |
| 第一稿通过率 | 0/24 = 0.0% (95% CI 0.0-13.8%) |
| 修订后通过率 | 24/24 = 100.0% (95% CI 86.2-100.0%) |
| 第一稿没过、经修订通过 | 24/24 = 100.0% (95% CI 86.2-100.0%) |
| 平均修订次数 | 1.0 |
| 没计分的调用错误 | 0 |

通过率的分母是全部计分的用例；拒答、输出被截断、输出不合结构、工作流崩溃都算没通过。限流、断网、凭据问题不计分。

## 第一稿没过的规则

| 规则 | 用例数 |
| --- | --- |
| `bar_duration` | 24 |
| `no_cadence` | 24 |
| `out_of_range` | 24 |
| `leap_too_large` | 22 |

## 按标签

| 标签 | 用例数 | 第一稿通过率 | 修订后通过率 |
| --- | --- | --- | --- |
| free | 7 | 0.0% | 100.0% |
| en | 19 | 0.0% | 100.0% |
| zh | 5 | 0.0% | 100.0% |
| stress | 4 | 0.0% | 100.0% |
| partial | 11 | 0.0% | 100.0% |
| explicit | 6 | 0.0% | 100.0% |

## 校验指标均值（正常完成的用例，最终稿）

| 指标 | 均值 |
| --- | --- |
| `downbeat_chord_tone_ratio` | 0.9948 |
| `in_key_ratio` | 0.9873 |
| `max_leap_semitones` | 6.875 |
| `note_count` | 24.5417 |
| `pitch_range_semitones` | 13.5833 |
| `rest_ratio` | 0.0 |

## 用量与耗时

- 大模型调用 0 次，输入 0 tokens，输出 0 tokens
- 单个用例耗时：平均 0.23 秒，中位数 0.21 秒，最长 0.53 秒

## 逐条结果

| 用例 | 遍 | 标签 | 第一稿 | 最终 | 修订 | 第一稿没过的规则 |
| --- | --- | --- | --- | --- | --- | --- |
| waltz-violin | 0 | free en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| zh-autumn-minor | 0 | free zh | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| zh-spring-flute | 0 | free zh | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| zh-nocturne-piano | 0 | free zh | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| mysterious-flute | 0 | free en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| dramatic-voice | 0 | free en stress | 未过 | 通过 | 1 | `bar_duration`, `no_cadence`, `out_of_range` |
| showpiece-violin | 0 | free en stress | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| dance-g-major | 0 | partial en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| lullaby-voice | 0 | partial en | 未过 | 通过 | 1 | `bar_duration`, `no_cadence`, `out_of_range` |
| nocturne-12-bars | 0 | partial en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| boat-song-6-8 | 0 | partial en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| zh-lullaby | 0 | partial zh | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| sharp-key | 0 | partial en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| two-sections-16 | 0 | partial en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| two-bar-motif | 0 | partial en stress | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| fast-study | 0 | partial en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| zh-dance-6-8 | 0 | partial zh | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| cheerful-in-d-minor | 0 | partial en stress | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| march-explicit | 0 | explicit en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| jig-explicit | 0 | explicit en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| folk-tune-explicit | 0 | explicit en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| minor-waltz-explicit | 0 | explicit en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| fanfare-explicit | 0 | explicit en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| hymn-explicit | 0 | explicit en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |

## 这份评测量的是什么

评分器是工作流自带的规则校验器，量的是旋律是否符合时值、音域、跳进、调内音、和弦音、终止这些规则，以及修订循环能把多少不合格的第一稿改合格。它不衡量旋律好不好听。
