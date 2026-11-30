"""Шаг сборки образа: скачивает модели набора и сверяет sha256 файла model.bin.

Запуск: python fetch_models.py. Набор задаёт WHISPER_MODEL, папку — MODELS_DIR.
В работе служба в интернет не ходит: модели лежат в образе.
Шаг читает только models.json: правка другого файла не скачивает модели заново.
"""

import hashlib
import json
import os
import sys
from pathlib import Path

DATA = json.loads((Path(__file__).parent / "models.json").read_text(encoding="utf-8"))


def digest(path: Path) -> str:
    total = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            total.update(block)
    return total.hexdigest()


def check(folder: Path, wanted: str) -> None:
    """Файл model.bin обязан совпасть с закреплённым хешем. Иначе сборка падает."""
    actual = digest(folder / "model.bin")
    if actual != wanted:
        raise SystemExit(f"{folder.name}: sha256 файла model.bin не совпал: {actual}")


def fetch(name: str, root: Path) -> Path:
    from huggingface_hub import snapshot_download

    source = DATA["sources"][name]
    folder = root / name
    snapshot_download(
        source["repo"], revision=source["revision"], local_dir=folder, allow_patterns=DATA["files"]
    )
    check(folder, source["sha256"])
    return folder


def names(preset: str) -> list[str]:
    """Модели набора. Неизвестный набор роняет сборку."""
    if preset not in DATA["presets"]:
        raise SystemExit(f"Нет набора моделей {preset!r}. Наборы: {', '.join(DATA['presets'])}")
    return sorted(set(DATA["presets"][preset].values()))


if __name__ == "__main__":
    root = Path(os.environ.get("MODELS_DIR", "/models"))
    for name in names(os.environ.get("WHISPER_MODEL", "duo")):
        print(f"модель {name}: {fetch(name, root)}", file=sys.stderr, flush=True)
