# API, worker and beat all run from this one image.
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --extra s3 --no-install-project
COPY backend/ ./
RUN uv sync --frozen --no-dev --extra s3

FROM python:3.12-slim
RUN useradd --create-home --uid 10001 rms && mkdir -p /data/media && chown rms /data/media
WORKDIR /app
COPY --from=build --chown=rms /app /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 RMS_MEDIA_DIR=/data/media
USER rms
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
