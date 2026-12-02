# Builds the dashboard and serves it (plus the API/WSS reverse proxy and automatic HTTPS) with Caddy.
FROM node:22-alpine AS build
WORKDIR /src
COPY dashboard/package.json dashboard/package-lock.json ./
RUN npm ci
COPY dashboard/ ./
RUN npm run build

FROM caddy:2-alpine
COPY --from=build /src/dist /srv/dashboard
COPY infrastructure/docker/Caddyfile /etc/caddy/Caddyfile
