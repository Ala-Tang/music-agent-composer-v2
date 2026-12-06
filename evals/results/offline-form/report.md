# 评测报告：offline-form

- 后端：scripted
- 用例：40 个，每个跑 2 遍，最多修订 2 次，修订方式 agent
- 时间：2026-12-07T03:40:58

## 结论

| 指标 | 结果 |
| --- | --- |
| 第一稿通过率 | 58/80 = 72.5% (95% CI 61.9-81.1%) |
| 修订后通过率 | 80/80 = 100.0% (95% CI 95.4-100.0%) |
| 第一稿没过、经修订通过 | 22/22 = 100.0% (95% CI 85.1-100.0%) |
| 平均修订次数 | 0.588 |
| 修订 Agent 工具调用 | 427 次，其中被工具拒绝 0 次 |
| 没计分的调用错误 | 0 |

通过率的分母是全部计分的用例；拒答、输出被截断、输出不合结构、工作流崩溃都算没通过。限流、断网、凭据问题不计分。

## 第一稿没过的规则

| 规则 | 用例数 |
| --- | --- |
| `weak_harmony` | 22 |

## 有没有照要求写

全部要求都满足的用例：40/78 = 51.3% (95% CI 40.4-62.1%)

| 要求 | 满足 | 关系大小调也算对（CKD 口径） |
| --- | --- | --- |
| `time_signature` | 24/32 = 75.0% (95% CI 57.9-86.8%) | 75.0% |
| `mode` | 8/8 = 100.0% (95% CI 67.6-100.0%) | 100.0% |
| `mode_detected` | 8/8 = 100.0% (95% CI 67.6-100.0%) | 100.0% |
| `tempo` | 28/36 = 77.8% (95% CI 61.9-88.3%) | 77.8% |
| `key` | 26/44 = 59.1% (95% CI 44.4-72.3%) | 59.1% |
| `key_detected` | 16/44 = 36.4% (95% CI 23.8-51.1%) | 40.9% |
| `bars` | 36/44 = 81.8% (95% CI 68.0-90.5%) | 81.8% |
| `range` | 6/6 = 100.0% (95% CI 61.0-100.0%) | 100.0% |
| `pitch_classes` | 0/4 = 0.0% (95% CI 0.0-49.0%) | 0.0% |

`key`、`mode` 看的是规划节点写下的调性；`key_detected`、`mode_detected` 是 music21 从旋律的音里分析出来的调性（短旋律分析噪声大，`key_detected` 以要求的调在前两个候选里为准）。

## 端到端

一次运行算成功：规则最终通过，并且标了的要求全部满足。

- 单次成功率：42/80 = 52.5% (95% CI 41.7-63.1%)
- pass@2（2 次里至少一次成功）：21/40 = 52.5% (95% CI 37.5-67.1%)
- pass^2（2 次全部成功）：21/40 = 52.5% (95% CI 37.5-67.1%)
- Agent 工具调用 427 次，被工具拒绝的比例 0.0，finish 被拒 0 次

结构分（乐句结尾、小节衔接、开头，0 到 1）：0.9365
曲式检查分（0 到 1）：0.9054；结构评审提出修改的用例 25 个

## 按标签

| 标签 | 用例数 | 第一稿通过率 | 修订后通过率 | 全部要求满足 |
| --- | --- | --- | --- | --- |
| free | 14 | 57.1% | 100.0% | 100.0% |
| en | 62 | 77.4% | 100.0% | 50.0% |
| zh | 18 | 55.6% | 100.0% | 55.6% |
| stress | 8 | 75.0% | 100.0% | 66.7% |
| partial | 22 | 72.7% | 100.0% | 72.7% |
| explicit | 12 | 83.3% | 100.0% | 83.3% |
| hard | 32 | 75.0% | 100.0% | 6.2% |

## 校验指标均值（正常完成的用例，最终稿）

| 指标 | 均值 |
| --- | --- |
| `downbeat_chord_tone_ratio` | 0.7503 |
| `in_key_ratio` | 1.0 |
| `max_leap_semitones` | 5.6375 |
| `note_count` | 20.95 |
| `pitch_range_semitones` | 5.85 |
| `rest_ratio` | 0.0 |

## 用量与耗时

- 大模型调用 0 次，输入 0 tokens，输出 0 tokens
- 单个用例耗时：平均 0.22 秒，中位数 0.2 秒，最长 0.44 秒

## 逐条结果

