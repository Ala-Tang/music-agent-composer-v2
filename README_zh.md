[English](README.md) | **中文**

# Music Agent Composer

用 LangGraph 编排的多阶段作曲 Agent：输入一句文字描述，依次完成规划、写旋律、编配、乐理校验；校验不通过时，由一个会调用工具的修订 Agent 自己查看出错的小节、改写、复查，直到通过；最后输出 MIDI 和 MusicXML 乐谱。

**在线演示：** https://music-agent-composer.onrender.com （需要访问口令，可向作者索取）。输入一句描述，就能看到每一步的流程、五线谱和 MIDI 播放器。它跑在免费实例上，空闲时会休眠，第一次打开可能要等一分钟左右。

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
    V -- 未通过 --> X[reviser<br/>调用工具的修订 Agent]
    X --> V
    R --> E([END])
```

- **planner、composer、arranger** 三个节点各调用一次大模型，输出都是 Pydantic 模型（结构化输出）。
- **reviser** 是一个 tool-calling Agent，见下一节。
- **validator** 不调用大模型，用 music21 加确定性规则检查旋律。
- **renderer** 不调用大模型，把结果写成乐谱文件。
- 节点之间通过一个 `TypedDict` 状态传递数据，`history` 字段用 reducer 累加每一次校验的记录。

## 修订 Agent

修订节点不是一次调用，而是一个带工具的循环。模型拿到的第一条消息只有约束（调性、拍号、和弦、音域）和校验器给出的问题清单，不含整段旋律；要看哪几个小节，由它自己去取。

| 工具 | 作用 | 会拒绝的情况 |
| --- | --- | --- |
| `get_bars` | 显示若干小节的音符、MIDI 编号、和弦与和弦音，以及时值是否填满小节 | 小节号越界 |
| `replace_bar` | 替换一个小节的全部音符，并报告这个小节和相邻小节的错误 | 音高写错、时值不在允许列表、加起来不等于一小节 |
| `check_melody` | 对当前草稿跑完整的规则校验 | 无 |
| `finish` | 交回草稿 | 还有 error 时拒绝，并列出剩下的问题 |

工具都在 `composer/tools.py`，操作的是一份草稿副本；工具定义开了 `strict`，参数一定符合 schema。循环在 `composer/agent.py`（harness）里，它负责模型自己管不了的事：

- **预算**：工具调用总数有上限（默认 16），一轮里的多个调用也计入；
- **出错处理**：工具拒绝的调用作为 `is_error` 的 tool_result 交回模型，由它自己改正，程序不抛异常；
- **收尾**：只有 `finish` 被接受才算完成，模型自己停下不算，以校验结果为准；
- **记录**：每次工具调用（第几轮、工具、参数、是否成功、返回内容）记入 `revision_trace`，随 API 响应和评测结果一起返回。

“下一步调用哪个工具”由策略决定：`ClaudeBackend.next_turn` 每轮调用一次 Messages API；离线后端的 `next_turn` 按固定套路出招（查错、读小节、逐小节改写、复查、交卷）。两者走同一个循环、同一套工具，所以 harness 的每条路径都能不联网地测试。

修订 Agent 还有两处可选做法，用于对比实验：

- **反馈写法**（`--feedback`）：`rules` 是规则编号加原始说明；`advice` 改写成能照着改的话，比如“第 4 小节从 C3 跳到 C#5 是 25 个半音，把 C#5 降八度到 C#4”。
- **分析工具**（`--toolset analysis`）：再加 `analyze_key`、`interval_profile`、`harmony_check` 三个工具，只返回几句结论，不返回原始音符。harness 只执行这次提供的工具，没提供的工具调用会被拒绝并计入预算。

另外，Agent 没有正常交卷时（预算用完、自己停了），交回的是过程中错误最少的一稿，而不是最后一稿。

`reviser="oneshot"` 保留了早期做法（一次调用重写整段旋律），用于对比评测：

```
uv run --env-file .env python -m composer.evaluate --backend claude --model claude-haiku-5-5 --reps 3 --reviser agent
uv run --env-file .env python -m composer.evaluate --backend claude --model claude-haiku-5-5 --reps 3 --reviser oneshot
```

## 曲式多 Agent

`--pipeline form`（`composer/form.py`）按 orchestrator-workers 模式组织：

```
planner -> form_planner（曲式：A A' B A''，每段小节数、收尾方式、动机）
  -> 第一波：每个新材料段一个 worker，LangGraph Send 并行写
  -> 第二波：变奏段拿原段当参照并行写
  -> assemble -> arranger -> validator <-> reviser
  -> structure_critic（结构评审 Agent）-> 有修改要求交给 reviser -> renderer
