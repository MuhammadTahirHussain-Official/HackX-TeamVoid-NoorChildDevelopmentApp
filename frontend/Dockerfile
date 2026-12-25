# The built app and the web server (TLS, headers, /api proxy). Build from the repository root.
FROM node:22-alpine@sha256:83d923b3c7447fd998cbada9d918d67f64efc7375a104f4ce681f0e8cd496400 AS build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend ./
RUN npm run build

FROM caddy:2-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0
COPY infra/caddy/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/build /srv
RUN adduser -D -u 10001 web && mkdir -p /data /config && chown -R web /data /config
USER 10001
EXPOSE 8080 8443
HEALTHCHECK --interval=15s --timeout=5s --retries=10 CMD ["wget", "-qO-", "http://localhost:2020/"]
