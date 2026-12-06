# 评测报告：r3-form-skills

- 后端：claude:claude-haiku-5-5
- 用例：40 个，每个跑 2 遍，最多修订 2 次，修订方式 agent
- 时间：2026-12-07T04:05:26
- 实际应答的模型：claude-haiku-5-5

## 结论

| 指标 | 结果 |
| --- | --- |
| 第一稿通过率 | 64/80 = 80.0% (95% CI 70.0-87.3%) |
| 修订后通过率 | 80/80 = 100.0% (95% CI 95.4-100.0%) |
| 第一稿没过、经修订通过 | 16/16 = 100.0% (95% CI 80.6-100.0%) |
| 平均修订次数 | 0.325 |
| 修订 Agent 工具调用 | 332 次，其中被工具拒绝 1 次 |
| 没计分的调用错误 | 0 |

通过率的分母是全部计分的用例；拒答、输出被截断、输出不合结构、工作流崩溃都算没通过。限流、断网、凭据问题不计分。

## 第一稿没过的规则

| 规则 | 用例数 |
| --- | --- |
| `leap_too_large` | 12 |
| `bar_duration` | 3 |
| `weak_harmony` | 1 |
| `too_chromatic` | 1 |

## 有没有照要求写

全部要求都满足的用例：70/78 = 89.7% (95% CI 81.0-94.7%)

| 要求 | 满足 | 关系大小调也算对（CKD 口径） |
| --- | --- | --- |
| `time_signature` | 32/32 = 100.0% (95% CI 89.3-100.0%) | 100.0% |
| `mode` | 8/8 = 100.0% (95% CI 67.6-100.0%) | 100.0% |
| `mode_detected` | 7/8 = 87.5% (95% CI 52.9-97.8%) | 87.5% |
| `tempo` | 36/36 = 100.0% (95% CI 90.4-100.0%) | 100.0% |
| `key` | 44/44 = 100.0% (95% CI 92.0-100.0%) | 100.0% |
| `key_detected` | 41/44 = 93.2% (95% CI 81.8-97.7%) | 95.5% |
| `bars` | 44/44 = 100.0% (95% CI 92.0-100.0%) | 100.0% |
| `range` | 2/6 = 33.3% (95% CI 9.7-70.0%) | 33.3% |
| `pitch_classes` | 4/4 = 100.0% (95% CI 51.0-100.0%) | 100.0% |

`key`、`mode` 看的是规划节点写下的调性；`key_detected`、`mode_detected` 是 music21 从旋律的音里分析出来的调性（短旋律分析噪声大，`key_detected` 以要求的调在前两个候选里为准）。

## 大模型评审（80 首，每项 1 到 5 分）

| 结构 | 和声 | 节奏 | 乐器写法 | 曲式 | 符合要求 | 平均 |
| --- | --- | --- | --- | --- | --- | --- |
| 3.837 | 3.95 | 3.212 | 3.663 | 3.65 | 3.875 | 3.698 |

## 端到端

一次运行算成功：规则最终通过，并且标了的要求全部满足。

- 单次成功率：72/80 = 90.0% (95% CI 81.5-94.8%)
- pass@2（2 次里至少一次成功）：39/40 = 97.5% (95% CI 87.1-99.6%)
- pass^2（2 次全部成功）：33/40 = 82.5% (95% CI 68.0-91.2%)
- Agent 工具调用 332 次，被工具拒绝的比例 0.003，finish 被拒 1 次

结构分（乐句结尾、小节衔接、开头，0 到 1）：0.842
曲式检查分（0 到 1）：0.9875；结构评审提出修改的用例 10 个

## 按标签

| 标签 | 用例数 | 第一稿通过率 | 修订后通过率 | 全部要求满足 |
| --- | --- | --- | --- | --- |
| free | 14 | 71.4% | 100.0% | 91.7% |
| en | 62 | 79.0% | 100.0% | 93.3% |
| zh | 18 | 83.3% | 100.0% | 77.8% |
| stress | 8 | 87.5% | 100.0% | 100.0% |
| partial | 22 | 77.3% | 100.0% | 100.0% |
| explicit | 12 | 91.7% | 100.0% | 91.7% |
| hard | 32 | 81.2% | 100.0% | 81.2% |

## 校验指标均值（正常完成的用例，最终稿）

| 指标 | 均值 |
| --- | --- |
| `downbeat_chord_tone_ratio` | 0.9724 |
| `in_key_ratio` | 0.9927 |
| `max_leap_semitones` | 9.375 |
| `note_count` | 47.9375 |
| `pitch_range_semitones` | 17.4875 |
| `rest_ratio` | 0.0005 |

## 用量与耗时

- 大模型调用 663 次，输入 233522 tokens，输出 473013 tokens
- 单个用例耗时：平均 32.0 秒，中位数 28.95 秒，最长 75.42 秒

## 逐条结果

