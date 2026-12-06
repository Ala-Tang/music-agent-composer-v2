#!/usr/bin/env bash
# 2026-12-06 的全套对比实验。作曲用 Haiku 5.5，评审用 Sonnet 5.5（和作曲模型不同，避免自己给自己打分）。
# 每条命令的结果在 evals/results/<名字>/ 或 evals/judge/<名字>/ 下。用同一个名字重跑会跳过已完成的用例。
set -u
cd "$(dirname "$0")/.."
H="uv run --env-file .env python -m composer.evaluate --backend claude --model claude-haiku-5-5 --workers 4"
J="--judge claude --judge-model claude-sonnet-5-5"

echo "== A. judge validation"
uv run --env-file .env python -m composer.judge --backend claude --model claude-sonnet-5-5 --tunes 20 --name judge-sonnet-20
uv run --env-file .env python -m composer.judge --backend claude --model claude-haiku-5-5 --tunes 20 --name judge-haiku-20

echo "== B. Opus on all 40 cases"
uv run --env-file .env python -m composer.evaluate --backend claude --model claude-opus-5-5 --workers 4 --name exp-opus-40

echo "== C. pipeline ablation"
$H --reps 2 $J --pipeline single --max-revisions 0 --name exp-single-norev
$H --reps 2 $J --pipeline staged --max-revisions 0 --name exp-staged-norev
$H --reps 2 $J --pipeline staged --name exp-staged-agent

echo "== D. exemplars"
$H --reps 2 $J --exemplars 1 --name exp-staged-agent-exemplar

echo "== E. revision benchmark (flawed drafts, Haiku revises)"
for fb in rules advice; do
  for ts in basic analysis; do
    $H --reps 2 --drafts scripted-flaws --feedback $fb --toolset $ts --name exp-revise-$fb-$ts
  done
done

echo "== F. best-of-4 on the hard cases"
uv run --env-file .env python -m composer.evaluate --backend claude --model claude-haiku-5-5 --workers 4 $J \
  --only hard-key-meter-text,hard-five-bars,hard-narrow-lullaby,hard-pentatonic,hard-exact-tempo,hard-cheerful-b-minor,hard-zh-d-major-6-8,hard-zh-octave-a-minor,hard-slow-a-flat,hard-jig-e-minor,hard-b-major,hard-twelve-bars-g,hard-zh-pentatonic,hard-sixth-c-major,hard-polka,hard-zh-slow-c-minor \
  --best-of 4 --name exp-hard-best-of-4
echo "== done"
