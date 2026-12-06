"""Skills：按规范校验、三层加载、load_skill 工具、MCP 资源。"""

from __future__ import annotations

import asyncio

import pytest
from mcp import Client

from composer.agent import AgentTurn, ToolCall, run_agent
from composer.graph import compose
from composer.mcp_server import build_server
from composer.nodes import WorkflowOptions
from composer.schemas import ComposeRequest
from composer.scripted import ScriptedBackend
from composer.skills import LOAD_SKILL_SPEC, SkillError, catalog, load_skills, parse_skill
from composer.tools import TOOLSETS, MelodyWorkspace
from tests.conftest import GOOD_ROWS, make_arrangement, make_melody, make_plan


def write_skill(root, folder, front, body="Do the thing."):
    path = root / folder / "SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text(f"---\n{front}\n---\n{body}\n", encoding="utf-8")
    return path


def test_bundled_skills_follow_the_spec():
    skills = load_skills()
    assert set(skills) == {"cadence-writing", "leap-recovery", "pentatonic-melody", "song-form"}
    for skill in skills.values():
        assert skill.path.parent.name == skill.name
        assert len(skill.description) <= 1024 and "Use when" in skill.description
        assert skill.body.count("\n") < 500


@pytest.mark.parametrize(
    ("folder", "front", "message"),
    [
        ("good-one", "name: Good_One\ndescription: x", "lowercase"),
        ("other", "name: good\ndescription: x", "must match the directory"),
        ("good", "name: good", "description is required"),
        ("good", "name: good\ndescription: " + "x" * 1100, "at most 1024"),
        ("good", "description: x", "name is required"),
    ],
)
def test_invalid_skills_are_rejected(tmp_path, folder, front, message):
    with pytest.raises(SkillError, match=message):
        parse_skill(write_skill(tmp_path, folder, front))


def test_catalog_has_only_names_and_descriptions():
    skills = load_skills()
    text = catalog(skills)
    assert "load_skill" in text
    for skill in skills.values():
        assert f"- {skill.name}: {skill.description}" in text
        assert skill.body.splitlines()[0] not in text  # 正文不在第一层里
    assert catalog({}) == ""


def test_load_skill_tool_returns_the_body():
    ws = MelodyWorkspace(make_plan(), make_melody(GOOD_ROWS), make_arrangement(), "violin")
    result = ws.run("load_skill", {"name": "leap-recovery"})
    assert result.text.startswith("# Leap recovery") and ws.skills_loaded == ["leap-recovery"]
    missing = ws.run("load_skill", {"name": "nope"})
    assert missing.is_error and "available" in missing.text
    assert TOOLSETS["skills"][-1] is LOAD_SKILL_SPEC and LOAD_SKILL_SPEC["strict"]


def test_skills_toolset_puts_the_catalog_in_the_system_prompt(tmp_path):
    seen = {}

    class Spy(ScriptedBackend):
        def next_turn(self, *, system, messages, tools, workspace):
            seen["system"], seen["tools"] = system, [t["name"] for t in tools]
            return super().next_turn(system=system, messages=messages, tools=tools, workspace=workspace)

    compose(ComposeRequest(prompt="x"), Spy(inject_flaws=True), tmp_path, options=WorkflowOptions(toolset="skills"))
    assert "- cadence-writing:" in seen["system"] and "load_skill" in seen["tools"]


def test_agent_can_load_a_skill_through_the_harness(good_rows):
    good_rows[3] = [("D5", 4)]

    class Policy:
        turns = [
            [("load_skill", {"name": "cadence-writing"})],
            [("replace_bar", {"bar": 4, "notes": [{"pitch": "C5", "duration": 4}]})],
            [("finish", {"summary": "ended on C"})],
        ]

        def next_turn(self, *, system, messages, tools, workspace):
            calls = [ToolCall(id=f"c{len(self.turns)}", name=n, input=a) for n, a in self.turns.pop(0)]
            return AgentTurn(tool_calls=calls, content=[{"type": "tool_use", "id": c.id, "name": c.name, "input": c.input} for c in calls])

    ws = MelodyWorkspace(make_plan(), make_melody(good_rows), make_arrangement(), "violin")
    run = run_agent(Policy(), ws, system="S", user="U", tools=TOOLSETS["skills"])
    assert run.stop == "finished" and run.trace[0].tool == "load_skill" and run.trace[0].ok


def test_mcp_server_exposes_skills_as_resources():
    async def go():
        async with Client(build_server()) as client:
            listed = await client.list_resources()
            body = await client.read_resource("skill://song-form")
            return listed, body

    listed, body = asyncio.run(go())
    uris = {str(r.uri) for r in listed.resources}
    assert {"skill://song-form", "skill://leap-recovery"} <= uris
    assert body.contents[0].text.startswith("# Song form")
