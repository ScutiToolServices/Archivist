# syntax=docker/dockerfile:1
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv
ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH" SERVICE_DATA_DIR=/data SERVICE_HOST=0.0.0.0 SERVICE_PORT=29407
WORKDIR /app

# PaddleOCR needs these system libraries
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 archivist \
    && install -d -o archivist -m 700 /data

COPY pyproject.toml uv.lock ./
ARG BUILTIN=1
RUN set -e; \
  EXTRA_ARGS="--extra service"; \
  [ "$BUILTIN" = "1" ] && EXTRA_ARGS="$EXTRA_ARGS --extra builtin"; \
  uv sync --frozen --no-dev --no-install-project --no-cache $EXTRA_ARGS
COPY src ./src
COPY web ./web
ENV PYTHONPATH=/app/src

# Non-root: browsers and models need user permissions
USER archivist

EXPOSE 29407
CMD ["python", "-m", "scuti_archivist.service"]