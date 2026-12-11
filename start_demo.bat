@echo off
rem Double-click to start the demo page at http://localhost:8001 (the browser opens by itself).
rem With a .env file holding ANTHROPIC_API_KEY the Claude backend works;
rem without it only the two offline backends do. Needs uv: https://docs.astral.sh/uv/
cd /d "%~dp0"
if exist .env (
  uv run --env-file .env python -m composer.demo
) else (
  echo No .env file found: starting with the offline backends only.
  uv run python -m composer.demo
)
pause
