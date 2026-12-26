# ── Stage 1: Сборка ──────────────────────────────────────────
FROM python:3.15.3-alpine@sha256:13776e2caf0d34b5e76aedb7cec8682d4912b694e2cfda15ec7391124c1d211b AS builder

# Установка зависимостей для сборки (удаляем после использования)
RUN apk upgrade --no-cache && apk add --no-cache \
    gcc musl-dev libffi-dev \
    jpeg-dev zlib-dev

WORKDIR /app

# 1. Сначала обновляем pip и ставим зависимости (этот слой кэшируется)
COPY requirements.txt requirements.lock ./
RUN python -m pip install --no-cache-dir --upgrade pip==26.3.1 setuptools==84.2.1 && \
    python -m pip install --no-cache-dir \
    --root-user-action=ignore \
    --prefix=/install -r requirements.txt

COPY app/scripts/fetch_api_docs.py /tmp/fetch_api_docs.py
RUN python /tmp/fetch_api_docs.py /docs-assets

# ── Stage 2: Финальный образ ──────────────────────────────────
FROM python:3.15.3-alpine@sha256:13776e2caf0d34b5e76aedb7cec8682d4912b694e2cfda15ec7391124c1d211b

# Настройки для Python:
# 1. Не писать .pyc файлы.
# 2. Моментальный вывод логов в консоль (важно для Docker)
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/usr/local/bin:$PATH"

RUN apk upgrade --no-cache && apk add --no-cache libjpeg libstdc++ tzdata

WORKDIR /app

# Копируем только установленные библиотеки
COPY --from=builder /install /usr/local
RUN python -m pip install --no-cache-dir --upgrade pip==26.3.1 setuptools==84.2.1 && python -m pip check
# Копируем код приложения (этот слой меняется часто)
COPY LICENSE THIRD_PARTY_NOTICES.md ./
COPY alembic.ini ./
COPY alembic/ alembic/
COPY app/ app/
COPY --from=builder /docs-assets app/_docs_assets/

# Настройка прав
RUN adduser -D appuser && mkdir -p /app/media && chown -R appuser:appuser /app
USER appuser

HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=6 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=4).close()"
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--ws-max-size", "1024"]
