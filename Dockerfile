# ── Stage 1: Сборка ──────────────────────────────────────────
FROM python:3.12-alpine AS builder

# Установка зависимостей для сборки (удаляем после использования)
RUN apk add --no-cache \
    gcc musl-dev libffi-dev \
    jpeg-dev zlib-dev

WORKDIR /app

# 1. Сначала обновляем pip и ставим зависимости (этот слой кэшируется)
COPY requirements.txt requirements.lock ./
RUN pip install --no-cache-dir \
    --root-user-action=ignore \
    --prefix=/install -r requirements.txt

COPY app/scripts/fetch_api_docs.py /tmp/fetch_api_docs.py
RUN python /tmp/fetch_api_docs.py /docs-assets

# ── Stage 2: Финальный образ ──────────────────────────────────
FROM python:3.12-alpine

# Настройки для Python:
# 1. Не писать .pyc файлы.
# 2. Моментальный вывод логов в консоль (важно для Docker)
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/usr/local/bin:$PATH"

RUN apk add --no-cache libjpeg libstdc++ tzdata

WORKDIR /app

# Копируем только установленные библиотеки
COPY --from=builder /install /usr/local
RUN python -m pip check
# Копируем код приложения (этот слой меняется часто)
COPY alembic.ini ./
COPY alembic/ alembic/
COPY app/ app/
COPY --from=builder /docs-assets app/_docs_assets/

# Настройка прав
RUN adduser -D appuser && mkdir -p /app/media && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--ws-max-size", "1024"]