| 用例 | 遍 | 标签 | 第一稿 | 最终 | 修订 | 第一稿没过的规则 |
| --- | --- | --- | --- | --- | --- | --- |
| waltz-violin | 0 | free en | 通过 | 通过 | 1 |  |
| zh-autumn-minor | 0 | free zh | 通过 | 通过 | 0 |  |
| zh-spring-flute | 0 | free zh | 通过 | 通过 | 0 |  |
| zh-nocturne-piano | 0 | free zh | 未过 | 通过 | 1 | `leap_too_large` |
| mysterious-flute | 0 | free en | 通过 | 通过 | 0 |  |
| dramatic-voice | 0 | free en stress | 通过 | 通过 | 0 |  |
| showpiece-violin | 0 | free en stress | 通过 | 通过 | 0 |  |
| dance-g-major | 0 | partial en | 通过 | 通过 | 0 |  |
| lullaby-voice | 0 | partial en | 通过 | 通过 | 0 |  |
| nocturne-12-bars | 0 | partial en | 未过 | 通过 | 1 | `leap_too_large` |
| boat-song-6-8 | 0 | partial en | 通过 | 通过 | 0 |  |
| zh-lullaby | 0 | partial zh | 通过 | 通过 | 1 |  |
| sharp-key | 0 | partial en | 通过 | 通过 | 0 |  |
| two-sections-16 | 0 | partial en | 通过 | 通过 | 0 |  |
| two-bar-motif | 0 | partial en stress | 未过 | 通过 | 1 | `weak_harmony` |
| fast-study | 0 | partial en | 未过 | 通过 | 1 | `bar_duration`, `leap_too_large` |
| zh-dance-6-8 | 0 | partial zh | 通过 | 通过 | 0 |  |
| cheerful-in-d-minor | 0 | partial en stress | 通过 | 通过 | 0 |  |
| march-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |
| jig-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |
| folk-tune-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |
| minor-waltz-explicit | 0 | explicit en | 未过 | 通过 | 1 | `leap_too_large` |
| fanfare-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |
| hymn-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |
| hard-key-meter-text | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-five-bars | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-narrow-lullaby | 0 | hard en | 通过 | 通过 | 1 |  |
| hard-pentatonic | 0 | hard en | 未过 | 通过 | 1 | `leap_too_large` |
| hard-exact-tempo | 0 | hard en | 未过 | 通过 | 1 | `leap_too_large` |
| hard-cheerful-b-minor | 0 | hard en | 未过 | 通过 | 1 | `leap_too_large` |
| hard-zh-d-major-6-8 | 0 | hard zh | 通过 | 通过 | 0 |  |
| hard-zh-octave-a-minor | 0 | hard zh | 通过 | 通过 | 0 |  |
| hard-slow-a-flat | 0 | hard en | 未过 | 通过 | 2 | `bar_duration` |
| hard-jig-e-minor | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-b-major | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-twelve-bars-g | 0 | hard en | 未过 | 通过 | 1 | `too_chromatic` |
| hard-zh-pentatonic | 0 | hard zh | 通过 | 通过 | 1 |  |
| hard-sixth-c-major | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-polka | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-zh-slow-c-minor | 0 | hard zh | 通过 | 通过 | 0 |  |
| waltz-violin | 1 | free en | 未过 | 通过 | 1 | `bar_duration` |
| zh-autumn-minor | 1 | free zh | 未过 | 通过 | 1 | `leap_too_large` |
| zh-spring-flute | 1 | free zh | 通过 | 通过 | 0 |  |
| zh-nocturne-piano | 1 | free zh | 通过 | 通过 | 1 |  |
| mysterious-flute | 1 | free en | 未过 | 通过 | 1 | `leap_too_large` |
| dramatic-voice | 1 | free en stress | 通过 | 通过 | 0 |  |
| showpiece-violin | 1 | free en stress | 通过 | 通过 | 0 |  |
| dance-g-major | 1 | partial en | 通过 | 通过 | 0 |  |
| lullaby-voice | 1 | partial en | 通过 | 通过 | 0 |  |
| nocturne-12-bars | 1 | partial en | 通过 | 通过 | 1 |  |
| boat-song-6-8 | 1 | partial en | 通过 | 通过 | 0 |  |
| zh-lullaby | 1 | partial zh | 通过 | 通过 | 0 |  |
| sharp-key | 1 | partial en | 未过 | 通过 | 2 | `leap_too_large` |
| two-sections-16 | 1 | partial en | 通过 | 通过 | 0 |  |
| two-bar-motif | 1 | partial en stress | 通过 | 通过 | 0 |  |
| fast-study | 1 | partial en | 未过 | 通过 | 1 | `leap_too_large` |
| zh-dance-6-8 | 1 | partial zh | 通过 | 通过 | 0 |  |
| cheerful-in-d-minor | 1 | partial en stress | 通过 | 通过 | 0 |  |
| march-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| jig-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| folk-tune-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| minor-waltz-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| fanfare-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| hymn-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| hard-key-meter-text | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-five-bars | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-narrow-lullaby | 1 | hard en | 通过 | 通过 | 1 |  |
| hard-pentatonic | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-exact-tempo | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-cheerful-b-minor | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-zh-d-major-6-8 | 1 | hard zh | 未过 | 通过 | 1 | `leap_too_large` |
| hard-zh-octave-a-minor | 1 | hard zh | 通过 | 通过 | 1 |  |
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
