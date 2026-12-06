# 评测报告：offline-adherence

- 后端：scripted
- 用例：40 个，每个跑 1 遍，最多修订 2 次，修订方式 agent
- 时间：2026-12-06T23:02:48

## 结论

| 指标 | 结果 |
| --- | --- |
| 第一稿通过率 | 40/40 = 100.0% (95% CI 91.2-100.0%) |
| 修订后通过率 | 40/40 = 100.0% (95% CI 91.2-100.0%) |
| 第一稿没过、经修订通过 | n/a |
| 平均修订次数 | 0.0 |
| 修订 Agent 工具调用 | 0 次，其中被工具拒绝 0 次 |
| 没计分的调用错误 | 0 |

通过率的分母是全部计分的用例；拒答、输出被截断、输出不合结构、工作流崩溃都算没通过。限流、断网、凭据问题不计分。

## 有没有照要求写

全部要求都满足的用例：17/39 = 43.6% (95% CI 29.3-59.0%)

| 要求 | 满足 | 关系大小调也算对（CKD 口径） |
| --- | --- | --- |
| `time_signature` | 12/16 = 75.0% (95% CI 50.5-89.8%) | 75.0% |
| `mode` | 4/4 = 100.0% (95% CI 51.0-100.0%) | 100.0% |
| `mode_detected` | 1/4 = 25.0% (95% CI 4.6-69.9%) | 25.0% |
| `tempo` | 14/18 = 77.8% (95% CI 54.8-91.0%) | 77.8% |
| `key` | 13/22 = 59.1% (95% CI 38.7-76.7%) | 59.1% |
| `key_detected` | 7/22 = 31.8% (95% CI 16.4-52.7%) | 50.0% |
| `bars` | 18/22 = 81.8% (95% CI 61.5-92.7%) | 81.8% |
| `range` | 3/3 = 100.0% (95% CI 43.9-100.0%) | 100.0% |
| `pitch_classes` | 0/2 = 0.0% (95% CI 0.0-65.8%) | 0.0% |

`key`、`mode` 看的是规划节点写下的调性；`key_detected`、`mode_detected` 是 music21 从旋律的音里分析出来的调性（短旋律分析噪声大，`key_detected` 以要求的调在前两个候选里为准）。

## 按标签

| 标签 | 用例数 | 第一稿通过率 | 修订后通过率 | 全部要求满足 |
| --- | --- | --- | --- | --- |
| free | 7 | 100.0% | 100.0% | 50.0% |
| en | 31 | 100.0% | 100.0% | 46.7% |
| zh | 9 | 100.0% | 100.0% | 33.3% |
| stress | 4 | 100.0% | 100.0% | 100.0% |
| partial | 11 | 100.0% | 100.0% | 81.8% |
| explicit | 6 | 100.0% | 100.0% | 50.0% |
| hard | 16 | 100.0% | 100.0% | 12.5% |

## 校验指标均值（正常完成的用例，最终稿）

| 指标 | 均值 |
| --- | --- |
| `downbeat_chord_tone_ratio` | 1.0 |
| `in_key_ratio` | 1.0 |
| `max_leap_semitones` | 3.85 |
| `note_count` | 24.325 |
| `pitch_range_semitones` | 8.4 |
| `rest_ratio` | 0.0 |

## 用量与耗时

- 大模型调用 0 次，输入 0 tokens，输出 0 tokens
- 单个用例耗时：平均 0.16 秒，中位数 0.14 秒，最长 0.33 秒

## 逐条结果

| 用例 | 遍 | 标签 | 第一稿 | 最终 | 修订 | 第一稿没过的规则 |
| --- | --- | --- | --- | --- | --- | --- |
| waltz-violin | 0 | free en | 通过 | 通过 | 0 |  |
| zh-autumn-minor | 0 | free zh | 通过 | 通过 | 0 |  |
| zh-spring-flute | 0 | free zh | 通过 | 通过 | 0 |  |
| zh-nocturne-piano | 0 | free zh | 通过 | 通过 | 0 |  |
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
| zh-dance-6-8 | 0 | partial zh | 通过 | 通过 | 0 |  |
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
