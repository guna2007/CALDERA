FROM node:22.14.0-bookworm-slim AS dashboard
WORKDIR /dashboard
COPY dashboard/package*.json ./
RUN npm ci
COPY dashboard/ ./
RUN npm run build:live

FROM caddy:2.10.2-alpine
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=dashboard /dashboard/dist/live /srv
RUN caddy validate --config /etc/caddy/Caddyfile
USER 10001:10001
