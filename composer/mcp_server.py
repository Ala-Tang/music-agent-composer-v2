"""把乐理校验和修订工具做成一个 MCP server。

MCP（Model Context Protocol）是一个开放协议：工具按统一的格式暴露出来，任何支持
MCP 的客户端（Claude Desktop、Claude Code、Cursor 等）都能列出这些工具、调用它们，
不需要为每个客户端单独写对接代码。

这里暴露的工具和修订 Agent 用的是同一套实现（composer/tools.py 的 MelodyWorkspace）：

    validate_melody   不需要草稿，一次性校验一段旋律（无状态）
    create_draft      建一份草稿，返回 draft_id
    get_bars          查看草稿的若干小节
    replace_bar       改写草稿的一个小节
    check_melody      校验草稿
    get_draft         取回草稿的完整旋律（JSON）

草稿存在 server 进程的内存里，按 draft_id 区分；server 退出就没了。

用 stdio 跑起来（客户端把它当子进程启动，经 stdin/stdout 通信）：

    uv run python -m composer.mcp_server

在 Claude Code 里注册：

    claude mcp add music-composer -- uv run --directory <项目路径> python -m composer.mcp_server
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from composer import theory
from composer.schemas import Arrangement, Bar, CompositionPlan, Melody, Note, Section
from composer.tools import MelodyWorkspace, format_issues

Instrument = Literal["violin", "flute", "piano", "voice"]
TimeSignature = Literal["4/4", "3/4", "2/4", "6/8"]

MAX_DRAFTS = 100  # 内存里最多留这么多份草稿，超出就丢掉最早的


def _workspace(
    key: str,
    time_signature: str,
    chords: list[str],
    melody: list[list[Note]],
    instrument: str,
) -> MelodyWorkspace:
    """把客户端给的参数组装成工作区。参数本身不合法时报 ToolError，让调用方看到原因。"""
    if not melody:
        raise ToolError("melody needs at least one bar")
    if len(chords) != len(melody):
        raise ToolError(f"give one chord per bar: {len(melody)} bars but {len(chords)} chords")
    try:
        theory.parse_key(key)
    except theory.TheoryError as exc:
        raise ToolError(str(exc)) from exc
    plan = CompositionPlan(
        title="MCP draft",
        key=key,
        time_signature=time_signature,
        tempo_bpm=100,
        bars=len(melody),
        mood="",
        sections=[Section(name="A", bars=len(melody))],
        chord_progression=chords,
    )
    return MelodyWorkspace(
        plan,
        Melody(bars=[Bar(notes=notes) for notes in melody]),
        Arrangement(pattern="block", chords=chords),
        instrument,
    )


def build_server() -> MCPServer:
    """每次调用得到一个新的 server（草稿互不相通），测试里每个用例用一个。"""
    server = MCPServer(
        "music-composer",
        instructions=(
            "Music-theory checking and bar-level editing for single-line melodies. "
            "Use validate_melody for a one-off check, or create_draft and then get_bars, "
            "replace_bar and check_melody to repair a melody step by step."
        ),
    )
    drafts: dict[str, MelodyWorkspace] = {}

    def draft(draft_id: str) -> MelodyWorkspace:
        if draft_id not in drafts:
            raise ToolError(f"no draft with id {draft_id!r}; create one with create_draft")
        return drafts[draft_id]

    def ok_or_raise(result) -> str:
        # 工具层的 is_error 对应 MCP 的 ToolError：客户端收到 is_error=True 和原因
        if result.is_error:
            raise ToolError(result.text)
        return result.text

    # Skills 作为 MCP 资源暴露：客户端能列出它们，需要时读正文
    from composer.skills import load_skills

    def make_reader(body: str):
        def reader() -> str:  # 固定地址的资源不能有参数，正文用闭包带进去
            return body

        return reader

    for skill in load_skills().values():
        reader = make_reader(skill.body)
        server.resource(
            f"skill://{skill.name}", name=skill.name, description=skill.description, mime_type="text/markdown"
        )(reader)

    @server.tool()
    def validate_melody(
        key: str,
        time_signature: TimeSignature,
        chords: list[str],
        melody: list[list[Note]],
        instrument: Instrument = "violin",
    ) -> dict[str, Any]:
        """Check a melody against the 19 music-theory rules without creating a draft.

        key looks like "D minor" or "Bb major"; chords has one symbol per bar; melody is a
        list of bars, each a list of notes with a scientific pitch ("C4", "F#5", "rest")
        and a duration in quarter notes.
        """
        report = _workspace(key, time_signature, chords, melody, instrument).validate()
        return {
            "passed": report.passed,
            "errors": [i.model_dump(exclude_none=True) for i in report.errors],
            "warnings": [i.model_dump(exclude_none=True) for i in report.warnings],
            "metrics": report.metrics,
        }

    @server.tool()
    def create_draft(
        key: str,
        time_signature: TimeSignature,
        chords: list[str],
        melody: list[list[Note]],
        instrument: Instrument = "violin",
    ) -> str:
        """Store a melody as an editable draft and return its draft_id with the checker's findings."""
        workspace = _workspace(key, time_signature, chords, melody, instrument)
        if len(drafts) >= MAX_DRAFTS:
            drafts.pop(next(iter(drafts)))
        draft_id = uuid.uuid4().hex[:8]
        drafts[draft_id] = workspace
        return f"draft_id: {draft_id}\n{format_issues(workspace.validate())}"

    @server.tool()
    def get_bars(draft_id: str, start: int, end: int) -> str:
        """Show bars start..end (1-based, inclusive) of a draft: notes, MIDI numbers, chord tones, fill."""
        return ok_or_raise(draft(draft_id).get_bars(start, end))

    @server.tool()
    def replace_bar(draft_id: str, bar: int, notes: list[Note]) -> str:
        """Replace every note of one bar of a draft. Rejected, with reasons, if the bar is invalid."""
        return ok_or_raise(draft(draft_id).replace_bar(bar, [n.model_dump() for n in notes]))

    @server.tool()
    def check_melody(draft_id: str) -> str:
        """Run the full rule checker on a draft and list every remaining error and warning."""
        return ok_or_raise(draft(draft_id).check_melody())

    @server.tool()
    def get_draft(draft_id: str) -> dict[str, Any]:
        """Return the draft's current melody as JSON (a list of bars of notes)."""
        workspace = draft(draft_id)
        return {
            "key": workspace.plan.key,
            "time_signature": workspace.plan.time_signature,
            "chords": workspace.arrangement.chords,
            "melody": [[n.model_dump() for n in bar.notes] for bar in workspace.melody.bars],
            "edits": workspace.edits,
        }

    return server


if __name__ == "__main__":
    # stdio 传输：日志之类的输出不能写到 stdout，否则会破坏协议消息
    build_server().run(transport="stdio")
