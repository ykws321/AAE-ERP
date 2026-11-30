"""Модели расшифровки: закреплённые версии и наборы моделей.

Замер 30 ноября 2026 года, набор FLEURS, по 8 записей, доля слов с ошибкой:
- small:    русская речь 18%, казахская 91%;
- turbo:    русская речь 5%,  казахская 22%;
- kk-turbo: русская речь 17%, казахская 10%.
Набор duo берёт лучшую модель для каждого языка.

Выбор языка, тот же набор, по 60 записей на язык: модель turbo назвала язык верно
в 120 случаях из 120. Модели base и small путают казахскую речь с русской
в 14–17 случаях из 100: язык определяет только основная модель набора.
"""

# Имя модели: хранилище Hugging Face, версия хранилища, sha256 файла model.bin.
SOURCES = {
    "base": (
        "Systran/faster-whisper-base",
        "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66",
        "d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9",
    ),
    "small": (
        "Systran/faster-whisper-small",
        "536b0662742c02347bc0e980a01041f333bce120",
        "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671",
    ),
    "medium": (
        "Systran/faster-whisper-medium",
        "08e178d48790749d25932bbc082711ddcfdfbc4f",
        "9b45e1009dcc4ab601eff815b61d80e60ce3fd8c74c1a14f4a282258286b51ae",
    ),
    # Whisper large-v3-turbo, лицензия MIT.
    "turbo": (
        "dropbox-dash/faster-whisper-large-v3-turbo",
        "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf",
        "e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da",
    ),
    # Дообучение large-v3-turbo на 1 500 часах казахской речи, лицензия Apache 2.0.
    # Исходная модель: shyngys879/kazakh-whisper-large-v3-turbo.
    "kk-turbo": (
        "d1nagul00/kazakh-whisper-turbo-ct2",
        "a9c9cf93b8eed200a9b3f8eb5ab8cca3af2aaa8f",
        "e25e148034d904fe85befdf753e682744e5eb95cefc545388d706d2c3315e51b",
    ),
}

# Набор: основная модель (main) и модели для отдельных языков (код языка: модель).
# Основная модель определяет язык и расшифровывает все языки без своей модели.
PRESETS = {
    "duo": {"main": "turbo", "kk": "kk-turbo"},
    "turbo": {"main": "turbo"},
    "medium": {"main": "medium"},
    "small": {"main": "small"},
    "base": {"main": "base"},
}
# Файлы модели в формате CTranslate2. Других файлов сборка не берёт.
FILES = ["config.json", "model.bin", "tokenizer.json", "vocabulary.*", "preprocessor_config.json"]


def preset(name: str) -> dict:
    if name not in PRESETS:
        raise SystemExit(f"Нет набора моделей {name!r}. Наборы: {', '.join(PRESETS)}")
    return PRESETS[name]
