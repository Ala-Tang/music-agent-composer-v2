# 评测报告：r3-staged-agent

- 后端：claude:claude-haiku-5-5
- 用例：40 个，每个跑 2 遍，最多修订 2 次，修订方式 agent
- 时间：2026-12-07T03:46:55
- 实际应答的模型：claude-haiku-5-5

## 结论

| 指标 | 结果 |
| --- | --- |
| 第一稿通过率 | 70/80 = 87.5% (95% CI 78.5-93.1%) |
| 修订后通过率 | 79/80 = 98.8% (95% CI 93.2-99.8%) |
| 第一稿没过、经修订通过 | 9/10 = 90.0% (95% CI 59.6-98.2%) |
| 平均修订次数 | 0.138 |
| 修订 Agent 工具调用 | 49 次，其中被工具拒绝 4 次 |
| 没计分的调用错误 | 0 |

通过率的分母是全部计分的用例；拒答、输出被截断、输出不合结构、工作流崩溃都算没通过。限流、断网、凭据问题不计分。

## 第一稿没过的规则

| 规则 | 用例数 |
| --- | --- |
| `leap_too_large` | 8 |
| `too_chromatic` | 1 |
| `bar_count` | 1 |

## 修订后仍没过的规则

| 规则 | 用例数 |
| --- | --- |
| `bar_count` | 1 |

## 有没有照要求写

全部要求都满足的用例：71/78 = 91.0% (95% CI 82.6-95.6%)

| 要求 | 满足 | 关系大小调也算对（CKD 口径） |
| --- | --- | --- |
| `time_signature` | 32/32 = 100.0% (95% CI 89.3-100.0%) | 100.0% |
| `mode` | 8/8 = 100.0% (95% CI 67.6-100.0%) | 100.0% |
| `mode_detected` | 7/8 = 87.5% (95% CI 52.9-97.8%) | 87.5% |
| `tempo` | 36/36 = 100.0% (95% CI 90.4-100.0%) | 100.0% |
| `key` | 44/44 = 100.0% (95% CI 92.0-100.0%) | 100.0% |
| `key_detected` | 40/44 = 90.9% (95% CI 78.8-96.4%) | 100.0% |
| `bars` | 44/44 = 100.0% (95% CI 92.0-100.0%) | 100.0% |
| `range` | 4/6 = 66.7% (95% CI 30.0-90.3%) | 66.7% |
| `pitch_classes` | 4/4 = 100.0% (95% CI 51.0-100.0%) | 100.0% |

`key`、`mode` 看的是规划节点写下的调性；`key_detected`、`mode_detected` 是 music21 从旋律的音里分析出来的调性（短旋律分析噪声大，`key_detected` 以要求的调在前两个候选里为准）。

## 大模型评审（80 首，每项 1 到 5 分）

| 结构 | 和声 | 节奏 | 乐器写法 | 曲式 | 符合要求 | 平均 |
| --- | --- | --- | --- | --- | --- | --- |
| 3.85 | 4.075 | 3.212 | 3.875 | 3.763 | 3.85 | 3.771 |

## 端到端

一次运行算成功：规则最终通过，并且标了的要求全部满足。

- 单次成功率：72/80 = 90.0% (95% CI 81.5-94.8%)
- pass@2（2 次里至少一次成功）：40/40 = 100.0% (95% CI 91.2-100.0%)
- pass^2（2 次全部成功）：32/40 = 80.0% (95% CI 65.2-89.5%)
- Agent 工具调用 49 次，被工具拒绝的比例 0.0816，finish 被拒 0 次

结构分（乐句结尾、小节衔接、开头，0 到 1）：0.8463

## 按标签

| 标签 | 用例数 | 第一稿通过率 | 修订后通过率 | 全部要求满足 |
| --- | --- | --- | --- | --- |
| free | 14 | 85.7% | 100.0% | 91.7% |
| en | 62 | 91.9% | 98.4% | 91.7% |
| zh | 18 | 72.2% | 100.0% | 88.9% |
| stress | 8 | 87.5% | 100.0% | 100.0% |
| partial | 22 | 90.9% | 100.0% | 95.5% |
| explicit | 12 | 100.0% | 100.0% | 91.7% |
| hard | 32 | 81.2% | 96.9% | 87.5% |

## 校验指标均值（正常完成的用例，最终稿）

