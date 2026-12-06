#!/usr/bin/env bash
# 2026-12-07 第三轮：曲式多 Agent、Skills、提示词缓存、链路追踪。作曲 Haiku 5.5，评审 Sonnet 5.5。
set -u
cd "$(dirname "$0")/.."
H="uv run --env-file .env python -m composer.evaluate --backend claude --model claude-haiku-5-5 --workers 4"
J="--judge claude --judge-model claude-sonnet-5-5"

echo "== G. form multi-agent vs staged+agent"
$H --reps 2 $J --pipeline staged --name r3-staged-agent
$H --reps 2 $J --pipeline form --name r3-form

echo "== H. form + skills"
$H --reps 2 $J --pipeline form --toolset skills --name r3-form-skills

echo "== I. caching on vs off (revision benchmark)"
$H --drafts scripted-flaws --no-cache --name r3-revise-nocache
$H --drafts scripted-flaws --name r3-revise-cache

echo "== J. revision benchmark + skills"
$H --reps 2 --drafts scripted-flaws --toolset skills --name r3-revise-skills

echo "== K. one traced run"
uv run --env-file .env python -m composer.evaluate --backend claude --model claude-haiku-5-5 --pipeline form \
  --only hard-key-meter-text --trace outputs/traces/r3-form.jsonl --name r3-traced
echo "== done"