```

- 给 worker 的说明包含目标、输出格式、约束、边界四部分；worker 只拿自己那一段需要的上下文，结果用自定义 reducer 按段名合并。
- 同名段如果收尾方式或长度和第一次出现时不同，自动改成变奏段重写。
- 结构评审 Agent 的工具：`form_report`（每段收尾、重复段相似度、不同段的对比）、`get_bars`、`submit_critique`。它不改旋律，只提具体到小节的修改要求；修订 Agent 必须改到被点名的小节才能交卷。

## 链路追踪

`composer/observability.py`。每次作曲一条链路，span 按 OpenTelemetry GenAI 语义约定命名：`invoke_workflow music-composer` → `node <节点>` → `invoke_agent reviser` / `invoke_agent structure-critic` → `execute_tool <工具>`；Anthropic SDK 自带的 API 调用 span 自动挂在下面。默认只记元数据（耗时、token、成功与否），不记提示词和输出。人工审核的暂停记成 `composer.paused`，不算错误。

```
uv run --env-file .env python -m composer.evaluate --backend claude --pipeline form --only hard-key-meter-text --trace outputs/traces/run.jsonl
uv run python -m composer.observability outputs/traces/run.jsonl
```

## 缓存、超时重试、费用预算

- **提示词缓存**：系统提示词放一个固定缓存断点，修订 Agent 的循环再加顶层自动缓存，覆盖越来越长的对话；工具定义每轮保持不变。`--no-cache` 关掉做对比。
- **超时和重试**：交给 SDK，超时 120 秒，最多重试 3 次（超时、429、5xx、断线按指数退避）。
- **费用预算**：`--max-cost 0.02` 给每个用例设美元上限，每次调用前检查；修订 Agent 遇到预算用完时停下（`cost_budget`），交回目前最好的一稿。用量里分开记缓存写入和读取，按官方倍率算费用。

## Skills

`skills/` 下四个按 [Agent Skills 规范](https://agentskills.io/specification) 写的 skill：`leap-recovery`、`cadence-writing`、`pentatonic-melody`、`song-form`。`--toolset skills` 时，系统提示词里只放每个 skill 的名字和说明，修订 Agent 调用 `load_skill` 才加载正文。`composer/skills.py` 按规范校验（name 的格式、和目录名一致、description 长度、正文行数）。同一批 skill 也作为 MCP 资源 `skill://<名字>` 暴露。

## 记忆

`composer/memory.py`，开启方式：请求里带 `user_id`，`compose(..., store=...)` 传入一个 LangGraph Store（`memory.open_store(路径)` 打开 SQLite 版）。

| 类型 | 存什么 | 怎么用 |
| --- | --- | --- |
| 长期偏好 | “喜欢小调”“不要大跳”之类 | 规划时放进提示词；人工审核拒绝时写的理由会自动存成一条偏好 |
| 写过的曲子 | 这个用户最近几首的标题、调性、拍号、速度 | 规划时提示模型换着写 |
| 参考检索 | music21 自带的真实民歌（`composer/corpus.py` 挑出 400 首） | 写旋律前找一首拍号、调式相同的，移到计划的调上，取前 4 小节给模型参考（`--exemplars 1`） |

