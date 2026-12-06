"""链路追踪（OpenTelemetry）。

一次作曲会产生这样一棵 span 树：

    invoke_workflow music-composer         整次作曲（compose）
      node planner / composer / ...        LangGraph 的每个节点
        chat claude-haiku-5-5 ...          Anthropic SDK 自动产生的 API 调用 span
      node reviser
        invoke_agent reviser               修订 Agent
          execute_tool get_bars            每次工具调用
          execute_tool replace_bar
          ...

span 名字和属性按 OpenTelemetry 的 GenAI 语义约定（gen_ai.*）命名，所以 Langfuse、
Phoenix、Jaeger 这些后端不需要额外映射就能看懂。Anthropic SDK（2.x）自带的 span 用的是
全局注册的 tracer provider，会自动挂在我们的 span 下面，成为同一条链路。

默认只记元数据（名字、耗时、token 数、成功与否），不记提示词和模型输出：
用户的提示词可能有隐私，要看内容时再打开。

本地不需要任何后端：JsonlSpanExporter 把每个 span 写成一行 JSON，
`python -m composer.observability <文件>` 把它打印成树。
"""

from __future__ import annotations

import json
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional, Sequence

from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult

TRACER_NAME = "music-agent-composer"


def tracer():
    return trace.get_tracer(TRACER_NAME)


@contextmanager
def span(name: str, **attributes: Any) -> Iterator[Any]:
    """开一个 span；值为 None 的属性不写。出异常时记下异常并标成失败，再原样抛出。"""
    from opentelemetry.trace import Status, StatusCode

    with tracer().start_as_current_span(name, record_exception=False, set_status_on_exception=False) as current:
        for key, value in attributes.items():
            if value is not None:
                current.set_attribute(key, value)
        try:
            yield current
        except BaseException as exc:
            # 人工审核用 interrupt() 暂停时 LangGraph 会抛 GraphInterrupt：那是正常的暂停，不算失败
            if type(exc).__name__ == "GraphInterrupt":
                current.set_attribute("composer.paused", True)
            else:
                current.record_exception(exc)
                current.set_status(Status(StatusCode.ERROR, str(exc)[:200]))
                current.set_attribute("error.type", type(exc).__name__)
            raise


class JsonlSpanExporter(SpanExporter):
    """每个结束的 span 写一行 JSON。不需要任何外部后端。"""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        with self.path.open("a", encoding="utf-8") as handle:
            for item in spans:
                handle.write(json.dumps(_to_dict(item), ensure_ascii=False) + "\n")
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        return None


def _to_dict(item: ReadableSpan) -> dict[str, Any]:
    context = item.get_span_context()
    return {
        "name": item.name,
        "trace_id": format(context.trace_id, "032x"),
        "span_id": format(context.span_id, "016x"),
        "parent_id": format(item.parent.span_id, "016x") if item.parent else None,
        "start_ns": item.start_time,
        "duration_ms": round((item.end_time - item.start_time) / 1e6, 2) if item.end_time else None,
        "status": item.status.status_code.name,
        "attributes": {k: v for k, v in (item.attributes or {}).items()},
    }


def setup_tracing(path: Optional[str | Path] = None, exporter: Optional[SpanExporter] = None) -> TracerProvider:
    """注册一个全局 tracer provider。path 写 JSONL；exporter 可以传别的（测试里用内存的）。

    OpenTelemetry 全局只能设一次 provider，所以重复调用时往已有的 provider 上加 exporter。
    """
    current = trace.get_tracer_provider()
    provider = current if isinstance(current, TracerProvider) else TracerProvider()
    if path is not None:
        provider.add_span_processor(SimpleSpanProcessor(JsonlSpanExporter(path)))
    if exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    if provider is not current:
        trace.set_tracer_provider(provider)
    return provider


def print_tree(path: str | Path, trace_id: Optional[str] = None, out=sys.stdout) -> None:
    """把 JSONL 里的 span 打印成树，每行显示耗时和关键属性。"""
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    if trace_id is None and rows:
        trace_id = rows[-1]["trace_id"]  # 默认看最后一条链路
    rows = [r for r in rows if r["trace_id"] == trace_id]
    children: dict[Optional[str], list[dict]] = {}
    ids = {r["span_id"] for r in rows}
    for row in sorted(rows, key=lambda r: r["start_ns"]):
        parent = row["parent_id"] if row["parent_id"] in ids else None
        children.setdefault(parent, []).append(row)

    keep = (
        "gen_ai.tool.name",
        "gen_ai.request.model",
        "gen_ai.usage.input_tokens",
        "gen_ai.usage.output_tokens",
        "composer.tool.ok",
        "composer.agent.stop",
        "error.type",
    )

    def walk(parent: Optional[str], depth: int) -> None:
        for row in children.get(parent, []):
            attrs = {k: v for k, v in row["attributes"].items() if k in keep}
            extra = " ".join(f"{k.split('.')[-1]}={v}" for k, v in attrs.items())
            flag = "" if row["status"] != "ERROR" else " [ERROR]"
            print(f"{'  ' * depth}{row['name']}  {row['duration_ms']} ms{flag}  {extra}".rstrip(), file=out)
            walk(row["span_id"], depth + 1)

    print(f"trace {trace_id}: {len(rows)} spans", file=out)
    walk(None, 0)


if __name__ == "__main__":
    print_tree(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
