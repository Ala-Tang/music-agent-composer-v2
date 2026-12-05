# Music Agent Composer

用 LangGraph 编排的多阶段作曲 Agent：输入一句文字描述，依次完成规划、写旋律、编配、乐理校验，校验不通过就带着问题清单回去修订，最后输出 MIDI 和 MusicXML 乐谱。

```
uv run python -m composer "a calm waltz for violin" --bars 8
```

```
backend   scripted
plan      Sketch in D major | D major | 3/4 | 72 bpm | 8 bars
chords    D Bm G A D Bm A D  (bass_and_chord)
check #1  passed  (0 warnings)
revisions 0
validated True
midi      outputs\cba279fee4c9.mid
musicxml  outputs\cba279fee4c9.musicxml
```

## 工作流

```mermaid
flowchart LR
    S([START]) --> P[planner<br/>调性 拍号 速度 和弦进行]
    P --> C[composer<br/>旋律]
    C --> A[arranger<br/>伴奏织体与和弦]
    A --> V{validator<br/>乐理规则校验}
    V -- 通过，或修订次数用完 --> R[renderer<br/>MIDI 与 MusicXML]
    V -- 未通过 --> X[reviser<br/>按问题清单修订]
    X --> V
    R --> E([END])
```

- **planner、composer、arranger、reviser** 四个节点调用大模型，输出都是 Pydantic 模型（结构化输出）。
- **validator** 不调用大模型，用 music21 加确定性规则检查旋律。
- **renderer** 不调用大模型，把结果写成乐谱文件。
- 节点之间通过一个 `TypedDict` 状态传递数据，`history` 字段用 reducer 累加每一次校验的记录。

## 快速开始

