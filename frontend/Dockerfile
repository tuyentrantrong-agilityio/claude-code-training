# syntax=docker/dockerfile:1
# Static site served by nginx, which also proxies /api and /mcp to the API.
# Build context: frontend/    docker build -t recapz-web frontend

FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

# Unprivileged nginx: runs as a non-root user and listens on 8080.
FROM nginxinc/nginx-unprivileged:1.27-alpine AS runtime
# Files in /etc/nginx/templates are rendered with envsubst at start (only defined variables).
COPY deploy/nginx.conf.template /etc/nginx/templates/default.conf.template
COPY deploy/security-headers.conf /etc/nginx/snippets/security-headers.conf
COPY --from=build /app/dist /usr/share/nginx/html
ENV API_UPSTREAM=api:8000 \
    DNS_RESOLVER=127.0.0.11 \
    CLIENT_MAX_BODY_SIZE=600m
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s --start-period=5s --retries=5 \
    CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/healthz"]
