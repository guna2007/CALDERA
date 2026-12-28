FROM python:3.11.15-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy UV_CONCURRENT_DOWNLOADS=3 UV_HTTP_TIMEOUT=120 UV_HTTP_RETRIES=5 PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
ARG SEMANTIC=0
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ "$SEMANTIC" = 1 ]; then set -- --extra semantic; fi && \
    uv sync --locked --no-dev --no-install-project "$@"
COPY src ./src
COPY alembic.ini ./
COPY migrations ./migrations
COPY fixtures ./fixtures
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ "$SEMANTIC" = 1 ]; then set -- --extra semantic; fi && \
    uv sync --locked --no-dev "$@" && useradd --create-home --uid 10001 caldera
USER caldera
CMD ["caldera", "--help"]
