"""Шаг сборки образа: скачивает модели набора и сверяет sha256 файла model.bin.

Запуск: python fetch_models.py. Набор задаёт WHISPER_MODEL, папку — MODELS_DIR.
В работе служба в интернет не ходит: модели лежат в образе.
"""

import hashlib
import os
import sys
from pathlib import Path

import catalog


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

    repo, revision, wanted = catalog.SOURCES[name]
    folder = root / name
    snapshot_download(repo, revision=revision, local_dir=folder, allow_patterns=catalog.FILES)
    check(folder, wanted)
    return folder


if __name__ == "__main__":
    root = Path(os.environ.get("MODELS_DIR", "/models"))
    names = sorted(set(catalog.preset(os.environ.get("WHISPER_MODEL", "duo")).values()))
    for name in names:
        print(f"модель {name}: {fetch(name, root)}", file=sys.stderr, flush=True)
