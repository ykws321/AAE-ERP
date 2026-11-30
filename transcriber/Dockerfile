# Образ службы расшифровки голосовых. Сборка: docker compose --profile voice build transcriber
FROM python:3.13-slim

# Телеметрия библиотек выключена. Библиотека onnxruntime шлёт её с версии 1.29.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HUB_DISABLE_TELEMETRY=1 \
    ORT_DISABLE_TELEMETRY=1 \
    HF_HOME=/models/hf \
    MODELS_DIR=/models

# Версии и хеши всех библиотек закреплены: requirements.txt. Новый список: см. README.md.
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir --require-hashes -r requirements.txt

# Модели лежат в образе: служба в работе не ходит в интернет.
# Наборы моделей и их закреплённые версии: models.json. Слой с моделями (2,4 ГБ для duo)
# Docker берёт из кэша, пока не изменились models.json и fetch_models.py.
ARG WHISPER_MODEL=duo
ENV WHISPER_MODEL=${WHISPER_MODEL}
COPY models.json fetch_models.py ./
RUN python fetch_models.py && rm -rf /models/*/.cache /models/hf
ENV HF_HUB_OFFLINE=1

COPY catalog.py server.py selfcheck.py ./
RUN python selfcheck.py

RUN useradd --system --no-create-home app && chmod -R a+rX /models
USER app

EXPOSE 8090
HEALTHCHECK --interval=10s --timeout=5s --start-period=120s --retries=6 \
    CMD ["python", "-c", "import json,urllib.request as u; raise SystemExit(0 if json.load(u.urlopen('http://127.0.0.1:8090/health', timeout=3))['loaded'] else 1)"]
CMD ["python", "server.py", "8090"]
