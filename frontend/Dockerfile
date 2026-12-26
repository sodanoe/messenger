FROM node:26.15.1-alpine@sha256:5f34ae846dc28d3666d2929d94301a3cf79ca946c36f467525ee869dfb171e33 AS builder
WORKDIR /app

# Копируем файлы зависимостей и устанавливаем их
COPY package*.json ./
# npm may omit a failed optional native dependency; validate Rolldown
# before continuing, retrying only the same locked install.
RUN npm config set legacy-peer-deps true && \
    for attempt in 1 2 3; do \
      if npm ci --include=optional --fetch-retries=4 && \
         node --input-type=module -e 'await import("rolldown")'; then exit 0; fi; \
      echo "Locked native dependency install failed (attempt $attempt/3)" >&2; \
    done; exit 1

# Копируем исходный код
COPY . .
ARG VITE_BUILD_SHA=unknown
ENV VITE_BUILD_SHA=$VITE_BUILD_SHA
RUN NODE_OPTIONS="--max-old-space-size=400" npm run build

# Финальный легковесный образ
FROM alpine:3.25@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e
RUN apk upgrade --no-cache
COPY --from=builder /app/dist /build
# This is a one-shot VPS artifact publisher, not the serving container.
# The established publisher moves /build into a root-owned host mount.
# Keep that compatibility; API and standalone Nginx run non-root.
USER root
HEALTHCHECK --interval=30s --timeout=3s CMD test -s /build/index.html
CMD ["tail", "-f", "/dev/null"]
