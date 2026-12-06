# 评测报告：exp-staged-agent-exemplar

- 后端：claude:claude-haiku-5-5
- 用例：40 个，每个跑 2 遍，最多修订 2 次，修订方式 agent
- 时间：2026-12-07T00:09:51
- 实际应答的模型：claude-haiku-5-5

## 结论

| 指标 | 结果 |
| --- | --- |
| 第一稿通过率 | 72/80 = 90.0% (95% CI 81.5-94.8%) |
| 修订后通过率 | 80/80 = 100.0% (95% CI 95.4-100.0%) |
| 第一稿没过、经修订通过 | 8/8 = 100.0% (95% CI 67.6-100.0%) |
| 平均修订次数 | 0.1 |
| 修订 Agent 工具调用 | 38 次，其中被工具拒绝 0 次 |
| 没计分的调用错误 | 0 |

通过率的分母是全部计分的用例；拒答、输出被截断、输出不合结构、工作流崩溃都算没通过。限流、断网、凭据问题不计分。

## 第一稿没过的规则

| 规则 | 用例数 |
| --- | --- |
| `leap_too_large` | 7 |
| `bar_duration` | 1 |

## 有没有照要求写

全部要求都满足的用例：75/78 = 96.2% (95% CI 89.3-98.7%)

| 要求 | 满足 | 关系大小调也算对（CKD 口径） |
| --- | --- | --- |
| `time_signature` | 32/32 = 100.0% (95% CI 89.3-100.0%) | 100.0% |
| `mode` | 8/8 = 100.0% (95% CI 67.6-100.0%) | 100.0% |
| `mode_detected` | 7/8 = 87.5% (95% CI 52.9-97.8%) | 87.5% |
| `tempo` | 36/36 = 100.0% (95% CI 90.4-100.0%) | 100.0% |
| `key` | 44/44 = 100.0% (95% CI 92.0-100.0%) | 100.0% |
| `key_detected` | 43/44 = 97.7% (95% CI 88.2-99.6%) | 97.7% |
| `bars` | 44/44 = 100.0% (95% CI 92.0-100.0%) | 100.0% |
| `range` | 5/6 = 83.3% (95% CI 43.6-97.0%) | 83.3% |
| `pitch_classes` | 4/4 = 100.0% (95% CI 51.0-100.0%) | 100.0% |

`key`、`mode` 看的是规划节点写下的调性；`key_detected`、`mode_detected` 是 music21 从旋律的音里分析出来的调性（短旋律分析噪声大，`key_detected` 以要求的调在前两个候选里为准）。

## 大模型评审（80 首，每项 1 到 5 分）

| 结构 | 和声 | 节奏 | 乐器写法 | 曲式 | 符合要求 | 平均 |
| --- | --- | --- | --- | --- | --- | --- |
| 3.888 | 4.062 | 3.163 | 3.95 | 3.875 | 4.013 | 3.825 |

## 按标签

| 标签 | 用例数 | 第一稿通过率 | 修订后通过率 | 全部要求满足 |
| --- | --- | --- | --- | --- |
| free | 14 | 78.6% | 100.0% | 91.7% |
| en | 62 | 87.1% | 100.0% | 98.3% |
| zh | 18 | 100.0% | 100.0% | 88.9% |
| stress | 8 | 75.0% | 100.0% | 100.0% |
| partial | 22 | 95.5% | 100.0% | 100.0% |
| explicit | 12 | 91.7% | 100.0% | 100.0% |
| hard | 32 | 90.6% | 100.0% | 93.8% |

## 校验指标均值（正常完成的用例，最终稿）

| 指标 | 均值 |
| --- | --- |
| `downbeat_chord_tone_ratio` | 0.9969 |
| `in_key_ratio` | 0.9943 |
| `max_leap_semitones` | 8.925 |
| `note_count` | 47.5375 |
| `pitch_range_semitones` | 15.7625 |
| `rest_ratio` | 0.0 |

## 用量与耗时

- 大模型调用 265 次，输入 454495 tokens，输出 276097 tokens
- 单个用例耗时：平均 22.38 秒，中位数 22.17 秒，最长 45.72 秒

## 逐条结果

| 用例 | 遍 | 标签 | 第一稿 | 最终 | 修订 | 第一稿没过的规则 |
| --- | --- | --- | --- | --- | --- | --- |
| waltz-violin | 0 | free en | 通过 | 通过 | 0 |  |
| zh-autumn-minor | 0 | free zh | 通过 | 通过 | 0 |  |
| zh-spring-flute | 0 | free zh | 通过 | 通过 | 0 |  |
| zh-nocturne-piano | 0 | free zh | 通过 | 通过 | 0 |  |
| mysterious-flute | 0 | free en | 通过 | 通过 | 0 |  |
| dramatic-voice | 0 | free en stress | 通过 | 通过 | 0 |  |
| showpiece-violin | 0 | free en stress | 未过 | 通过 | 1 | `leap_too_large` |
| dance-g-major | 0 | partial en | 通过 | 通过 | 0 |  |
| lullaby-voice | 0 | partial en | 通过 | 通过 | 0 |  |
| nocturne-12-bars | 0 | partial en | 未过 | 通过 | 1 | `leap_too_large` |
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
| minor-waltz-explicit | 0 | explicit en | 未过 | 通过 | 1 | `leap_too_large` |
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
| waltz-violin | 1 | free en | 通过 | 通过 | 0 |  |
| zh-autumn-minor | 1 | free zh | 通过 | 通过 | 0 |  |
| zh-spring-flute | 1 | free zh | 通过 | 通过 | 0 |  |
| zh-nocturne-piano | 1 | free zh | 通过 | 通过 | 0 |  |
| mysterious-flute | 1 | free en | 未过 | 通过 | 1 | `leap_too_large` |
| dramatic-voice | 1 | free en stress | 通过 | 通过 | 0 |  |
| showpiece-violin | 1 | free en stress | 未过 | 通过 | 1 | `bar_duration` |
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
| cheerful-in-d-minor | 1 | partial en stress | 通过 | 通过 | 0 |  |
| march-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| jig-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| folk-tune-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| minor-waltz-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| fanfare-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| hymn-explicit | 1 | explicit en | 通过 | 通过 | 0 |  |
| hard-key-meter-text | 1 | hard en | 未过 | 通过 | 1 | `leap_too_large` |
| hard-five-bars | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-narrow-lullaby | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-pentatonic | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-exact-tempo | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-cheerful-b-minor | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-zh-d-major-6-8 | 1 | hard zh | 通过 | 通过 | 0 |  |
| hard-zh-octave-a-minor | 1 | hard zh | 通过 | 通过 | 0 |  |
| hard-slow-a-flat | 1 | hard en | 未过 | 通过 | 1 | `leap_too_large` |
| hard-jig-e-minor | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-b-major | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-twelve-bars-g | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-zh-pentatonic | 1 | hard zh | 通过 | 通过 | 0 |  |
| hard-sixth-c-major | 1 | hard en | 通过 | 通过 | 0 |  |
| hard-polka | 1 | hard en | 未过 | 通过 | 1 | `leap_too_large` |
| hard-zh-slow-c-minor | 1 | hard zh | 通过 | 通过 | 0 |  |

## 这份评测量的是什么

评分器是工作流自带的规则校验器，量的是旋律是否符合时值、音域、跳进、调内音、和弦音、终止这些规则，以及修订循环能把多少不合格的第一稿改合格。它不衡量旋律好不好听。
