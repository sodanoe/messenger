FROM node:26.15.1-alpine@sha256:5f34ae846dc28d3666d2929d94301a3cf79ca946c36f467525ee869dfb171e33 AS builder
WORKDIR /app

# Копируем файлы зависимостей и устанавливаем их
COPY package*.json ./
RUN npm config set legacy-peer-deps true && npm ci

# Копируем исходный код
COPY . .
ARG VITE_BUILD_SHA=unknown
ENV VITE_BUILD_SHA=$VITE_BUILD_SHA
RUN NODE_OPTIONS="--max-old-space-size=400" npm run build

# Финальный легковесный образ
FROM alpine:3.25@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e
RUN apk upgrade --no-cache
COPY --from=builder /app/dist /build
USER 65534:65534
HEALTHCHECK --interval=30s --timeout=3s CMD test -s /build/index.html
CMD ["tail", "-f", "/dev/null"]
