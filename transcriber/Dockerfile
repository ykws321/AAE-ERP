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

# Модель лежит в образе: служба в работе не ходит в интернет.
# small — обычный ПК; base — слабый ПК; medium — сильный ПК.
ARG WHISPER_MODEL=small
ENV WHISPER_MODEL=${WHISPER_MODEL}
RUN python -c "import os; from faster_whisper import download_model; download_model(os.environ['WHISPER_MODEL'], cache_dir='/models')"
ENV HF_HUB_OFFLINE=1

COPY server.py selfcheck.py ./
RUN python selfcheck.py

RUN useradd --system --no-create-home app && chmod -R a+rX /models
USER app

EXPOSE 8090
HEALTHCHECK --interval=10s --timeout=5s --start-period=60s --retries=6 \
    CMD ["python", "-c", "import json,urllib.request as u; raise SystemExit(0 if json.load(u.urlopen('http://127.0.0.1:8090/health', timeout=3))['loaded'] else 1)"]
CMD ["python", "server.py", "8090"]
