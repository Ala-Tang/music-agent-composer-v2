"""命令行入口。

    uv run python -m composer "a calm waltz for violin" --bars 8
    uv run python -m composer "忧伤的小调旋律" --backend scripted --flaws
    uv run python -m composer "a lively dance in G major" --backend claude
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from composer.graph import compose
from composer.llm import ClaudeBackend, LLMError
from composer.schemas import ComposeRequest
from composer.scripted import ScriptedBackend


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="composer", description="Music Agent Composer")
    parser.add_argument("prompt", help="想要的曲子的文字描述")
    parser.add_argument("--bars", type=int)
    parser.add_argument("--key", help='例如 "D minor"')
    parser.add_argument("--time-signature", choices=["4/4", "3/4", "2/4", "6/8"])
    parser.add_argument("--tempo", type=int)
    parser.add_argument("--instrument", default="violin", choices=["violin", "flute", "piano", "voice"])
    parser.add_argument("--max-revisions", type=int, default=2)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--backend", default="scripted", choices=["scripted", "claude"])
    parser.add_argument("--flaws", action="store_true", help="离线后端故意先写错，演示修订循环")
    parser.add_argument("--out", default="outputs", help="输出目录")
    args = parser.parse_args(argv)

    request = ComposeRequest(
        prompt=args.prompt,
        bars=args.bars,
        key=args.key,
        time_signature=args.time_signature,
        tempo_bpm=args.tempo,
        instrument=args.instrument,
        max_revisions=args.max_revisions,
        seed=args.seed,
    )
    backend = ClaudeBackend() if args.backend == "claude" else ScriptedBackend(inject_flaws=args.flaws)

    try:
        result = compose(request, backend=backend, output_dir=args.out)
    except LLMError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    plan = result.plan
    print(f"backend   {result.backend}")
    print(f"plan      {plan.title} | {plan.key} | {plan.time_signature} | {plan.tempo_bpm} bpm | {plan.bars} bars")
    print(f"chords    {' '.join(result.arrangement.chords)}  ({result.arrangement.pattern})")
    for record in result.history:
        status = "passed" if record.passed else "failed: " + ", ".join(record.rules_failed)
        print(f"check #{record.attempt}  {status}  ({record.warning_count} warnings)")
    print(f"revisions {result.revisions}")
    print(f"validated {result.validation.passed}")
    for kind, name in result.files.items():
        print(f"{kind:<9} {Path(args.out) / name}")
    return 0 if result.validation.passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
