# 评测报告：exp-opus-40

- 后端：claude:claude-opus-5-5
- 用例：40 个，每个跑 1 遍，最多修订 2 次，修订方式 agent
- 时间：2026-12-06T23:46:29
- 实际应答的模型：claude-opus-5-5

## 结论

| 指标 | 结果 |
| --- | --- |
| 第一稿通过率 | 38/40 = 95.0% (95% CI 83.5-98.6%) |
| 修订后通过率 | 40/40 = 100.0% (95% CI 91.2-100.0%) |
| 第一稿没过、经修订通过 | 2/2 = 100.0% (95% CI 34.2-100.0%) |
| 平均修订次数 | 0.05 |
| 修订 Agent 工具调用 | 8 次，其中被工具拒绝 0 次 |
| 没计分的调用错误 | 0 |

通过率的分母是全部计分的用例；拒答、输出被截断、输出不合结构、工作流崩溃都算没通过。限流、断网、凭据问题不计分。

## 第一稿没过的规则

| 规则 | 用例数 |
| --- | --- |
| `leap_too_large` | 2 |

## 有没有照要求写

全部要求都满足的用例：37/39 = 94.9% (95% CI 83.1-98.6%)

| 要求 | 满足 | 关系大小调也算对（CKD 口径） |
| --- | --- | --- |
| `time_signature` | 16/16 = 100.0% (95% CI 80.6-100.0%) | 100.0% |
| `mode` | 4/4 = 100.0% (95% CI 51.0-100.0%) | 100.0% |
| `mode_detected` | 3/4 = 75.0% (95% CI 30.1-95.4%) | 75.0% |
| `tempo` | 18/18 = 100.0% (95% CI 82.4-100.0%) | 100.0% |
| `key` | 22/22 = 100.0% (95% CI 85.1-100.0%) | 100.0% |
| `key_detected` | 21/22 = 95.5% (95% CI 78.2-99.2%) | 100.0% |
| `bars` | 22/22 = 100.0% (95% CI 85.1-100.0%) | 100.0% |
| `range` | 3/3 = 100.0% (95% CI 43.9-100.0%) | 100.0% |
| `pitch_classes` | 2/2 = 100.0% (95% CI 34.2-100.0%) | 100.0% |

`key`、`mode` 看的是规划节点写下的调性；`key_detected`、`mode_detected` 是 music21 从旋律的音里分析出来的调性（短旋律分析噪声大，`key_detected` 以要求的调在前两个候选里为准）。

## 按标签

| 标签 | 用例数 | 第一稿通过率 | 修订后通过率 | 全部要求满足 |
| --- | --- | --- | --- | --- |
| free | 7 | 85.7% | 100.0% | 83.3% |
| en | 31 | 100.0% | 100.0% | 96.7% |
| zh | 9 | 77.8% | 100.0% | 88.9% |
| stress | 4 | 100.0% | 100.0% | 100.0% |
| partial | 11 | 90.9% | 100.0% | 90.9% |
| explicit | 6 | 100.0% | 100.0% | 100.0% |
| hard | 16 | 100.0% | 100.0% | 100.0% |

## 校验指标均值（正常完成的用例，最终稿）

| 指标 | 均值 |
| --- | --- |
| `downbeat_chord_tone_ratio` | 1.0 |
| `in_key_ratio` | 0.9991 |
| `max_leap_semitones` | 7.975 |
| `note_count` | 45.15 |
| `pitch_range_semitones` | 15.325 |
| `rest_ratio` | 0.0145 |

## 用量与耗时

- 大模型调用 126 次，输入 203636 tokens，输出 69373 tokens
- 单个用例耗时：平均 18.33 秒，中位数 17.13 秒，最长 37.16 秒

## 逐条结果

| 用例 | 遍 | 标签 | 第一稿 | 最终 | 修订 | 第一稿没过的规则 |
| --- | --- | --- | --- | --- | --- | --- |
| waltz-violin | 0 | free en | 通过 | 通过 | 0 |  |
| zh-autumn-minor | 0 | free zh | 通过 | 通过 | 0 |  |
| zh-spring-flute | 0 | free zh | 通过 | 通过 | 0 |  |
| zh-nocturne-piano | 0 | free zh | 未过 | 通过 | 1 | `leap_too_large` |
| mysterious-flute | 0 | free en | 通过 | 通过 | 0 |  |
| dramatic-voice | 0 | free en stress | 通过 | 通过 | 0 |  |
| showpiece-violin | 0 | free en stress | 通过 | 通过 | 0 |  |
| dance-g-major | 0 | partial en | 通过 | 通过 | 0 |  |
| lullaby-voice | 0 | partial en | 通过 | 通过 | 0 |  |
| nocturne-12-bars | 0 | partial en | 通过 | 通过 | 0 |  |
| boat-song-6-8 | 0 | partial en | 通过 | 通过 | 0 |  |
| zh-lullaby | 0 | partial zh | 通过 | 通过 | 0 |  |
| sharp-key | 0 | partial en | 通过 | 通过 | 0 |  |
| two-sections-16 | 0 | partial en | 通过 | 通过 | 0 |  |
| two-bar-motif | 0 | partial en stress | 通过 | 通过 | 0 |  |
| fast-study | 0 | partial en | 通过 | 通过 | 0 |  |
| zh-dance-6-8 | 0 | partial zh | 未过 | 通过 | 1 | `leap_too_large` |
| cheerful-in-d-minor | 0 | partial en stress | 通过 | 通过 | 0 |  |
| march-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |
| jig-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |
| folk-tune-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |
| minor-waltz-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |
| fanfare-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |
| hymn-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |
| hard-key-meter-text | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-five-bars | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-narrow-lullaby | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-pentatonic | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-exact-tempo | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-cheerful-b-minor | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-zh-d-major-6-8 | 0 | hard zh | 通过 | 通过 | 0 |  |
| hard-zh-octave-a-minor | 0 | hard zh | 通过 | 通过 | 0 |  |
| hard-slow-a-flat | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-jig-e-minor | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-b-major | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-twelve-bars-g | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-zh-pentatonic | 0 | hard zh | 通过 | 通过 | 0 |  |
| hard-sixth-c-major | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-polka | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-zh-slow-c-minor | 0 | hard zh | 通过 | 通过 | 0 |  |

## 这份评测量的是什么

评分器是工作流自带的规则校验器，量的是旋律是否符合时值、音域、跳进、调内音、和弦音、终止这些规则，以及修订循环能把多少不合格的第一稿改合格。它不衡量旋律好不好听。
