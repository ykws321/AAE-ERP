# Образ сервера. Сборка: docker compose build backend
FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /bin/uv

WORKDIR /app

# Сначала зависимости: этот слой Docker берёт из кэша, пока uv.lock не изменился.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev

COPY . .

# Статические файлы консоли. Значения ключей здесь нужны только для сборки.
RUN APP_ENV=prod SECRET_KEY=build-only DB_PASSWORD=build-only python manage.py collectstatic --noinput

# Папка вложений сообщений. Том Docker получает владельца папки при первом запуске.
RUN useradd --system --no-create-home app && mkdir -p /srv/media && chown app /srv/media
USER app

EXPOSE 8000

# При запуске контейнер применяет миграции, после восстановления из копии останавливает рассылки
# (D-361), строит таблицы из сырого слоя 1С и стартует сервер.
# Потоки: запрос, который ждёт модель ИИ, шлюз WhatsApp или медленный телефон, занимает 1 из 24
# мест, а не 1 из 3. С 3 местами 3 черновика агента сразу останавливали CRM у всех (T62, D-241).
# keep-alive 0: соединение с Caddy живёт 1 запрос. Иначе запись попадала бы в закрытое соединение.
CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py after_restore && python manage.py rebuild_tables && exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3 --threads 8 --keep-alive 0 --timeout 120 --limit-request-line 8190 --access-logfile - --no-control-socket"]