前两种按 `("users", user_id, ...)` 命名空间存在 Store 里，用户之间互不相通；节点通过 LangGraph 注入的 `runtime.store` 读写。检索参考会算一个照抄比例：生成旋律和参考旋律最长相同音程片段的占比，移调后照抄也能查出来。

## 人工审核与中断恢复

工作流可以在渲染前停下来等人确认（human-in-the-loop），停下时的状态存在 SQLite 里，进程退出后用同一个 `thread_id` 接着跑。实现在 `composer/review.py`，用的是 LangGraph 的 checkpointer 和 `interrupt()`。

```
uv run python -m composer.review start "a calm waltz" --thread demo --flaws --max-revisions 0
uv run python -m composer.review status --thread demo
uv run python -m composer.review resume --thread demo --edit 8 "D5:3"
uv run python -m composer.review resume --thread demo --approve
```

每条命令都是一个新进程，靠 `outputs/checkpoints.sqlite` 和 thread_id 接上。

- **两种模式**：`always` 每次渲染前都停；`on_failure` 只在修订次数用完仍没通过校验时停。
- **三种决定**（`ReviewDecision`，恢复时按 schema 校验）：`approve` 照现在的结果渲染；`edit` 用修订 Agent 同一套 `replace_bar` 改小节，改完重新校验，格式不对就带着原因再停一次；`reject` 不渲染直接结束。
- **崩溃后继续**：进程半路挂掉（不是 interrupt 暂停）时，`continue` 命令用 `invoke(None, config)` 从最后一个检查点接着跑，已经跑完的节点不重跑，不会重复调用模型。
- **反序列化白名单**：检查点里的对象只允许还原成本项目 `schemas.py` 里的数据模型。
- 恢复时节点会从头重新执行，所以 `human_review` 节点在 `interrupt()` 之前没有任何副作用。

## MCP server

`composer/mcp_server.py` 用 MCP 官方 Python SDK（`mcp` 2.x 的 `MCPServer`）把乐理校验和修订工具暴露出来，任何 MCP 客户端都能调用。底层和修订 Agent 是同一套 `MelodyWorkspace`。

| 工具 | 作用 |
| --- | --- |
| `validate_melody` | 不建草稿，一次性校验一段旋律，返回结构化结果 |
| `create_draft` | 建一份可编辑草稿，返回 `draft_id` |
| `get_bars`、`replace_bar`、`check_melody` | 和修订 Agent 的工具相同，按 `draft_id` 操作 |
| `get_draft` | 取回草稿的完整旋律 |

```
uv run python -m composer.mcp_server
```

默认走 stdio。在 Claude Code 里注册：

```
claude mcp add music-composer -- uv run --directory <项目路径> python -m composer.mcp_server
```

输入 schema 由函数的类型注解自动生成；预料之中的失败（草稿不存在、小节时值不对）返回 `is_error=True` 和原因。草稿存在 server 进程内存里，最多保留 100 份，server 退出即丢失。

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
| `GET /` | 演示页：输入一句描述、选后端，看到每一步的流程、五线谱和 MIDI 播放器 |
| `GET /health` | 服务状态和当前后端 |
| `GET /session` | 演示页打开时先问的一个接口：要不要访问口令、给的口令对不对、用的模型、今天还能跑几次真实模型 |
| `POST /compose` | 作曲，返回规划、旋律、编配、校验报告、每次校验的记录和文件地址 |
| `GET /files/{name}` | 下载生成的 MIDI 或 MusicXML |
| `GET /docs` | FastAPI 自动生成的接口文档 |

想带着 Claude 后端启动演示页并自动打开浏览器，双击 `start_demo.bat`，或者运行：

```
uv run --env-file .env python -m composer.demo
```

它监听 `127.0.0.1:8001`，默认用 `claude-haiku-5-5`；页面上有下拉框可以换成 Sonnet 5.5 或 Opus 5.5，按 token 算的单价分别约是 Haiku 的 20 倍和 40 倍。能选哪些模型由服务器上的名单（`COMPOSER_MODELS`）决定，请求里写别的模型会被拒绝。没有 `.env` 文件时只有两个离线后端能用，页面上会有提示。

