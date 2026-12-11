**English** | [中文](README_zh.md)

# Music Agent Composer

A multi-stage composition agent orchestrated with LangGraph. It takes a one-sentence text description and runs planning, melody writing, arrangement and music-theory validation in order. If validation fails, a tool-calling revision agent inspects the failing bars, rewrites them and re-checks, until the melody passes. The final output is MIDI and MusicXML.

**Live demo:** https://music-agent-composer.onrender.com (access key on request). Type a prompt and get the workflow steps, the score and a MIDI player. It runs on a free instance that sleeps when idle, so the first load can take about a minute.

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

## Workflow

```mermaid
flowchart LR
    S([START]) --> P[planner<br/>key, time signature, tempo, chord progression]
    P --> C[composer<br/>melody]
    C --> A[arranger<br/>accompaniment texture and chords]
    A --> V{validator<br/>music-theory rule check}
    V -- passed, or revisions used up --> R[renderer<br/>MIDI and MusicXML]
    V -- failed --> X[reviser<br/>tool-calling revision agent]
    X --> V
    R --> E([END])
```

- **planner, composer, arranger**: each node makes one LLM call. Each output is a Pydantic model (structured output).
- **reviser** is a tool-calling agent. See the next section.
- **validator** does not call an LLM. It checks the melody with music21 plus deterministic rules.
- **renderer** does not call an LLM. It writes the result to score files.
- Nodes pass data through one `TypedDict` state. The `history` field uses a reducer to accumulate the record of every validation.

## Revision agent

The revision node is not a single call. It is a loop with tools. The model's first message contains only the constraints (key, time signature, chords, range) and the list of problems from the validator. It does not contain the full melody. The model fetches the bars it wants to look at.

| Tool | What it does | When it refuses |
| --- | --- | --- |
| `get_bars` | Shows the notes, MIDI numbers, chord and chord tones of the given bars, and whether the durations fill each bar | Bar number out of range |
| `replace_bar` | Replaces all notes in one bar and reports errors in that bar and its neighbours | Malformed pitch, duration not in the allowed list, durations do not add up to one bar |
| `check_melody` | Runs the full rule check on the current draft | None |
| `finish` | Hands the draft back | Refuses while errors remain, and lists the remaining problems |

All tools are in `composer/tools.py` and work on a copy of the draft. The tool definitions use `strict`, so arguments always match the schema. The loop lives in `composer/agent.py` (the harness). It handles what the model cannot manage on its own:

- **Budget**: the total number of tool calls is capped (default 16). Multiple calls in one turn all count.
- **Error handling**: a refused tool call goes back to the model as a tool_result with `is_error`, and the model corrects itself. The program does not raise.
- **Completion**: the run is done only when `finish` is accepted. The model stopping on its own does not count. The validation result decides.
- **Logging**: every tool call (turn number, tool, arguments, success or not, returned content) is recorded in `revision_trace` and returned with the API response and the eval results.

A policy decides "which tool to call next". `ClaudeBackend.next_turn` calls the Messages API once per turn. The offline backend's `next_turn` follows a fixed routine (check errors, read bars, rewrite bar by bar, re-check, finish). Both go through the same loop and the same tools, so every path in the harness can be tested without network access.

The revision agent has two optional variants, used for comparison experiments:

- **Feedback style** (`--feedback`): `rules` gives the rule ID plus the raw description. `advice` rewrites it as an instruction you can act on directly, for example "bar 4 leaps from C3 to C#5, 25 semitones; lower C#5 an octave to C#4".
- **Analysis tools** (`--toolset analysis`): adds three more tools, `analyze_key`, `interval_profile` and `harmony_check`. They return only a few sentences of conclusions, not raw notes. The harness only executes the tools offered in this run. A call to a tool that was not offered is refused and counts toward the budget.

Also, when the agent does not finish normally (budget used up, or it stopped on its own), it returns the draft with the fewest errors seen during the run, not the last draft.

`reviser="oneshot"` keeps the earlier approach (one call that rewrites the whole melody) for comparison:

```
uv run --env-file .env python -m composer.evaluate --backend claude --model claude-haiku-5-5 --reps 3 --reviser agent
uv run --env-file .env python -m composer.evaluate --backend claude --model claude-haiku-5-5 --reps 3 --reviser oneshot
```

## Form multi-agent

`--pipeline form` (`composer/form.py`) follows the orchestrator-workers pattern:

