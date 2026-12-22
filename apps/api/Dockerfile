# syntax=docker/dockerfile:1
# Build from the repo root: docker build -f apps/api/Dockerfile -t harness-api .
FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim AS build
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /src
COPY pyproject.toml uv.lock ./
COPY vendor vendor
COPY packages packages
COPY apps/api/pyproject.toml apps/api/pyproject.toml
# Outside packages first, so that a change to our own code doesn't download them again.
RUN --mount=type=cache,target=/root/.cache/uv \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    uv sync --frozen --no-dev --package harness-api --no-install-workspace
COPY apps/api apps/api
RUN --mount=type=cache,target=/root/.cache/uv \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    uv sync --frozen --no-dev --package harness-api --no-editable

FROM python:3.13-slim-bookworm
RUN useradd --system --uid 10001 --create-home app && install -d -o app -g app /app/data
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
# Goes into every audit row: docker build --build-arg CODE_VERSION=$(git rev-parse --short HEAD)
ARG CODE_VERSION=dev
ENV CODE_VERSION=$CODE_VERSION
USER app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/healthz', timeout=2)"]
CMD ["uvicorn", "harness_api.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", "--timeout-graceful-shutdown", "20"]