| 用例 | 遍 | 标签 | 第一稿 | 最终 | 修订 | 第一稿没过的规则 |
| --- | --- | --- | --- | --- | --- | --- |
| waltz-violin | 0 | free en | 通过 | 通过 | 0 |  |
| zh-autumn-minor | 0 | free zh | 未过 | 通过 | 2 | `weak_harmony` |
| zh-spring-flute | 0 | free zh | 通过 | 通过 | 0 |  |
| zh-nocturne-piano | 0 | free zh | 未过 | 通过 | 2 | `weak_harmony` |
| mysterious-flute | 0 | free en | 未过 | 通过 | 2 | `weak_harmony` |
| dramatic-voice | 0 | free en stress | 通过 | 通过 | 0 |  |
| showpiece-violin | 0 | free en stress | 通过 | 通过 | 0 |  |
| dance-g-major | 0 | partial en | 通过 | 通过 | 0 |  |
| lullaby-voice | 0 | partial en | 通过 | 通过 | 0 |  |
| nocturne-12-bars | 0 | partial en | 通过 | 通过 | 0 |  |
| boat-song-6-8 | 0 | partial en | 未过 | 通过 | 2 | `weak_harmony` |
| zh-lullaby | 0 | partial zh | 通过 | 通过 | 0 |  |
| sharp-key | 0 | partial en | 未过 | 通过 | 2 | `weak_harmony` |
| two-sections-16 | 0 | partial en | 通过 | 通过 | 0 |  |
| two-bar-motif | 0 | partial en stress | 通过 | 通过 | 0 |  |
| fast-study | 0 | partial en | 通过 | 通过 | 1 |  |
| zh-dance-6-8 | 0 | partial zh | 通过 | 通过 | 0 |  |
| cheerful-in-d-minor | 0 | partial en stress | 未过 | 通过 | 2 | `weak_harmony` |
| march-explicit | 0 | explicit en | 通过 | 通过 | 1 |  |
| jig-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |
| folk-tune-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |
| minor-waltz-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |
| fanfare-explicit | 0 | explicit en | 未过 | 通过 | 2 | `weak_harmony` |
| hymn-explicit | 0 | explicit en | 通过 | 通过 | 0 |  |
| hard-key-meter-text | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-five-bars | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-narrow-lullaby | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-pentatonic | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-exact-tempo | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-cheerful-b-minor | 0 | hard en | 未过 | 通过 | 2 | `weak_harmony` |
| hard-zh-d-major-6-8 | 0 | hard zh | 通过 | 通过 | 0 |  |
| hard-zh-octave-a-minor | 0 | hard zh | 未过 | 通过 | 2 | `weak_harmony` |
| hard-slow-a-flat | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-jig-e-minor | 0 | hard en | 未过 | 通过 | 2 | `weak_harmony` |
| hard-b-major | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-twelve-bars-g | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-zh-pentatonic | 0 | hard zh | 通过 | 通过 | 0 |  |
| hard-sixth-c-major | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-polka | 0 | hard en | 通过 | 通过 | 0 |  |
| hard-zh-slow-c-minor | 0 | hard zh | 未过 | 通过 | 2 | `weak_harmony` |
| waltz-violin | 1 | free en | 通过 | 通过 | 0 |  |
| zh-autumn-minor | 1 | free zh | 未过 | 通过 | 2 | `weak_harmony` |
| zh-spring-flute | 1 | free zh | 通过 | 通过 | 0 |  |
| zh-nocturne-piano | 1 | free zh | 未过 | 通过 | 2 | `weak_harmony` |
| mysterious-flute | 1 | free en | 未过 | 通过 | 2 | `weak_harmony` |
| dramatic-voice | 1 | free en stress | 通过 | 通过 | 0 |  |
| showpiece-violin | 1 | free en stress | 通过 | 通过 | 0 |  |
| dance-g-major | 1 | partial en | 通过 | 通过 | 0 |  |
| lullaby-voice | 1 | partial en | 通过 | 通过 | 1 |  |
| nocturne-12-bars | 1 | partial en | 通过 | 通过 | 0 |  |
| boat-song-6-8 | 1 | partial en | 未过 | 通过 | 2 | `weak_harmony` |
| zh-lullaby | 1 | partial zh | 通过 | 通过 | 0 |  |
| sharp-key | 1 | partial en | 未过 | 通过 | 2 | `weak_harmony` |
| two-sections-16 | 1 | partial en | 通过 | 通过 | 0 |  |
| two-bar-motif | 1 | partial en stress | 通过 | 通过 | 0 |  |
| fast-study | 1 | partial en | 通过 | 通过 | 0 |  |
| zh-dance-6-8 | 1 | partial zh | 通过 | 通过 | 0 |  |
| cheerful-in-d-minor | 1 | partial en stress | 未过 | 通过 | 2 | `weak_harmony` |
| march-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| jig-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| folk-tune-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| minor-waltz-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| fanfare-explicit | 1 | explicit en | 未过 | 通过 | 2 | `weak_harmony` |
| hymn-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| hard-key-meter-text | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-five-bars | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-narrow-lullaby | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-pentatonic | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-exact-tempo | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-cheerful-b-minor | 1 | hard en | 未过 | 通过 | 2 | `weak_harmony` |
| hard-zh-d-major-6-8 | 1 | hard zh | 通过 | 通过 | 0 |  |
| hard-zh-octave-a-minor | 1 | hard zh | 未过 | 通过 | 2 | `weak_harmony` |
| hard-slow-a-flat | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-jig-e-minor | 1 | hard en | 未过 | 通过 | 2 | `weak_harmony` |
| hard-b-major | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-twelve-bars-g | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-zh-pentatonic | 1 | hard zh | 通过 | 通过 | 0 |  |
| hard-sixth-c-major | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-polka | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-zh-slow-c-minor | 1 | hard zh | 未过 | 通过 | 2 | `weak_harmony` |

## 这份评测量的是什么

评分器是工作流自带的规则校验器，量的是旋律是否符合时值、音域、跳进、调内音、和弦音、终止这些规则，以及修订循环能把多少不合格的第一稿改合格。它不衡量旋律好不好听。
