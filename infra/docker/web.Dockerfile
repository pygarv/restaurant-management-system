# Builds both frontends and serves them with Caddy, which also proxies /api and /ws.
FROM node:22-alpine AS build
RUN corepack enable
WORKDIR /src
COPY frontend/ ./
RUN pnpm install --frozen-lockfile && pnpm -r build

FROM caddy:2-alpine
COPY --from=build /src/apps/guest/dist /srv/guest
COPY --from=build /src/apps/ops/dist /srv/ops
COPY infra/docker/Caddyfile /etc/caddy/Caddyfile