```
planner -> form_planner (form: A A' B A'', bars per section, ending type, motif)
  -> wave 1: one worker per section of new material, written in parallel with LangGraph Send
  -> wave 2: variation sections written in parallel, using the original section as reference
  -> assemble -> arranger -> validator <-> reviser
  -> structure_critic (structure critic agent) -> change requests go to reviser -> renderer
```

- The brief given to each worker has four parts: goal, output format, constraints, boundaries. A worker gets only the context its own section needs. Results are merged by section name with a custom reducer.
- If a section with a repeated name has a different ending type or length from its first appearance, it is automatically turned into a variation section and rewritten.
- The structure critic agent's tools: `form_report` (ending of each section, similarity of repeated sections, contrast between different sections), `get_bars`, `submit_critique`. It does not edit the melody. It only makes change requests that name specific bars. The revision agent must change the named bars before it can finish.

## Tracing

`composer/observability.py`. Each composition produces one trace. Spans are named by the OpenTelemetry GenAI semantic conventions: `invoke_workflow music-composer` → `node <node>` → `invoke_agent reviser` / `invoke_agent structure-critic` → `execute_tool <tool>`. The Anthropic SDK's own API call spans attach underneath automatically. By default only metadata is recorded (latency, tokens, success or not), not prompts or outputs. A pause for human review is recorded as `composer.paused` and does not count as an error.

```
uv run --env-file .env python -m composer.evaluate --backend claude --pipeline form --only hard-key-meter-text --trace outputs/traces/run.jsonl
uv run python -m composer.observability outputs/traces/run.jsonl
```

## Caching, timeouts and retries, cost budget

- **Prompt caching**: the system prompt has one fixed cache breakpoint. The revision agent's loop adds top-level automatic caching on top, which covers the growing conversation. Tool definitions stay the same every turn. `--no-cache` turns it off for comparison.
- **Timeouts and retries**: handled by the SDK. Timeout 120 seconds, up to 3 retries (timeouts, 429, 5xx and dropped connections, with exponential backoff).
- **Cost budget**: `--max-cost 0.02` sets a USD cap per case, checked before every call. When the budget runs out, the revision agent stops (`cost_budget`) and returns the best draft so far. Usage records cache writes and cache reads separately, and cost is computed with the official multipliers.

## Skills

