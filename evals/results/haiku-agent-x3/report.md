# 评测报告：haiku-agent-x3

- 后端：claude:claude-haiku-5-5
- 用例：24 个，每个跑 3 遍，最多修订 2 次，修订方式 agent
- 时间：2026-12-06T05:14:50
- 实际应答的模型：claude-haiku-5-5

## 结论

| 指标 | 结果 |
| --- | --- |
| 第一稿通过率 | 66/72 = 91.7% (95% CI 83.0-96.1%) |
| 修订后通过率 | 72/72 = 100.0% (95% CI 94.9-100.0%) |
| 第一稿没过、经修订通过 | 6/6 = 100.0% (95% CI 61.0-100.0%) |
| 平均修订次数 | 0.083 |
| 修订 Agent 工具调用 | 28 次，其中被工具拒绝 0 次 |
| 没计分的调用错误 | 0 |

通过率的分母是全部计分的用例；拒答、输出被截断、输出不合结构、工作流崩溃都算没通过。限流、断网、凭据问题不计分。

## 第一稿没过的规则

| 规则 | 用例数 |
| --- | --- |
| `leap_too_large` | 5 |
| `bar_duration` | 1 |

## 按标签

| 标签 | 用例数 | 第一稿通过率 | 修订后通过率 |
| --- | --- | --- | --- |
| free | 21 | 81.0% | 100.0% |
| en | 57 | 91.2% | 100.0% |
| zh | 15 | 93.3% | 100.0% |
| stress | 12 | 83.3% | 100.0% |
| partial | 33 | 93.9% | 100.0% |
| explicit | 18 | 100.0% | 100.0% |

## 校验指标均值（正常完成的用例，最终稿）

| 指标 | 均值 |
| --- | --- |
| `downbeat_chord_tone_ratio` | 0.9945 |
| `in_key_ratio` | 0.9979 |
| `max_leap_semitones` | 9.3194 |
| `note_count` | 45.375 |
| `pitch_range_semitones` | 17.4028 |
| `rest_ratio` | 0.0 |

## 用量与耗时

- 大模型调用 234 次，输入 383480 tokens，输出 232007 tokens
- 单个用例耗时：平均 16.65 秒，中位数 15.55 秒，最长 52.08 秒

## 逐条结果

| 用例 | 遍 | 标签 | 第一稿 | 最终 | 修订 | 第一稿没过的规则 |
| --- | --- | --- | --- | --- | --- | --- |
| waltz-violin | 0 | free en | 通过 | 通过 | 0 |  |
| zh-autumn-minor | 0 | free zh | 通过 | 通过 | 0 |  |
| zh-spring-flute | 0 | free zh | 通过 | 通过 | 0 |  |
| zh-nocturne-piano | 0 | free zh | 通过 | 通过 | 0 |  |
| mysterious-flute | 0 | free en | 通过 | 通过 | 0 |  |
| dramatic-voice | 0 | free en stress | 通过 | 通过 | 0 |  |
| showpiece-violin | 0 | free en stress | 未过 | 通过 | 1 | `bar_duration` |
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
| waltz-violin | 1 | free en | 通过 | 通过 | 0 |  |
| zh-autumn-minor | 1 | free zh | 通过 | 通过 | 0 |  |
| zh-spring-flute | 1 | free zh | 通过 | 通过 | 0 |  |
| zh-nocturne-piano | 1 | free zh | 通过 | 通过 | 0 |  |
| mysterious-flute | 1 | free en | 通过 | 通过 | 0 |  |
| dramatic-voice | 1 | free en stress | 通过 | 通过 | 0 |  |
| showpiece-violin | 1 | free en stress | 通过 | 通过 | 0 |  |
| dance-g-major | 1 | partial en | 通过 | 通过 | 0 |  |
| lullaby-voice | 1 | partial en | 通过 | 通过 | 0 |  |
| nocturne-12-bars | 1 | partial en | 未过 | 通过 | 1 | `leap_too_large` |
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
| waltz-violin | 2 | free en | 通过 | 通过 | 0 |  |
| zh-autumn-minor | 2 | free zh | 通过 | 通过 | 0 |  |
| zh-spring-flute | 2 | free zh | 通过 | 通过 | 0 |  |
| zh-nocturne-piano | 2 | free zh | 未过 | 通过 | 1 | `leap_too_large` |
| mysterious-flute | 2 | free en | 未过 | 通过 | 1 | `leap_too_large` |
| dramatic-voice | 2 | free en stress | 通过 | 通过 | 0 |  |
| showpiece-violin | 2 | free en stress | 未过 | 通过 | 1 | `leap_too_large` |
| dance-g-major | 2 | partial en | 未过 | 通过 | 1 | `leap_too_large` |
| lullaby-voice | 2 | partial en | 通过 | 通过 | 0 |  |
| nocturne-12-bars | 2 | partial en | 通过 | 通过 | 0 |  |
| boat-song-6-8 | 2 | partial en | 通过 | 通过 | 0 |  |
| zh-lullaby | 2 | partial zh | 通过 | 通过 | 0 |  |
| sharp-key | 2 | partial en | 通过 | 通过 | 0 |  |
| two-sections-16 | 2 | partial en | 通过 | 通过 | 0 |  |
| two-bar-motif | 2 | partial en stress | 通过 | 通过 | 0 |  |
| fast-study | 2 | partial en | 通过 | 通过 | 0 |  |
| zh-dance-6-8 | 2 | partial zh | 通过 | 通过 | 0 |  |
| cheerful-in-d-minor | 2 | partial en stress | 通过 | 通过 | 0 |  |
| march-explicit | 2 | explicit en | 通过 | 通过 | 0 |  |
| jig-explicit | 2 | explicit en | 通过 | 通过 | 0 |  |
| folk-tune-explicit | 2 | explicit en | 通过 | 通过 | 0 |  |
| minor-waltz-explicit | 2 | explicit en | 通过 | 通过 | 0 |  |
| fanfare-explicit | 2 | explicit en | 通过 | 通过 | 0 |  |
| hymn-explicit | 2 | explicit en | 通过 | 通过 | 0 |  |

## 这份评测量的是什么

评分器是工作流自带的规则校验器，量的是旋律是否符合时值、音域、跳进、调内音、和弦音、终止这些规则，以及修订循环能把多少不合格的第一稿改合格。它不衡量旋律好不好听。