| 指标 | 均值 |
| --- | --- |
| `downbeat_chord_tone_ratio` | 0.9977 |
| `in_key_ratio` | 0.9952 |
| `max_leap_semitones` | 9.0625 |
| `note_count` | 45.6375 |
| `pitch_range_semitones` | 16.9375 |
| `rest_ratio` | 0.0 |

## 用量与耗时

- 大模型调用 275 次，输入 169484 tokens，输出 268871 tokens
- 单个用例耗时：平均 22.18 秒，中位数 21.82 秒，最长 41.69 秒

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
| zh-lullaby | 0 | partial zh | 未过 | 通过 | 1 | `leap_too_large` |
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
| hard-five-bars | 0 | hard en | 未过 | 通过 | 1 | `leap_too_large` |
| hard-narrow-lullaby | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-pentatonic | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-exact-tempo | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-cheerful-b-minor | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-zh-d-major-6-8 | 0 | hard zh | 未过 | 通过 | 1 | `leap_too_large` |
| hard-zh-octave-a-minor | 0 | hard zh | 通过 | 通过 | 0 |  |
| hard-slow-a-flat | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-jig-e-minor | 0 | hard en | 未过 | 通过 | 1 | `leap_too_large` |
| hard-b-major | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-twelve-bars-g | 0 | hard en | 未过 | 通过 | 1 | `too_chromatic` |
| hard-zh-pentatonic | 0 | hard zh | 通过 | 通过 | 0 |  |
| hard-sixth-c-major | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-polka | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-zh-slow-c-minor | 0 | hard zh | 通过 | 通过 | 0 |  |
| waltz-violin | 1 | free en | 通过 | 通过 | 0 |  |
| zh-autumn-minor | 1 | free zh | 通过 | 通过 | 0 |  |
| zh-spring-flute | 1 | free zh | 通过 | 通过 | 0 |  |
| zh-nocturne-piano | 1 | free zh | 未过 | 通过 | 1 | `leap_too_large` |
| mysterious-flute | 1 | free en | 通过 | 通过 | 0 |  |
| dramatic-voice | 1 | free en stress | 通过 | 通过 | 0 |  |
| showpiece-violin | 1 | free en stress | 通过 | 通过 | 0 |  |
| dance-g-major | 1 | partial en | 通过 | 通过 | 0 |  |
| lullaby-voice | 1 | partial en | 通过 | 通过 | 0 |  |
| nocturne-12-bars | 1 | partial en | 通过 | 通过 | 0 |  |
| boat-song-6-8 | 1 | partial en | 通过 | 通过 | 0 |  |
| zh-lullaby | 1 | partial zh | 通过 | 通过 | 0 |  |
| sharp-key | 1 | partial en | 通过 | 通过 | 0 |  |
| two-sections-16 | 1 | partial en | 通过 | 通过 | 0 |  |
| two-bar-motif | 1 | partial en stress | 通过 | 通过 | 0 |  |
| fast-study | 1 | partial en | 通过 | 通过 | 0 |  |
| zh-dance-6-8 | 1 | partial zh | 通过 | 通过 | 0 |  |
| cheerful-in-d-minor | 1 | partial en stress | 未过 | 通过 | 1 | `leap_too_large` |
| march-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| jig-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| folk-tune-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| minor-waltz-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| fanfare-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| hymn-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| hard-key-meter-text | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-five-bars | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-narrow-lullaby | 1 | hard en | 未过 | 未过 | 2 | `bar_count` |
| hard-pentatonic | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-exact-tempo | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-cheerful-b-minor | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-zh-d-major-6-8 | 1 | hard zh | 未过 | 通过 | 1 | `leap_too_large` |
| hard-zh-octave-a-minor | 1 | hard zh | 通过 | 通过 | 0 |  |
| hard-slow-a-flat | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-jig-e-minor | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-b-major | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-twelve-bars-g | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-zh-pentatonic | 1 | hard zh | 通过 | 通过 | 0 |  |
| hard-sixth-c-major | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-polka | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-zh-slow-c-minor | 1 | hard zh | 通过 | 通过 | 0 |  |

## 这份评测量的是什么

评分器是工作流自带的规则校验器，量的是旋律是否符合时值、音域、跳进、调内音、和弦音、终止这些规则，以及修订循环能把多少不合格的第一稿改合格。它不衡量旋律好不好听。