要把演示页放到公网，设 `HOST=0.0.0.0` 和 `PORT`。监听的不是本机地址时，没设访问口令或口令不足 12 个字符，`composer.demo` 会拒绝启动。仓库里的 `Dockerfile` 和 `render.yaml`（Blueprint）就是按这种方式把它跑在 [Render](https://render.com/docs/deploy-to-render) 的免费 web service 上。

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `COMPOSER_ACCESS_KEY` | 不设 | 设了之后，`/compose` 和 `/files` 必须带请求头 `X-Access-Key`。演示页会要求输入口令，只在当前标签页里保存 |
| `COMPOSER_MODELS` | 不设 | 页面上除默认的 `COMPOSER_MODEL` 之外还能选的模型，逗号分隔。`composer.demo` 会把它设成 Haiku 5.5、Sonnet 5.5、Opus 5.5 |
| `COMPOSER_DAILY_LIMIT` | `200` | 每天最多跑多少次真实模型，离线后端不计数。计数在内存里，服务重启会清零 |
| `COMPOSER_DAILY_BUDGET_USD` | `2` | 每天真实模型最多花多少美元，所有模型合计，按 token 用量估算。每次作曲跑完才记账，所以最多会超出一次作曲的花费 |
| `COMPOSER_MAX_COST_USD` | 不设 | Claude 后端单次请求的费用上限（美元） |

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
| Claude Opus 5.5，一次性修订 | 24/24 | 24/24 | 第一稿全部通过，修订没有触发 |
| Claude Haiku 5.5，一次性修订 | 19/24 | 23/24 | 跑 1 遍；没救回的一条是修跳进时把小节时值改错了 |
| Claude Haiku 5.5，一次性修订 | 64/72 | 72/72 | 跑 3 遍，8 次修订全部救回 |
| Claude Haiku 5.5，修订 Agent | 66/72 | 72/72 | 跑 3 遍，6 次修订全部救回；每次 4 到 8 次工具调用，没有一次被工具拒绝 |

几点说明：

- 两种修订方式在这套用例上都能把需要修订的用例全部救回，**这组数据显示不出谁修得更好**：每组只有 6 到 8 次修订，第一稿也各自随机生成。要比出差别，需要更难、更容易出错的用例。
- 成本相近：72 次运行的 token 费用，修订 Agent 约 0.15 美元，一次性修订约 0.16 美元（按 Haiku 5.5 每百万 token 输入 0.10、输出 0.50 美元计算）。修订 Agent 每次修订多用约 3,400 个输入 token、少用约 1,600 个输出 token，因为它每轮都要带上之前的对话，但只改出错的小节，不重写整段。
- Opus 5.5 第一稿全过，说明这 19 条规则对强模型已经没有区分度。

（上表是早期 24 个用例的结果。下面是加了要求比对和 16 个难用例之后的 40 个用例。）

### 对比实验（40 个用例，2026-12-06）

作曲用 Haiku 5.5（第一行除外），评审用 Sonnet 5.5；除第一行外每个用例跑 2 遍。全部实验约 6.8 美元（按官方单价从记录的 token 数算）。命令在 `evals/run_experiments.sh`。

| 做法 | 规则最终通过 | 所有要求都满足 | 难用例要求满足 | 评审均分 | 每次 token | 每次耗时 |
| --- | --- | --- | --- | --- | --- | --- |
| Opus 5.5，三步 + 修订 Agent | 40/40 | 37/39 | 16/16 | — | 6,825 | 18.3 秒 |
| 一次写完，不修订 | 73/80 | 70/78 | 25/32 | 3.78 | 4,027 | 13.2 秒 |
| 三步，不修订 | 74/80 | 75/78 | 31/32 | 3.80 | 8,077 | 21.6 秒 |
| 三步 + 修订 Agent | 80/80 | 74/78 | 29/32 | 3.82 | 9,245 | 22.6 秒 |
| 三步 + 修订 Agent + 检索 1 首民歌 | 80/80 | 75/78 | 30/32 | 3.83 | 9,132 | 22.4 秒 |
| 三步 + 修订 Agent，写 4 稿挑最好（只跑难用例） | 16/16 | 16/16 | 16/16 | 3.98 | 34,864 | 89.7 秒 |

修订专项评测（初稿故意写错 3 处，Haiku 修订，每组 80 次）：规则编号、可读建议，各自有没有分析工具，四组都是 80/80 修好，每次 6.0 到 6.4 次工具调用；分析工具在 320 次运行里一次都没被调用，只多占了约 1,300 个 token。

评审检验（20 首民歌，154 对，每对两种顺序）：Sonnet 5.5 选中原版 91.6%，调换顺序后一致 88.3%，选 A 的比例 0.52；分项看，打乱小节 80.0%、去掉终止 85.3%、升高半音和全换成主音都是 100%。Haiku 5.5 当评审只有 81.8% 和 76.6%。

结论：

- 拆成三步比一次写完更能读懂文字里的要求（难用例 25/32 对 31/32），代价是一倍的 token。
- 修订 Agent 把规则通过率补到 100%，不影响要求满足率。
- 写 4 稿择优把难用例全部做对，代价是 4 倍的 token 和时间；最好和最差两稿存成了 16 个偏好对。
- 可读反馈、分析工具、检索参考都**没有测出提升**；检索参考也没有照抄（照抄比例平均 6.9%，最高 37.5%）。
- 评审能分出明显的破坏，但对结构问题（打乱小节）不够敏感，各方案的评审均分几乎一样，分不出细微的质量差别。
- 难用例对 Opus 5.5 仍然太容易。要测出更多差别，需要要求曲式、动机发展之类更难的用例。

### 第三轮对比（2026-12-07，40 个用例各 2 遍）

作曲 Haiku 5.5，评审 Sonnet 5.5，约 2.25 美元。命令在 `evals/run_experiments_round3.sh`。

| 做法 | 规则最终 | 所有要求都满足 | pass^2 | 曲式检查分 | 通用结构分 | 评审均分 | 每次 token | 每次耗时 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 三步 + 修订 Agent | 79/80 | 71/78 | 32/40 | — | 0.846 | 3.77 | 9,088 | 22.2 秒 |
| 曲式多 Agent | 80/80 | 72/78 | 35/40 | 0.988 | 0.828 | 3.71 | 19,182 | 31.0 秒 |
| 曲式多 Agent + Skills | 80/80 | 70/78 | 33/40 | 0.987 | 0.842 | 3.70 | 19,907 | 32.0 秒 |

- 曲式多 Agent 能按规划写（曲式检查分 0.988，结构评审在 10 次运行里提了修改），稳定性略好，但通用结构分和评审分没有提高，token 翻倍、慢约 9 秒。
- 提示词缓存（修订专项评测，各 40 次）：约 73% 的输入 token 从缓存读，每次运行费用从 0.00133 降到 0.00085 美元，省 36%。
- Skills：修订专项评测 80 次里只有 4 次加载了 skill，质量没有变化；没用到时只多占约 230 个词的目录。
- 结构度量的局限：不依赖曲式规划的通用结构分，分辨 400 首真实民歌和打乱小节版本的成对准确率只有 0.69（`python -m composer.form`），低于 Sonnet 评审的 80%。

### 有没有照要求写

`composer/adherence.py`。39 个用例标了要求（调性、大小调、拍号、速度范围、小节数、音域、只许用的音），用 music21 从结果里反抽同样的属性逐项比对，报告每项的满足率和“全部要求都满足”的比例。调性分两种：`key` 看规划节点写下的调，`key_detected` 看 music21 从旋律的音里分析出来的调（短旋律噪声大，以要求的调在前两个候选里为准）；关系大小调另列一栏（Text2midi 的 CKD 口径）。

其中 16 个 `hard` 用例的要求只写在提示词文字里，例如“只用 C、D、E、G、A 五个音”“每分钟 50 拍以下”，不通过固定字段传入，考的是模型有没有读懂。

### 大模型评审

`composer/judge.py`。`--judge claude --judge-model claude-sonnet-5-5` 给每个结果按 6 项打 1 到 5 分：结构、和声、节奏、乐器写法、曲式（来自 CoComposer 的评审维度），加上是否符合要求。评审应当用和作曲不同的模型。

评审先经过检验：`python -m composer.judge --backend claude --model ... --tunes 20` 拿 20 首真实民歌当原版，做 4 种破坏（打乱小节、三成的音升高半音、去掉终止、所有音换成主音），让评审在原版和破坏版之间二选一，每对按两种顺序各问一次，报告选中原版的比例（按破坏类型分开）和调换顺序后的一致率。

### 其他对比选项

| 参数 | 作用 |
| --- | --- |
| `--pipeline single` | 一次调用写完规划、旋律、编配，和三步流水线对比 |
| `--exemplars 1` | 写旋律前检索一段真实民歌参考 |
| `--best-of 4` | 每个用例写 4 稿，按规则、要求满足数、评审分挑最好的；最好和最差两稿存进 `preferences.jsonl` |
| `--drafts scripted-flaws` | 修订专项评测：初稿由离线后端故意写错，只让 Claude 做修订，每个用例都一定要修订 |

全套实验的命令在 `evals/run_experiments.sh`。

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
  llm.py       后端接口与 Claude 实现（结构化输出、修订 Agent 的一轮工具调用）
  tools.py     修订 Agent 的四个工具与草稿副本
  agent.py     修订 Agent 的 harness：循环、预算、出错处理、收尾、记录
  review.py    人工审核节点、SQLite 检查点、开始/恢复/继续/查看
  adherence.py 有没有照要求写：反抽属性并逐项比对
  judge.py     大模型评审、四种破坏、评审检验
  corpus.py    从 music21 自带曲库挑出能用的真实民歌
  memory.py    长期偏好、写过的曲子、参考检索、照抄比例
  form.py      曲式规划、分段并行、结构评审 Agent 与结构度量
  observability.py  OpenTelemetry 链路追踪与本地查看
  skills.py    Agent Skills 的加载、校验与 load_skill
skills/        四个 SKILL.md
  mcp_server.py  MCP server
  scripted.py  离线规则后端、规则修订、修订 Agent 的离线策略
  nodes.py     六个节点与路由函数
  graph.py     StateGraph 的连线与 compose() 入口
  render.py    生成 MIDI 与 MusicXML
  api.py       FastAPI 服务、演示页、访问口令和每日上限
  demo.py      一条命令启动演示页
  evaluate.py  批量评测
  __main__.py  命令行
evals/
  cases.json   24 个评测用例
  results/     每次评测的结果和报告
tests/         295 个测试
```

## 测试

```
uv run pytest
```

295 个测试，全部不联网：

| 文件 | 数量 | 覆盖内容 |
| --- | --- | --- |
| `test_theory.py` | 46 | 音高、调性、和弦解析；每条校验规则的触发与不触发 |
| `test_scripted.py` | 42 | 规划的启发式；4 种拍号 × 4 种乐器 × 多个种子和调性下第一稿都能通过校验；注入错误后一次修订即可修复 |
| `test_api.py` | 24 | 正常流程与文件下载；10 种非法请求返回 422；路径穿越被拒绝；后端出错返回 502；设了访问口令后，不带口令的作曲和下载返回 401，`/session` 不向没有口令的人透露任何信息；不在服务器名单里的模型被拒绝；每日的次数上限和美元预算只计真实模型的调用 |
| `test_demo.py` | 3 | 演示页启动入口在本机监听回环地址并打开浏览器；对外监听时没有访问口令就拒绝启动 |
| `test_render.py` | 16 | 三种伴奏织体在四种拍号下都正好填满小节；写出的文件能被 music21 读回且音高一致 |
| `test_graph.py` | 11 | 节点连线；修订循环在次数用完时停止；同一种子端到端可复现；业务约束修正；路由 |
| `test_evaluate.py` | 32 | 用例文件的合法性；24 个用例在离线后端下全部通过；计分口径（模型失败计分、调用失败不计分、崩溃计分）；落盘与续跑；报告与命令行；两种修订方式都能计分 |
| `test_llm.py` | 20 | Claude 请求参数；拒答、截断、无结构化输出的处理；SDK 异常的转换与分类；没有凭据时的提示；用量统计；修订 Agent 一轮的请求参数、tool_use 解析、thinking 块原样保留 |
| `test_agent.py` | 12 | harness 的每条路径：正常交卷、工具报错回传、finish 被拒后继续、预算用完（含一轮内超预算）、没交卷就停、拒答；离线策略端到端修好有错的旋律，以及写错一次后自己改正 |
| `test_tools.py` | 9 | 四个工具的正常结果与各种拒绝情况；改动只落在草稿副本上 |
| `test_review.py` | 12 | 渲染前暂停与批准、拒绝、人工修改后重新校验、修改不合格式时再停、恢复值按 schema 校验、`on_failure` 模式、多个 thread 互不影响；模拟崩溃后从检查点继续且不重跑已完成节点；一个进程暂停退出、另一个进程恢复；检查点按白名单还原 |
| `test_mcp_server.py` | 6 | 列出工具与输入 schema；校验、建草稿、读、改、复查、导出；出错返回 `is_error`；不同 server 实例的草稿互不相通；用 stdio 子进程真正连上 server |
| `test_options.py` | 19 | 选项校验；可读反馈的写法；没交卷时交回最好一稿；没提供的工具被拒绝；三个分析工具；一步写完；偏好和写过的曲子进入规划提示词、用户互不相通、拒绝理由存成偏好、SQLite 重开还在；参考检索按拍号调式并移调；照抄比例能查出移调照抄；多稿择优和偏好对；修订专项评测的混合后端 |
| `test_adherence.py` | 8 | 属性抽取；逐项比对；关系大小调只算部分正确；同音异名；只许用的音；难用例的要求只在文字里 |
| `test_judge.py` | 8 | 民歌缓存的格式；自动配和弦；四种破坏各改了什么；评审走后端接口；两种顺序和统计；能查出永远选 A 的位置偏差；评测里附评审分 |
| `test_form.py` | 10 | 曲式规范化（长度、最后收主音、同名段冲突改变奏）；移调无关的相似度；曲式检查；拼接复用同名段；结构分能分辨真实民歌和打乱版；两波并行写段的 span；评审的修改交给修订 Agent；必须改到点名小节；评审工作区校验结论；评审有自己的 Agent span |
| `test_observability.py` | 6 | 一次作曲一条链路且 span 嵌套正确；GenAI 约定的属性；工具被拒绝时的 `error.type`；审核暂停不算错；节点失败标红；JSONL 导出和树形打印；预算用完停下并交回最好一稿 |
| `test_skills.py` | 11 | 四个 skill 符合规范；五种不合规的写法被拒；目录只含名字和说明；load_skill 返回正文；skills 工具集把目录放进系统提示词；harness 里加载 skill；MCP 资源 |

## 目前的状态与限制

- 要求比对（`adherence.py`）只核对能从结果里反抽出来的属性，如调性、拍号、速度、小节数、音域；“欢快”这类情绪要求没有自动检查。好不好听只靠大模型评审打分，评审本身的准确率也有限（见上文）。
- 用例对 Opus 5.5 已经太容易，修订 Agent 和一次性修订的差别还没测出来。
- 只写单声部旋律加一个伴奏声部，没有力度、连线、装饰音。
- 校验规则是入门级的旋律写作规范，不涉及对位、声部进行。
- 修订节点只改旋律，不改和弦。