需要 [uv](https://docs.astral.sh/uv/)。项目用 Python 3.12 以上。

```
uv sync
uv run python -m composer "忧伤的小调旋律" --flaws
uv run pytest
```

`--flaws` 让离线后端故意先写错三处，可以看到“校验失败 → 修订 → 再校验通过”的完整过程：

```
check #1  failed: bar_duration, leap_too_large, no_cadence, out_of_range  (1 warnings)
check #2  passed  (0 warnings)
revisions 1
```

生成的 `.musicxml` 可以用 MuseScore 打开看谱，`.mid` 可以直接播放。

### 启动 HTTP 服务

```
uv run uvicorn composer.api:app --reload
```

| 接口 | 说明 |
| --- | --- |
| `GET /health` | 服务状态和当前后端 |
| `POST /compose` | 作曲，返回规划、旋律、编配、校验报告、每次校验的记录和文件地址 |
| `GET /files/{name}` | 下载生成的 MIDI 或 MusicXML |
| `GET /docs` | FastAPI 自动生成的接口文档 |

请求体：

```json
{
  "prompt": "a calm waltz for violin",
  "bars": 8,
  "key": "D minor",
  "time_signature": "3/4",
  "tempo_bpm": 72,
  "instrument": "violin",
  "max_revisions": 2,
  "seed": 0
}
```

只有 `prompt` 是必填的。`key`、`time_signature`、`tempo_bpm`、`bars` 写了就以请求为准，没写就由规划节点决定。

## 两个后端

节点只依赖一个接口 `LLMBackend.generate(task, schema, system, user, context)`，返回 `schema` 的一个实例。背后有两种实现：

| 后端 | 用途 | 需要 |
| --- | --- | --- |
| `scripted`（默认） | 离线规则后端。不调用大模型，按确定性规则生成和修订，同一个 `seed` 得到同一首曲子 | 无 |
| `claude` | 通过 Anthropic 官方 SDK 调用 Claude，用结构化输出直接拿到 Pydantic 实例 | API 凭据 |

切换到 Claude：把 `.env.example` 复制成 `.env`，填上 `ANTHROPIC_API_KEY`（`.env` 已在 `.gitignore` 里，不会被提交），然后让 uv 读这个文件：

```
uv run --env-file .env python -m composer "a lively dance in G major" --backend claude
```

也可以不用文件，直接在当前终端里设环境变量 `$env:ANTHROPIC_API_KEY = "..."`。没有凭据时命令会报 `no Claude API credentials found`。

HTTP 服务用环境变量切换（同样可以加 `--env-file .env`）：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `COMPOSER_BACKEND` | `scripted` | `scripted` 或 `claude` |
| `COMPOSER_MODEL` | `claude-opus-5-5` | 仅 claude 后端 |
| `COMPOSER_EFFORT` | `medium` | 仅 claude 后端，`low` 到 `max` |
| `COMPOSER_OUTPUT_DIR` | `outputs` | 生成文件的目录 |

Claude 后端默认开启了服务端回退（`fallbacks="default"`）：模型因安全策略拒答时，API 会在同一次调用里换模型重跑。

## 校验规则

一共 19 条：14 条 `error`、5 条 `warning`。`error` 会触发修订，`warning` 只记录。

| 规则 | 级别 | 检查内容 |
| --- | --- | --- |
| `plan_invalid` | error | 规划里的调性和拍号能被解析；不能解析就直接返回，不再往下查 |
| `bar_count` / `chord_count` | error | 小节数、和弦数与规划一致 |
| `empty_bar` | error | 每一小节至少有一个音或休止 |
| `bar_duration` | error | 每小节时值之和等于拍号规定的长度 |
| `invalid_duration` | error | 时值只能是 0.25、0.5、0.75、1、1.5、2、3、4（四分音符为 1） |
| `pitch_parse` / `chord_parse` | error | 音高和和弦符号能被解析 |
| `out_of_range` | error | 音高在乐器可演奏音域内（小提琴 G3 到 E7） |
| `no_notes` | error | 整段旋律至少有一个有音高的音；一个都没有就直接返回 |
| `leap_too_large` | error | 相邻两音的跳进不超过一个八度 |
| `too_chromatic` | error | 调内音占比不低于 85%（小调允许升六级、升七级） |
| `weak_harmony` | error | 至少 60% 的小节以和弦音开头 |
| `no_cadence` | error | 最后一个音落在主和弦上 |
| `cadence_weak` | warning | 最后一个音在主和弦上但不是主音 |
| `out_of_key` / `non_chord_downbeat` | warning | 单个调外音、单个小节首音不是和弦音 |
| `final_chord` / `too_many_rests` | warning | 结尾和弦不是主和弦、休止超过一半 |

校验同时给出几个指标：调内音占比、小节首音和弦音占比、最大跳进、音域跨度、休止占比。

## 评测

`evals/cases.json` 里有 24 个用例，覆盖四种乐器、四种拍号、大小调和中英文提示词，分三类：只给一句描述（`free`）、给了部分参数（`partial`）、参数全部写死（`explicit`）。其中 4 个带 `stress` 标签，提示词故意往违规的方向引，比如“大跳”“快速跑动”。

```
uv run python -m composer.evaluate
uv run python -m composer.evaluate --flaws
uv run --env-file .env python -m composer.evaluate --backend claude --limit 3
uv run --env-file .env python -m composer.evaluate --backend claude --workers 4 --name claude-opus
```

第一条用离线规则后端，第二条让它故意先写错，后两条用 Claude：先拿 3 个用例试跑，再跑全量。加 `--dry-run` 只列出要跑什么和大约多少次模型调用，不调用任何后端。

每次评测在 `evals/results/<名字>/` 下生成逐条结果 `results.jsonl`、汇总 `summary.json` 和报告 `report.md`。

| 指标 | 含义 |
| --- | --- |
| 第一稿通过率 | 旋律第一次校验就通过的用例占比 |
| 修订后通过率 | 修订次数用完之前通过的用例占比 |
| 修订挽回 | 第一稿没过的用例里，经修订通过的占比 |
| 第一稿没过的规则 | 每条规则被多少个用例违反 |
| 用量与耗时 | 模型调用次数、输入输出 token、单个用例耗时 |

计分口径：

- 评分器就是工作流里的规则校验器，不让大模型打分，所以评分本身不花钱，同一份输出永远得到同一个分数。
- 拒答、输出被截断、输出不合结构、工作流崩溃，都算这个用例没通过。
- 限流、断网、凭据问题记在 `errors.jsonl`，不计入通过率。用同一个 `--name` 再跑一次，会重试这些用例，已经有结果的不会重跑。
- 通过率附 95% Wilson 置信区间。24 个用例跑一遍，区间有十几个百分点宽；要比较两个模型或两版提示词，用 `--reps` 多跑几遍。
- 它量的是旋律守不守规则，不衡量好不好听。

目前的结果：

| 后端 | 第一稿通过率 | 修订后通过率 | 说明 |
| --- | --- | --- | --- |
| 离线规则后端 | 24/24 | 24/24 | 这个后端本来就是照着规则写的，这一行是脚本自检，不是模型成绩 |
| 离线规则后端，故意写错 | 0/24 | 24/24 | 每个用例注入三处错误，一次修订全部改对 |
| Claude | 还没跑 | 还没跑 | 需要 API key |

## 设计取舍

**校验用规则，不用大模型自评。** 时值加起来对不对、音在不在音域里，这些有确定答案。用规则检查结果可重复、不花钱，而且问题清单能带上小节号原样交给修订节点。大模型只做需要创造性的部分。

**大模型输出过两道关。** 第一道是 Pydantic 的结构校验（由结构化输出保证）。第二道是代码里的业务约束：`normalize_plan` 把调性、拍号、速度、小节数收拢到系统支持的范围，并以请求里写死的参数为准；`_safe_chords` 在和弦数量不对或解析不了时退回规划里的和弦进行。

**伴奏由代码展开。** 编配节点只选织体（柱式、分解、低音加和弦）和每小节的和弦，具体的音由 `render.py` 按规则展开。这样伴奏的时值一定正确，大模型的输出也更短。

**修订循环有上限。** `max_revisions` 用完后不再修订，照常渲染文件，但 `validation.passed` 为 `false`，调用方能明确知道这份结果没有通过校验。

**后端可替换。** 离线规则后端实现了和 Claude 后端相同的接口，所以工作流的测试不需要联网，也不依赖大模型输出的随机性。

## 项目结构

```
composer/
  schemas.py   数据模型：结构化输出、校验报告、请求与响应
  state.py     LangGraph 的共享状态
  theory.py    音高、调性、和弦解析与规则校验
  prompts.py   四个大模型节点的提示词
  llm.py       后端接口与 Claude 实现
  scripted.py  离线规则后端与规则修订
  nodes.py     六个节点与路由函数
  graph.py     StateGraph 的连线与 compose() 入口
  render.py    生成 MIDI 与 MusicXML
  api.py       FastAPI 服务
  evaluate.py  批量评测
  __main__.py  命令行
evals/
  cases.json   24 个评测用例
  results/     每次评测的结果和报告
tests/         176 个测试
```

## 测试

```
uv run pytest
```

176 个测试，全部不联网：

| 文件 | 数量 | 覆盖内容 |
| --- | --- | --- |
| `test_theory.py` | 46 | 音高、调性、和弦解析；每条校验规则的触发与不触发 |
| `test_scripted.py` | 42 | 规划的启发式；4 种拍号 × 4 种乐器 × 多个种子和调性下第一稿都能通过校验；注入错误后一次修订即可修复 |
| `test_api.py` | 17 | 正常流程与文件下载；10 种非法请求返回 422；路径穿越被拒绝；后端出错返回 502 |
| `test_render.py` | 16 | 三种伴奏织体在四种拍号下都正好填满小节；写出的文件能被 music21 读回且音高一致 |
| `test_graph.py` | 11 | 节点连线；修订循环在次数用完时停止；同一种子端到端可复现；业务约束修正；路由 |
| `test_evaluate.py` | 31 | 用例文件的合法性；24 个用例在离线后端下全部通过；计分口径（模型失败计分、调用失败不计分、崩溃计分）；落盘与续跑；报告与命令行 |
| `test_llm.py` | 13 | Claude 请求参数；拒答、截断、无结构化输出的处理；SDK 异常的转换与分类；没有凭据时的提示；用量统计 |

## 目前的状态与限制

- Claude 后端的请求参数和错误处理有单元测试，但**还没有用真实 API 跑过**。评测脚本已经就绪，大模型写的旋律第一稿通过率是多少，要等用真实 API 跑过才知道。
- 只写单声部旋律加一个伴奏声部，没有力度、连线、装饰音。
- 校验规则是入门级的旋律写作规范，不涉及对位、声部进行。
- 修订节点只改旋律，不改和弦。
