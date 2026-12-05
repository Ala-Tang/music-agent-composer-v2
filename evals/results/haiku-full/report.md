# 评测报告：haiku-full

- 后端：claude:claude-haiku-5-5
- 用例：24 个，每个跑 1 遍，最多修订 2 次
- 时间：2026-12-06T04:54:32
- 实际应答的模型：claude-haiku-5-5

## 结论

| 指标 | 结果 |
| --- | --- |
| 第一稿通过率 | 19/24 = 79.2% (95% CI 59.5-90.8%) |
| 修订后通过率 | 23/24 = 95.8% (95% CI 79.8-99.3%) |
| 第一稿没过、经修订通过 | 4/5 = 80.0% (95% CI 37.5-96.4%) |
| 平均修订次数 | 0.25 |
| 没计分的调用错误 | 0 |

通过率的分母是全部计分的用例；拒答、输出被截断、输出不合结构、工作流崩溃都算没通过。限流、断网、凭据问题不计分。

## 第一稿没过的规则

| 规则 | 用例数 |
| --- | --- |
| `leap_too_large` | 5 |

## 修订后仍没过的规则

| 规则 | 用例数 |
| --- | --- |
| `bar_duration` | 1 |

## 按标签

| 标签 | 用例数 | 第一稿通过率 | 修订后通过率 |
| --- | --- | --- | --- |
| free | 7 | 57.1% | 85.7% |
| en | 19 | 79.0% | 94.7% |
| zh | 5 | 80.0% | 100.0% |
| stress | 4 | 75.0% | 75.0% |
| partial | 11 | 81.8% | 100.0% |
| explicit | 6 | 100.0% | 100.0% |

## 校验指标均值（正常完成的用例，最终稿）

| 指标 | 均值 |
| --- | --- |
| `downbeat_chord_tone_ratio` | 0.987 |
| `in_key_ratio` | 0.9991 |
| `max_leap_semitones` | 9.4583 |
| `note_count` | 42.875 |
| `pitch_range_semitones` | 17.1667 |
| `rest_ratio` | 0.0 |

## 用量与耗时

- 大模型调用 78 次，输入 133469 tokens，输出 92611 tokens
- 单个用例耗时：平均 19.23 秒，中位数 16.16 秒，最长 61.24 秒

## 逐条结果

| 用例 | 遍 | 标签 | 第一稿 | 最终 | 修订 | 第一稿没过的规则 |
| --- | --- | --- | --- | --- | --- | --- |
| waltz-violin | 0 | free en | 未过 | 通过 | 1 | `leap_too_large` |
| zh-autumn-minor | 0 | free zh | 未过 | 通过 | 1 | `leap_too_large` |
| zh-spring-flute | 0 | free zh | 通过 | 通过 | 0 |  |
| zh-nocturne-piano | 0 | free zh | 通过 | 通过 | 0 |  |
| mysterious-flute | 0 | free en | 通过 | 通过 | 0 |  |
| dramatic-voice | 0 | free en stress | 通过 | 通过 | 0 |  |
| showpiece-violin | 0 | free en stress | 未过 | 未过 | 2 | `leap_too_large` |
| dance-g-major | 0 | partial en | 通过 | 通过 | 0 |  |
| lullaby-voice | 0 | partial en | 通过 | 通过 | 0 |  |
| nocturne-12-bars | 0 | partial en | 未过 | 通过 | 1 | `leap_too_large` |
| boat-song-6-8 | 0 | partial en | 通过 | 通过 | 0 |  |
| zh-lullaby | 0 | partial zh | 通过 | 通过 | 0 |  |
| sharp-key | 0 | partial en | 通过 | 通过 | 0 |  |
| two-sections-16 | 0 | partial en | 通过 | 通过 | 0 |  |
| two-bar-motif | 0 | partial en stress | 通过 | 通过 | 0 |  |
| fast-study | 0 | partial en | 未过 | 通过 | 1 | `leap_too_large` |
| zh-dance-6-8 | 0 | partial zh | 通过 | 通过 | 0 |  |
| cheerful-in-d-minor | 0 | partial en stress | 通过 | 通过 | 0 |  |
| march-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |
| jig-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |
| folk-tune-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |
| minor-waltz-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |
| fanfare-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |
| hymn-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |

## 这份评测量的是什么

评分器是工作流自带的规则校验器，量的是旋律是否符合时值、音域、跳进、调内音、和弦音、终止这些规则，以及修订循环能把多少不合格的第一稿改合格。它不衡量旋律好不好听。
