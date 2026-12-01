# 评测报告：scripted-baseline

- 后端：scripted
- 用例：24 个，每个跑 1 遍，最多修订 2 次
- 时间：2026-11-30T22:29:36

## 结论

| 指标 | 结果 |
| --- | --- |
| 第一稿通过率 | 24/24 = 100.0% (95% CI 86.2-100.0%) |
| 修订后通过率 | 24/24 = 100.0% (95% CI 86.2-100.0%) |
| 第一稿没过、经修订通过 | n/a |
| 平均修订次数 | 0.0 |
| 没计分的调用错误 | 0 |

通过率的分母是全部计分的用例；拒答、输出被截断、输出不合结构、工作流崩溃都算没通过。限流、断网、凭据问题不计分。

## 按标签

| 标签 | 用例数 | 第一稿通过率 | 修订后通过率 |
| --- | --- | --- | --- |
| free | 7 | 100.0% | 100.0% |
| en | 19 | 100.0% | 100.0% |
| zh | 5 | 100.0% | 100.0% |
| stress | 4 | 100.0% | 100.0% |
| partial | 11 | 100.0% | 100.0% |
| explicit | 6 | 100.0% | 100.0% |

## 校验指标均值（正常完成的用例，最终稿）

| 指标 | 均值 |
| --- | --- |
| `downbeat_chord_tone_ratio` | 1.0 |
| `in_key_ratio` | 1.0 |
| `max_leap_semitones` | 3.75 |
| `note_count` | 24.5417 |
| `pitch_range_semitones` | 8.3333 |
| `rest_ratio` | 0.0 |

## 用量与耗时

- 大模型调用 0 次，输入 0 tokens，输出 0 tokens
- 单个用例耗时：平均 0.85 秒，中位数 0.79 秒，最长 1.37 秒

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

## 这份评测量的是什么

评分器是工作流自带的规则校验器，量的是旋律是否符合时值、音域、跳进、调内音、和弦音、终止这些规则，以及修订循环能把多少不合格的第一稿改合格。它不衡量旋律好不好听。
