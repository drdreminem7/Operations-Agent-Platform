FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY alembic.ini ./
COPY migrations ./migrations

RUN uv sync --locked --no-dev && useradd --system --uid 10001 --create-home aiops

USER aiops

EXPOSE 8000

CMD ["uv", "run", "--no-sync", "uvicorn", "ai_ops.api.app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