`skills/` contains four skills written to the [Agent Skills specification](https://agentskills.io/specification): `leap-recovery`, `cadence-writing`, `pentatonic-melody`, `song-form`. With `--toolset skills`, the system prompt holds only each skill's name and description. The revision agent loads the body by calling `load_skill`. `composer/skills.py` validates against the spec (name format, name matches the directory name, description length, body line count). The same skills are also exposed as MCP resources `skill://<name>`.

## Memory

`composer/memory.py`. To turn it on, include `user_id` in the request and pass a LangGraph Store to `compose(..., store=...)` (`memory.open_store(path)` opens the SQLite version).

| Type | What it stores | How it is used |
| --- | --- | --- |
| Long-term preferences | Things like "likes minor keys", "no large leaps" | Put into the prompt at planning time. The reason given when a human reviewer rejects a result is saved as a preference automatically |
| Past pieces | Title, key, time signature and tempo of this user's recent pieces | At planning time the model is told to vary them |
| Reference retrieval | Real folk tunes bundled with music21 (400 picked by `composer/corpus.py`) | Before writing the melody, find one with the same time signature and mode, transpose it to the planned key, and give the first 4 bars to the model as reference (`--exemplars 1`) |

The first two are stored in the Store under the `("users", user_id, ...)` namespace, so users are isolated from each other. Nodes read and write through the `runtime.store` that LangGraph injects. Reference retrieval computes a copying ratio: the share of the longest identical interval sequence between the generated melody and the reference. Copying after transposition is also detected.

## Human review and resuming after interruption

The workflow can stop before rendering and wait for a human to confirm (human-in-the-loop). The paused state is stored in SQLite. After the process exits, you continue with the same `thread_id`. The implementation is in `composer/review.py`, using LangGraph's checkpointer and `interrupt()`.

```
uv run python -m composer.review start "a calm waltz" --thread demo --flaws --max-revisions 0
uv run python -m composer.review status --thread demo
uv run python -m composer.review resume --thread demo --edit 8 "D5:3"
uv run python -m composer.review resume --thread demo --approve
```

Each command is a new process. They are joined through `outputs/checkpoints.sqlite` and the thread_id.

- **Two modes**: `always` stops before every render. `on_failure` stops only when the revisions are used up and validation still fails.
- **Three decisions** (`ReviewDecision`, validated against the schema on resume): `approve` renders the current result. `edit` changes bars with the same `replace_bar` the revision agent uses, then re-validates. If the edit is malformed, it stops again with the reason. `reject` ends without rendering.
- **Continue after a crash**: if the process dies midway (not an interrupt pause), the `continue` command uses `invoke(None, config)` to run on from the last checkpoint. Nodes that already finished are not re-run, so the model is not called twice.
- **Deserialization allowlist**: objects in checkpoints may only be restored as data models from this project's `schemas.py`.
- On resume a node re-executes from the start, so the `human_review` node has no side effects before `interrupt()`.

## MCP server

`composer/mcp_server.py` uses the official MCP Python SDK (`MCPServer` from `mcp` 2.x) to expose the music-theory validation and the revision tools. Any MCP client can call them. Underneath, it uses the same `MelodyWorkspace` as the revision agent.

| Tool | What it does |
| --- | --- |
| `validate_melody` | Validates a melody in one shot without creating a draft, and returns a structured result |
| `create_draft` | Creates an editable draft and returns a `draft_id` |
| `get_bars`, `replace_bar`, `check_melody` | Same as the revision agent's tools, operating by `draft_id` |
| `get_draft` | Returns the full melody of a draft |

```
uv run python -m composer.mcp_server
```

Uses stdio by default. To register it in Claude Code:

```
claude mcp add music-composer -- uv run --directory <project path> python -m composer.mcp_server
```

Input schemas are generated from the functions' type annotations. Expected failures (draft does not exist, wrong bar duration) return `is_error=True` with the reason. Drafts live in the server process's memory, up to 100 of them, and are lost when the server exits.

## Quick start

Requires [uv](https://docs.astral.sh/uv/). The project uses Python 3.12 or later.

```
uv sync
uv run python -m composer "忧伤的小调旋律" --flaws
uv run pytest
```

`--flaws` makes the offline backend deliberately write three errors first, so you can see the full "validation fails → revise → validation passes" cycle:

```
check #1  failed: bar_duration, leap_too_large, no_cadence, out_of_range  (1 warnings)
check #2  passed  (0 warnings)
revisions 1
```

The generated `.musicxml` can be opened in MuseScore to view the score. The `.mid` can be played directly.

### Starting the HTTP service

```
uv run uvicorn composer.api:app --reload
```

| Endpoint | Description |
| --- | --- |
| `GET /` | Demo page: type a prompt, pick a backend, see each workflow step, the score and a MIDI player |
| `GET /health` | Service status and current backend |
| `GET /session` | What the demo page asks first: whether an access key is needed, whether the given one is right, the model, and the model runs left today |
| `POST /compose` | Compose. Returns the plan, melody, arrangement, validation report, the record of each validation, and file URLs |
| `GET /files/{name}` | Download the generated MIDI or MusicXML |
| `GET /docs` | API docs generated by FastAPI |

To start the demo page with the Claude backend and have the browser open by itself, double-click `start_demo.bat`, or run:

```
uv run --env-file .env python -m composer.demo
```

It listens on `127.0.0.1:8001` and defaults to `claude-haiku-5-5`; a picker on the page switches to Sonnet 5.5 or Opus 5.5, which cost about 20 and 40 times as much per token. The server holds the list of models that may be picked (`COMPOSER_MODELS`), and a request naming any other model is rejected. Without a `.env` file only the two offline backends work, and the page says so.

To put the demo on a public address, set `HOST=0.0.0.0` and `PORT`. `composer.demo` refuses to start on a non-local address unless an access key of at least 12 characters is set. The repo includes a `Dockerfile` and a `render.yaml` Blueprint that run it this way on a free [Render](https://render.com/docs/deploy-to-render) web service.

| Variable | Default | Description |
| --- | --- | --- |
| `COMPOSER_ACCESS_KEY` | not set | When set, `/compose` and `/files` need the header `X-Access-Key`. The demo page asks for the key and keeps it for the current tab only |
| `COMPOSER_MODELS` | not set | Comma-separated models the page may pick, besides the default `COMPOSER_MODEL`. `composer.demo` sets it to Haiku 5.5, Sonnet 5.5 and Opus 5.5 |
| `COMPOSER_DAILY_LIMIT` | `200` | Model runs allowed per day; the offline backends are not counted. The count is kept in memory, so it resets on restart |
| `COMPOSER_DAILY_BUDGET_USD` | `2` | Dollars of model usage allowed per day, all models together, estimated from token counts. Recorded after each run, so it can be overshot by one run |
| `COMPOSER_MAX_COST_USD` | not set | Dollar cap for one request on the Claude backend |

Request body:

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

Only `prompt` is required. If `key`, `time_signature`, `tempo_bpm` or `bars` is given, the request value is used. If not, the planner node decides.

## Two backends

Nodes depend on only one interface, `LLMBackend.generate(task, schema, system, user, context)`, which returns an instance of `schema`. There are two implementations behind it:

| Backend | Purpose | Requires |
| --- | --- | --- |
| `scripted` (default) | Offline rule-based backend. Does not call an LLM. Generates and revises with deterministic rules. The same `seed` gives the same piece | Nothing |
| `claude` | Calls Claude through the official Anthropic SDK and gets Pydantic instances directly via structured output | API credentials |

To switch to Claude: copy `.env.example` to `.env` and fill in `ANTHROPIC_API_KEY` (`.env` is already in `.gitignore` and will not be committed). Then have uv read that file:

```
uv run --env-file .env python -m composer "a lively dance in G major" --backend claude
```

You can also skip the file and set the environment variable in the current terminal: `$env:ANTHROPIC_API_KEY = "..."`. Without credentials the command reports `no Claude API credentials found`.

The HTTP service is switched with environment variables (`--env-file .env` works here too):

| Variable | Default | Description |
| --- | --- | --- |
| `COMPOSER_BACKEND` | `scripted` | `scripted` or `claude` |
| `COMPOSER_MODEL` | `claude-opus-5-5` | claude backend only |
| `COMPOSER_EFFORT` | `medium` | claude backend only, `low` to `max` |
| `COMPOSER_OUTPUT_DIR` | `outputs` | Directory for generated files |

The Claude backend enables server-side fallback by default (`fallbacks="default"`): when the model refuses for safety-policy reasons, the API re-runs the request with another model within the same call.

## Validation rules

19 rules in total: 14 `error` and 5 `warning`. An `error` triggers revision. A `warning` is only recorded.

| Rule | Level | What it checks |
| --- | --- | --- |
| `plan_invalid` | error | The key and time signature in the plan can be parsed. If not, return immediately and check nothing further |
| `bar_count` / `chord_count` | error | Number of bars and number of chords match the plan |
| `empty_bar` | error | Every bar has at least one note or rest |
| `bar_duration` | error | The durations in each bar add up to the length set by the time signature |
| `invalid_duration` | error | Durations may only be 0.25, 0.5, 0.75, 1, 1.5, 2, 3, 4 (quarter note = 1) |
| `pitch_parse` / `chord_parse` | error | Pitches and chord symbols can be parsed |
| `out_of_range` | error | Pitches are within the instrument's playable range (violin G3 to E7) |
| `no_notes` | error | The melody has at least one pitched note. If it has none, return immediately |
| `leap_too_large` | error | No leap between adjacent notes is larger than an octave |
| `too_chromatic` | error | At least 85% of notes are in the key (minor keys allow raised 6th and 7th degrees) |
| `weak_harmony` | error | At least 60% of bars start on a chord tone |
| `no_cadence` | error | The last note falls on the tonic chord |
| `cadence_weak` | warning | The last note is in the tonic chord but is not the tonic |
| `out_of_key` / `non_chord_downbeat` | warning | A single out-of-key note; a single bar whose first note is not a chord tone |
| `final_chord` / `too_many_rests` | warning | The final chord is not the tonic chord; rests take up more than half |

Validation also reports several metrics: share of in-key notes, share of bars whose first note is a chord tone, largest leap, range span, share of rests.

## Evaluation

`evals/cases.json` has 24 cases. They cover four instruments, four time signatures, major and minor keys, and prompts in Chinese and English. They fall into three groups: a one-sentence description only (`free`), some parameters given (`partial`), and all parameters fixed (`explicit`). 4 of them carry the `stress` tag: their prompts deliberately push toward rule violations, for example "large leaps" or "fast runs".

```
uv run python -m composer.evaluate
uv run python -m composer.evaluate --flaws
uv run --env-file .env python -m composer.evaluate --backend claude --limit 3
uv run --env-file .env python -m composer.evaluate --backend claude --workers 4 --name claude-opus
```

The first uses the offline rule-based backend. The second makes it write errors first on purpose. The last two use Claude: try 3 cases first, then run the full set. Add `--dry-run` to only list what would run and roughly how many model calls it needs, without calling any backend.

Each eval run writes per-case results `results.jsonl`, a summary `summary.json` and a report `report.md` under `evals/results/<name>/`.

| Metric | Meaning |
| --- | --- |
| First-draft pass rate | Share of cases whose melody passes on the first validation |
| Pass rate after revision | Share of cases that pass before revisions run out |
| Revision recovery | Among cases whose first draft failed, the share that passed after revision |
| Rules failed by first drafts | How many cases violated each rule |
| Usage and latency | Number of model calls, input and output tokens, time per case |

Scoring rules:

- The scorer is the workflow's own rule validator. No LLM does the scoring, so scoring costs nothing and the same output always gets the same score.
- Refusals, truncated output, output that does not match the schema, and workflow crashes all count as a failed case.
- Rate limits, network drops and credential problems are recorded in `errors.jsonl` and are not counted in the pass rate. Running again with the same `--name` retries those cases. Cases that already have results are not re-run.
- Pass rates come with 95% Wilson confidence intervals. With one pass over 24 cases, the interval is more than ten percentage points wide. To compare two models or two prompt versions, use `--reps` to run several times.
- It measures whether the melody follows the rules, not whether it sounds good.

Current results:

| Backend | First-draft pass rate | Pass rate after revision | Notes |
| --- | --- | --- | --- |
| Offline rule-based backend | 24/24 | 24/24 | This backend is written from the rules in the first place. This row is a self-check of the script, not a model result |
| Offline rule-based backend, deliberate errors | 0/24 | 24/24 | Three errors injected per case, all fixed in one revision |
| Claude Opus 5.5, one-shot revision | 24/24 | 24/24 | Every first draft passed, revision was never triggered |
| Claude Haiku 5.5, one-shot revision | 19/24 | 23/24 | 1 run. The one not recovered: while fixing a leap, the model broke the bar's durations |
| Claude Haiku 5.5, one-shot revision | 64/72 | 72/72 | 3 runs, all 8 revisions recovered |
| Claude Haiku 5.5, revision agent | 66/72 | 72/72 | 3 runs, all 6 revisions recovered. 4 to 8 tool calls each, not one refused by a tool |

Notes:

- On this case set, both revision approaches recovered every case that needed revision. **This data does not show which one revises better**: each group has only 6 to 8 revisions, and the first drafts are generated randomly for each. Finding a difference needs harder cases that fail more often.
- Cost is similar: token cost for 72 runs was about 0.15 USD for the revision agent and about 0.16 USD for one-shot revision (at Haiku 5.5 prices of 0.10 USD input and 0.50 USD output per million tokens). Per revision, the revision agent uses about 3,400 more input tokens and about 1,600 fewer output tokens. It carries the earlier conversation every turn, but only changes the failing bars instead of rewriting the whole melody.
- Opus 5.5 passed every first draft, which shows these 19 rules no longer discriminate for a strong model.

(The table above is from the early 24-case set. Below is the 40-case set, after adding requirement checks and 16 hard cases.)

### Comparison experiments (40 cases, 2026-12-06)

Composition uses Haiku 5.5 (except the first row). The judge is Sonnet 5.5. Each case runs 2 times, except in the first row. All experiments cost about 6.8 USD (computed from the recorded token counts at official prices). Commands are in `evals/run_experiments.sh`.

| Approach | Rules passed at the end | All requirements met | Hard-case requirements met | Mean judge score | Tokens per run | Time per run |
| --- | --- | --- | --- | --- | --- | --- |
| Opus 5.5, three steps + revision agent | 40/40 | 37/39 | 16/16 | — | 6,825 | 18.3 s |
| Single call, no revision | 73/80 | 70/78 | 25/32 | 3.78 | 4,027 | 13.2 s |
| Three steps, no revision | 74/80 | 75/78 | 31/32 | 3.80 | 8,077 | 21.6 s |
| Three steps + revision agent | 80/80 | 74/78 | 29/32 | 3.82 | 9,245 | 22.6 s |
| Three steps + revision agent + retrieve 1 folk tune | 80/80 | 75/78 | 30/32 | 3.83 | 9,132 | 22.4 s |
| Three steps + revision agent, write 4 drafts and pick the best (hard cases only) | 16/16 | 16/16 | 16/16 | 3.98 | 34,864 | 89.7 s |

Revision-only eval (first draft has 3 deliberate errors, Haiku revises, 80 runs per group): rule IDs or readable advice, each with and without the analysis tools. All four groups fixed 80/80, with 6.0 to 6.4 tool calls per run. The analysis tools were never called once in 320 runs. They only added about 1,300 tokens.

Judge validation (20 folk tunes, 154 pairs, each pair in both orders): Sonnet 5.5 picked the original 91.6% of the time, was consistent across swapped order 88.3% of the time, and picked A at a rate of 0.52. By corruption type: shuffled bars 80.0%, removed cadence 85.3%, notes raised a semitone and all notes replaced by the tonic both 100%. Haiku 5.5 as judge reached only 81.8% and 76.6%.

Conclusions:

- Splitting the work into three steps follows the requirements written in the text better than a single call (hard cases: 25/32 for a single call vs 31/32 for three steps), at the cost of twice the tokens.
- The revision agent brings the rule pass rate to 100% without affecting the requirement pass rate.
- Writing 4 drafts and picking the best gets every hard case right, at 4 times the tokens and time. The best and worst drafts were saved as 16 preference pairs.
- Readable feedback, analysis tools and reference retrieval **showed no measurable improvement**. Reference retrieval also did not lead to copying (copying ratio averaged 6.9%, maximum 37.5%).
- The judge can tell obvious corruption apart, but it is not sensitive enough to structural problems (shuffled bars). Mean judge scores are nearly identical across approaches, so it cannot separate fine differences in quality.
- The hard cases are still too easy for Opus 5.5. Measuring more differences needs harder cases that ask for form, motivic development and the like.

### Round 3 comparison (2026-12-07, 40 cases, 2 runs each)

Composition Haiku 5.5, judge Sonnet 5.5, about 2.25 USD. Commands are in `evals/run_experiments_round3.sh`.

| Approach | Rules at the end | All requirements met | pass^2 | Form check score | Generic structure score | Mean judge score | Tokens per run | Time per run |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Three steps + revision agent | 79/80 | 71/78 | 32/40 | — | 0.846 | 3.77 | 9,088 | 22.2 s |
| Form multi-agent | 80/80 | 72/78 | 35/40 | 0.988 | 0.828 | 3.71 | 19,182 | 31.0 s |
| Form multi-agent + Skills | 80/80 | 70/78 | 33/40 | 0.987 | 0.842 | 3.70 | 19,907 | 32.0 s |

- The form multi-agent can write to the plan (form check score 0.988; the structure critic requested changes in 10 runs) and is slightly more consistent. But the generic structure score and the judge score did not improve, tokens doubled, and it is about 9 seconds slower.
- Prompt caching (revision-only eval, 40 runs each): about 73% of input tokens are read from cache. Cost per run dropped from 0.00133 to 0.00085 USD, a 36% saving.
- Skills: in 80 runs of the revision-only eval, a skill was loaded only 4 times, with no change in quality. When unused, it only adds a catalog of about 230 words.
- Limits of the structure metric: the generic structure score, which does not depend on the form plan, has a pairwise accuracy of only 0.69 when telling 400 real folk tunes from their shuffled-bar versions (`python -m composer.form`). That is lower than the Sonnet judge's 80%.

### Did it follow the requirements

`composer/adherence.py`. 39 cases are labelled with requirements (key, major or minor, time signature, tempo range, number of bars, range, allowed notes only). music21 extracts the same attributes back from the result and they are compared one by one. The report gives the pass rate of each item and the share where "all requirements are met". Key is checked two ways: `key` looks at the key the planner node wrote down, and `key_detected` looks at the key music21 analyses from the melody's notes (short melodies are noisy, so it counts if the requested key is among the top two candidates). Relative major/minor gets its own column (the CKD measure from Text2midi).

16 of these are `hard` cases whose requirements are written only in the prompt text, for example "use only the five notes C, D, E, G, A" or "below 50 beats per minute". They are not passed through fixed fields. They test whether the model understood the text.

### LLM judge

`composer/judge.py`. `--judge claude --judge-model claude-sonnet-5-5` scores each result from 1 to 5 on 6 items: structure, harmony, rhythm, instrument writing, form (the judging dimensions from CoComposer), plus whether it meets the requirements. The judge should be a different model from the composer.

The judge is validated first: `python -m composer.judge --backend claude --model ... --tunes 20` takes 20 real folk tunes as originals and applies 4 corruptions (shuffle bars, raise 30% of notes by a semitone, remove the cadence, replace every note with the tonic). The judge picks between the original and the corrupted version. Each pair is asked once in each order. The report gives the rate of picking the original (broken down by corruption type) and the consistency rate after swapping the order.

### Other comparison options

| Flag | What it does |
| --- | --- |
| `--pipeline single` | Writes the plan, melody and arrangement in one call, to compare with the three-step pipeline |
| `--exemplars 1` | Retrieves a real folk tune as reference before writing the melody |
| `--best-of 4` | Writes 4 drafts per case and picks the best by rules, number of requirements met, and judge score. The best and worst drafts are saved to `preferences.jsonl` |
| `--drafts scripted-flaws` | Revision-only eval: the offline backend writes a first draft with deliberate errors and Claude only does the revision, so every case needs revision |

Commands for the full set of experiments are in `evals/run_experiments.sh`.

## Design trade-offs

**Validation uses rules, not LLM self-assessment.** Whether durations add up, whether a note is in range: these have definite answers. Checking them with rules is repeatable and free, and the problem list can carry bar numbers and go to the revision node as is. The LLM only does the parts that need creativity.

**LLM output passes two gates.** The first is Pydantic schema validation (guaranteed by structured output). The second is business constraints in code: `normalize_plan` clamps key, time signature, tempo and number of bars to what the system supports, and gives priority to parameters fixed in the request. `_safe_chords` falls back to the plan's chord progression when the number of chords is wrong or a chord cannot be parsed.

**Accompaniment is expanded by code.** The arranger node only picks the texture (block chords, broken chords, bass plus chord) and the chord for each bar. `render.py` expands the actual notes by rule. This way the accompaniment durations are always correct, and the LLM output is shorter.

**The revision loop is capped.** Once `max_revisions` is used up, there is no more revision and the files are rendered as usual, but `validation.passed` is `false`. The caller knows clearly that this result did not pass validation.

**The backend is swappable.** The offline rule-based backend implements the same interface as the Claude backend, so workflow tests need no network access and do not depend on the randomness of LLM output.

## Project structure

```
composer/
  schemas.py   data models: structured output, validation report, request and response
  state.py     LangGraph shared state
  theory.py    pitch, key and chord parsing, and rule validation
  prompts.py   prompts for the four LLM nodes
  llm.py       backend interface and Claude implementation (structured output, one turn of tool calls for the revision agent)
  tools.py     the revision agent's four tools and the draft copy
  agent.py     the revision agent's harness: loop, budget, error handling, completion, logging
  review.py    human review node, SQLite checkpoints, start/resume/continue/status
  adherence.py did it follow the requirements: extract attributes and compare item by item
  judge.py     LLM judge, four corruptions, judge validation
  corpus.py    picks usable real folk tunes from the music21 bundled corpus
  memory.py    long-term preferences, past pieces, reference retrieval, copying ratio
  form.py      form planning, parallel section writing, structure critic agent and structure metric
  observability.py  OpenTelemetry tracing and local viewer
  skills.py    Agent Skills loading, validation and load_skill
skills/        four SKILL.md files
  mcp_server.py  MCP server
  scripted.py  offline rule-based backend, rule-based revision, offline policy for the revision agent
  nodes.py     six nodes and routing functions
  graph.py     StateGraph wiring and the compose() entry point
  render.py    MIDI and MusicXML output
  api.py       FastAPI service, demo page, access key and daily limit
  demo.py      one command to start the demo page
  evaluate.py  batch evaluation
  __main__.py  command line
evals/
  cases.json   24 eval cases
  results/     results and reports of each eval run
tests/         295 tests
```

## Tests

```
uv run pytest
```

295 tests, none of them use the network:

| File | Count | What it covers |
| --- | --- | --- |
| `test_theory.py` | 46 | Pitch, key and chord parsing; each validation rule firing and not firing |
| `test_scripted.py` | 42 | Planning heuristics; first drafts pass validation across 4 time signatures × 4 instruments × multiple seeds and keys; after error injection, one revision fixes them |
| `test_api.py` | 24 | Normal flow and file download; 10 kinds of invalid request return 422; path traversal is rejected; backend errors return 502; with an access key set, compose and downloads return 401 without it and `/session` tells a stranger nothing; a model outside the server's list is rejected; the daily run limit and dollar budget count only model runs |
| `test_demo.py` | 3 | The demo launcher listens on loopback and opens the browser; on a public address it refuses to start without an access key |
| `test_render.py` | 16 | All three accompaniment textures fill bars exactly in all four time signatures; written files can be read back by music21 with matching pitches |
| `test_graph.py` | 11 | Node wiring; the revision loop stops when revisions run out; same seed reproduces end to end; business-constraint fixes; routing |
| `test_evaluate.py` | 32 | Case file validity; all 24 cases pass on the offline backend; scoring rules (model failures are scored, call failures are not, crashes are scored); writing to disk and resuming; report and command line; both revision approaches can be scored |
| `test_llm.py` | 20 | Claude request parameters; handling of refusals, truncation and missing structured output; conversion and classification of SDK exceptions; the message when credentials are missing; usage accounting; request parameters for one revision-agent turn, tool_use parsing, thinking blocks preserved as is |
| `test_agent.py` | 12 | Every harness path: normal finish, tool error passed back, continuing after `finish` is refused, budget used up (including going over budget within one turn), stopping without finishing, refusal; the offline policy fixes a faulty melody end to end, and corrects itself after one wrong write |
| `test_tools.py` | 9 | Normal results and every refusal case of the four tools; changes land only on the draft copy |
| `test_review.py` | 12 | Pause before rendering with approve, reject, re-validation after human edits, stopping again on malformed edits, resume values validated against the schema, `on_failure` mode, multiple threads isolated; continuing from a checkpoint after a simulated crash without re-running finished nodes; one process pauses and exits, another process resumes; checkpoints restored by allowlist |
| `test_mcp_server.py` | 6 | Listing tools and input schemas; validate, create draft, read, edit, re-check, export; errors return `is_error`; drafts isolated between server instances; a real connection to the server through a stdio subprocess |
| `test_options.py` | 19 | Option validation; readable feedback wording; returning the best draft when the agent does not finish; tools not offered are refused; the three analysis tools; single-call writing; preferences and past pieces go into the planning prompt, users are isolated, rejection reasons are saved as preferences, data survives reopening SQLite; reference retrieval by time signature and mode, with transposition; copying ratio detects transposed copying; best-of-n and preference pairs; mixed backend for the revision-only eval |
| `test_adherence.py` | 8 | Attribute extraction; item-by-item comparison; relative major/minor counts as only partly correct; enharmonic equivalents; allowed notes only; hard-case requirements appear only in the text |
| `test_judge.py` | 8 | Folk tune cache format; automatic chord assignment; what each of the four corruptions changes; the judge goes through the backend interface; both orders and statistics; detects position bias of always picking A; judge scores attached in evals |
| `test_form.py` | 10 | Form normalization (length, last section ends on the tonic, same-name section conflicts become variations); transposition-invariant similarity; form check; assembly reuses same-name sections; structure score separates real folk tunes from shuffled versions; spans for the two parallel waves of section writing; critic's change requests go to the revision agent; named bars must be changed; critic workspace validation conclusions; the critic has its own agent span |
| `test_observability.py` | 6 | One trace per composition with correctly nested spans; GenAI convention attributes; `error.type` when a tool is refused; review pause does not count as an error; failed nodes marked red; JSONL export and tree printing; stopping when the budget runs out and returning the best draft |
| `test_skills.py` | 11 | The four skills meet the spec; five kinds of non-compliant skill are rejected; the catalog holds only names and descriptions; load_skill returns the body; the skills toolset puts the catalog into the system prompt; loading a skill inside the harness; MCP resources |

## Current status and limitations

- The requirement check (`adherence.py`) only covers properties that can be read back from the result, such as key, time signature, tempo, bar count and range. Mood words like "cheerful" are not checked automatically. Whether it sounds good is scored only by an LLM judge, and the judge itself has limited accuracy (see above).
- The cases are already too easy for Opus 5.5. The difference between the revision agent and one-shot revision has not been measured yet.
- It writes only a single-voice melody plus one accompaniment part. No dynamics, slurs or ornaments.
- The validation rules are entry-level melody-writing conventions. They do not cover counterpoint or voice leading.
- The revision node only changes the melody, not the chords.
