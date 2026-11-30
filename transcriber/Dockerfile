# Образ службы расшифровки голосовых. Сборка: docker compose --profile voice build transcriber
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HUB_DISABLE_TELEMETRY=1

# Версия av закреплена: faster-whisper 1.2.1 не работает с av 19.
RUN pip install --no-cache-dir faster-whisper==1.2.1 av==15.1.0

WORKDIR /app
COPY server.py selfcheck.py ./
RUN python selfcheck.py

# Модель лежит в томе /models: первый запрос скачивает её 1 раз.
RUN useradd --system --no-create-home app && mkdir -p /models && chown app /models
USER app
ENV HF_HOME=/models/hf

EXPOSE 8090
CMD ["python", "server.py", "8090"]
