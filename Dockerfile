# The demo page as a container: `python -m composer.demo` on 0.0.0.0:$PORT.
# It refuses to start unless COMPOSER_ACCESS_KEY is set (see composer/demo.py).
FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.11.5 /uv /bin/uv

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

# Dependencies first, so this layer is rebuilt only when the lock file changes.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY composer ./composer
COPY skills ./skills
COPY data ./data

ENV PATH="/app/.venv/bin:$PATH" \
    HOST=0.0.0.0 \
    PORT=10000
EXPOSE 10000
CMD ["python", "-m", "composer.demo"]
