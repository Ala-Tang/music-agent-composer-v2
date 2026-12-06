"""MCP server：列出工具、调用工具、出错时的返回，以及真正用 stdio 子进程连上去。"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from mcp import Client
from mcp.client.stdio import StdioServerParameters

from composer.mcp_server import build_server

ROOT = Path(__file__).resolve().parent.parent

# C 大调 4/4，四小节，和 conftest 里的合格小曲一样
CHORDS = ["C", "F", "G", "C"]
GOOD = [
    [{"pitch": "C4", "duration": 1}, {"pitch": "D4", "duration": 1}, {"pitch": "E4", "duration": 1}, {"pitch": "G4", "duration": 1}],
    [{"pitch": "A4", "duration": 2}, {"pitch": "G4", "duration": 1}, {"pitch": "F4", "duration": 1}],
    [{"pitch": "G4", "duration": 1}, {"pitch": "B4", "duration": 1}, {"pitch": "D5", "duration": 2}],
    [{"pitch": "C5", "duration": 4}],
]
SONG = {"key": "C major", "time_signature": "4/4", "chords": CHORDS, "melody": GOOD}


def run(coro_fn, server=None):
    async def main():
        async with Client(server if server is not None else build_server()) as client:
            return await coro_fn(client)

    return asyncio.run(main())


def text(result) -> str:
    return result.content[0].text


def test_lists_the_tools_with_input_schemas():
    async def go(client):
        return (await client.list_tools()).tools

    tools = {tool.name: tool for tool in run(go)}
    assert set(tools) == {"validate_melody", "create_draft", "get_bars", "replace_bar", "check_melody", "get_draft"}
    schema = tools["replace_bar"].input_schema
    assert set(schema["required"]) == {"draft_id", "bar", "notes"}
    assert tools["validate_melody"].input_schema["properties"]["time_signature"]["enum"] == ["4/4", "3/4", "2/4", "6/8"]
    assert "19 music-theory rules" in tools["validate_melody"].description


def test_validate_melody_passes_a_good_tune_and_reports_rule_breaks():
    broken = [row[:] for row in GOOD]
    broken[3] = [{"pitch": "D5", "duration": 4}]

    async def go(client):
        good = await client.call_tool("validate_melody", SONG)
        bad = await client.call_tool("validate_melody", {**SONG, "melody": broken})
        return good, bad

    good, bad = run(go)
    assert not good.is_error and good.structured_content["passed"] is True
    assert bad.structured_content["passed"] is False
    assert [e["rule"] for e in bad.structured_content["errors"]] == ["no_cadence"]


def test_draft_workflow_create_read_fix_check_export():
    broken = [row[:] for row in GOOD]
    broken[3] = [{"pitch": "D5", "duration": 4}]

    async def go(client):
        created = text(await client.call_tool("create_draft", {**SONG, "melody": broken}))
        draft_id = created.split("\n")[0].removeprefix("draft_id: ")
        bars = text(await client.call_tool("get_bars", {"draft_id": draft_id, "start": 4, "end": 4}))
        fixed = await client.call_tool(
            "replace_bar", {"draft_id": draft_id, "bar": 4, "notes": [{"pitch": "C5", "duration": 4}]}
        )
        check = text(await client.call_tool("check_melody", {"draft_id": draft_id}))
        export = (await client.call_tool("get_draft", {"draft_id": draft_id})).structured_content
        return created, bars, fixed, check, export

    created, bars, fixed, check, export = run(go)
    assert "no_cadence (bar 4)" in created
    assert "bar 4: chord C" in bars and "D5(74)/4" in bars
    assert not fixed.is_error and "bar 4 replaced" in text(fixed)
    assert check.startswith("PASSED")
    assert export["melody"][3] == [{"pitch": "C5", "duration": 4.0}]
    assert export["edits"] == 1


def test_tool_failures_come_back_as_is_error_with_the_reason():
    async def go(client):
        created = text(await client.call_tool("create_draft", SONG))
        draft_id = created.split("\n")[0].removeprefix("draft_id: ")
        return (
            await client.call_tool("get_bars", {"draft_id": "missing", "start": 1, "end": 1}),
            await client.call_tool("replace_bar", {"draft_id": draft_id, "bar": 2, "notes": [{"pitch": "C4", "duration": 3}]}),
            await client.call_tool("validate_melody", {**SONG, "chords": ["C"]}),
            await client.call_tool("validate_melody", {**SONG, "key": "H major"}),
            await client.call_tool("validate_melody", {**SONG, "time_signature": "5/4"}),
        )

    missing, bad_bar, chord_count, bad_key, bad_meter = run(go)
    assert missing.is_error and "no draft with id 'missing'" in text(missing)
    assert bad_bar.is_error and "durations add up to 3" in text(bad_bar)
    assert chord_count.is_error and "one chord per bar" in text(chord_count)
    assert bad_key.is_error
    assert bad_meter.is_error  # 不在 enum 里，参数校验就被拦下


def test_drafts_are_separate_per_server():
    async def create(client):
        created = text(await client.call_tool("create_draft", SONG))
        return created.split("\n")[0].removeprefix("draft_id: ")

    draft_id = run(create)

    async def look(client):
        return await client.call_tool("check_melody", {"draft_id": draft_id})

    assert run(look).is_error  # 另一个 server 实例里没有这份草稿


def test_runs_over_stdio_as_a_subprocess():
    params = StdioServerParameters(command=sys.executable, args=["-m", "composer.mcp_server"], cwd=str(ROOT))

    async def go(client):
        names = [tool.name for tool in (await client.list_tools()).tools]
        result = await client.call_tool("validate_melody", SONG)
        return names, result

    names, result = run(go, server=params)
    assert "check_melody" in names and "validate_melody" in names
    assert result.structured_content["passed"] is True
