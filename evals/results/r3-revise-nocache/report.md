# 评测报告：r3-revise-nocache

- 后端：scripted+claude:claude-haiku-5-5
- 用例：40 个，每个跑 1 遍，最多修订 2 次，修订方式 agent
- 时间：2026-12-07T04:16:25
- 实际应答的模型：claude-haiku-5-5

## 结论

| 指标 | 结果 |
| --- | --- |
| 第一稿通过率 | 0/40 = 0.0% (95% CI 0.0-8.8%) |
| 修订后通过率 | 40/40 = 100.0% (95% CI 91.2-100.0%) |
| 第一稿没过、经修订通过 | 40/40 = 100.0% (95% CI 91.2-100.0%) |
| 平均修订次数 | 1.0 |
| 修订 Agent 工具调用 | 240 次，其中被工具拒绝 0 次 |
| 没计分的调用错误 | 0 |

通过率的分母是全部计分的用例；拒答、输出被截断、输出不合结构、工作流崩溃都算没通过。限流、断网、凭据问题不计分。

## 第一稿没过的规则

| 规则 | 用例数 |
| --- | --- |
| `bar_duration` | 40 |
| `no_cadence` | 40 |
| `out_of_range` | 40 |
| `leap_too_large` | 36 |

## 有没有照要求写

全部要求都满足的用例：21/39 = 53.8% (95% CI 38.6-68.4%)

| 要求 | 满足 | 关系大小调也算对（CKD 口径） |
| --- | --- | --- |
| `time_signature` | 12/16 = 75.0% (95% CI 50.5-89.8%) | 75.0% |
| `mode` | 4/4 = 100.0% (95% CI 51.0-100.0%) | 100.0% |
| `mode_detected` | 4/4 = 100.0% (95% CI 51.0-100.0%) | 100.0% |
| `tempo` | 14/18 = 77.8% (95% CI 54.8-91.0%) | 77.8% |
| `key` | 13/22 = 59.1% (95% CI 38.7-76.7%) | 59.1% |
| `key_detected` | 9/22 = 40.9% (95% CI 23.3-61.3%) | 54.5% |
| `bars` | 18/22 = 81.8% (95% CI 61.5-92.7%) | 81.8% |
| `range` | 2/3 = 66.7% (95% CI 20.8-93.8%) | 66.7% |
| `pitch_classes` | 0/2 = 0.0% (95% CI 0.0-65.8%) | 0.0% |

`key`、`mode` 看的是规划节点写下的调性；`key_detected`、`mode_detected` 是 music21 从旋律的音里分析出来的调性（短旋律分析噪声大，`key_detected` 以要求的调在前两个候选里为准）。

## 端到端

一次运行算成功：规则最终通过，并且标了的要求全部满足。

- 单次成功率：22/40 = 55.0% (95% CI 39.8-69.3%)
- pass@1（1 次里至少一次成功）：22/40 = 55.0% (95% CI 39.8-69.3%)
- pass^1（1 次全部成功）：22/40 = 55.0% (95% CI 39.8-69.3%)
- Agent 工具调用 240 次，被工具拒绝的比例 0.0，finish 被拒 0 次

结构分（乐句结尾、小节衔接、开头，0 到 1）：0.8088

## 按标签

| 标签 | 用例数 | 第一稿通过率 | 修订后通过率 | 全部要求满足 |
| --- | --- | --- | --- | --- |
| free | 7 | 0.0% | 100.0% | 100.0% |
| en | 31 | 0.0% | 100.0% | 50.0% |
| zh | 9 | 0.0% | 100.0% | 66.7% |
| stress | 4 | 0.0% | 100.0% | 100.0% |
| partial | 11 | 0.0% | 100.0% | 90.9% |
| explicit | 6 | 0.0% | 100.0% | 50.0% |
| hard | 16 | 0.0% | 100.0% | 12.5% |

## 校验指标均值（正常完成的用例，最终稿）

| 指标 | 均值 |
| --- | --- |
| `downbeat_chord_tone_ratio` | 1.0 |
| `in_key_ratio` | 1.0 |
| `max_leap_semitones` | 7.075 |
| `note_count` | 26.4 |
| `pitch_range_semitones` | 11.5 |
| `rest_ratio` | 0.0 |

## 用量与耗时

- 大模型调用 121 次，输入 299189 tokens，输出 46410 tokens
- 单个用例耗时：平均 7.63 秒，中位数 7.63 秒，最长 10.16 秒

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
| hard-key-meter-text | 0 | hard en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| hard-five-bars | 0 | hard en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| hard-narrow-lullaby | 0 | hard en | 未过 | 通过 | 1 | `bar_duration`, `no_cadence`, `out_of_range` |
| hard-pentatonic | 0 | hard en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| hard-exact-tempo | 0 | hard en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| hard-cheerful-b-minor | 0 | hard en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| hard-zh-d-major-6-8 | 0 | hard zh | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| hard-zh-octave-a-minor | 0 | hard zh | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| hard-slow-a-flat | 0 | hard en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| hard-jig-e-minor | 0 | hard en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| hard-b-major | 0 | hard en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| hard-twelve-bars-g | 0 | hard en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| hard-zh-pentatonic | 0 | hard zh | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| hard-sixth-c-major | 0 | hard en | 未过 | 通过 | 1 | `bar_duration`, `no_cadence`, `out_of_range` |
| hard-polka | 0 | hard en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |
| hard-zh-slow-c-minor | 0 | hard zh | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large`, `no_cadence`, `out_of_range` |

## 这份评测量的是什么

评分器是工作流自带的规则校验器，量的是旋律是否符合时值、音域、跳进、调内音、和弦音、终止这些规则，以及修订循环能把多少不合格的第一稿改合格。它不衡量旋律好不好听。
