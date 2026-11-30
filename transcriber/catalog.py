"""Модели расшифровки: закреплённые версии и наборы моделей. Данные лежат в models.json.

Замер 30 ноября 2026 года, набор FLEURS, по 8 записей, доля слов с ошибкой:
- small:    русская речь 18%, казахская 91%;
- turbo:    русская речь 5%,  казахская 22%;
- kk-turbo: русская речь 17%, казахская 10%.
Набор duo берёт лучшую модель для каждого языка.

Выбор языка, тот же набор, по 60 записей на язык: модель turbo назвала язык верно
в 120 случаях из 120. Модели base и small путают казахскую речь с русской
в 14–17 случаях из 100: язык определяет только основная модель набора.

Модели:
- turbo — Whisper large-v3-turbo, лицензия MIT;
- kk-turbo — дообучение large-v3-turbo на 1 500 часах казахской речи, лицензия Apache 2.0.
  Исходная модель: shyngys879/kazakh-whisper-large-v3-turbo.

Файл models.json — только данные. Сборка образа скачивает модели заново, когда меняется он.
Правка этого файла модели не скачивает.
"""

import json
from pathlib import Path

_DATA = json.loads((Path(__file__).parent / "models.json").read_text(encoding="utf-8"))
# Имя модели: хранилище Hugging Face, версия хранилища, sha256 файла model.bin.
SOURCES = {
    name: (row["repo"], row["revision"], row["sha256"]) for name, row in _DATA["sources"].items()
}
# Набор: основная модель (main) и модели для отдельных языков (код языка: модель).
# Основная модель определяет язык и расшифровывает все языки без своей модели.
PRESETS = _DATA["presets"]
# Файлы модели в формате CTranslate2. Других файлов сборка не берёт.
FILES = _DATA["files"]


def preset(name: str) -> dict:
    if name not in PRESETS:
        raise SystemExit(f"Нет набора моделей {name!r}. Наборы: {', '.join(PRESETS)}")
    return PRESETS[name]
