# Demo image for Render's free plan: both frontends, the API, a Celery worker and Caddy in one
# container, because the free plan has one web service and no background workers.
# Production uses infra/compose instead.
FROM node:22-alpine AS web
RUN corepack enable
WORKDIR /src
COPY frontend/ ./
# The guest app is served under /guest on the same address; the ops app bakes that path into
# its QR codes. Render passes service env vars as build args, so render.yaml can override it.
ARG VITE_GUEST_ORIGIN=/guest
ENV VITE_GUEST_ORIGIN=$VITE_GUEST_ORIGIN
RUN pnpm install --frozen-lockfile && pnpm --filter ./apps/ops build && VITE_BASE=/guest/ pnpm --filter ./apps/guest build

FROM python:3.12-slim AS api
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/ ./
RUN uv sync --frozen --no-dev

FROM caddy:2-alpine AS caddy

FROM python:3.12-slim
RUN useradd --create-home --uid 10001 rms && mkdir -p /data/media && chown rms /data/media
WORKDIR /app
COPY --from=api --chown=rms /app /app
COPY --from=web /src/apps/guest/dist /srv/guest
COPY --from=web /src/apps/ops/dist /srv/ops
COPY --from=caddy /usr/bin/caddy /usr/local/bin/caddy
COPY infra/render/Caddyfile /etc/caddy/Caddyfile
COPY infra/render/start.sh /usr/local/bin/start.sh
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 RMS_MEDIA_DIR=/data/media PORT=10000
USER rms
EXPOSE 10000
CMD ["bash", "/usr/local/bin/start.sh"]
