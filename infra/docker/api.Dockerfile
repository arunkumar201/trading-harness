# syntax=docker/dockerfile:1
# One image for the API, market, core and worker. Build from the repo root.

FROM python:3.13-slim-trixie@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS build
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/opt/venv
RUN pip install --no-cache-dir --root-user-action=ignore uv==0.11.32
WORKDIR /src
# Outside packages first, so a change to our own code doesn't download them again.
# --locked fails the build when uv.lock is out of date, so an image never holds untested versions.
COPY pyproject.toml uv.lock ./
COPY vendor vendor
COPY packages packages
COPY apps/api/pyproject.toml apps/api/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --all-packages --no-dev --no-install-workspace
COPY apps/api apps/api
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --all-packages --no-dev --no-editable

FROM python:3.13-slim-trixie@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534
# LightGBM needs the OpenMP runtime. Debian drops old package versions, so a pinned one breaks later.
# hadolint ignore=DL3008
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin harness \
    && install -d -o 10001 /data /run/harness \
    # Settings keep files in ./data unless told otherwise, and user 10001 can't write in /app.
    && install -d /app && ln -s /data /app/data
COPY --from=build /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
USER 10001
EXPOSE 8000
CMD ["python", "-m", "harness_api", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", \
     "--no-server-header", "--timeout-graceful-shutdown", "20"]
