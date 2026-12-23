"""Текст из файла базы (S74): PDF, Word (.docx), Excel (.xlsx), CSV и TXT.

Агент берёт из текста выдержку под вопрос клиента. Скан без текстового слоя, старые .doc и
.xls, фото, звук и видео текста не дают: распознавание картинок (OCR) система не делает.
Пределы ниже защищают сервер от огромного или «взрывного» архива.
"""

import csv
import io
import re
import zipfile
from pathlib import Path

from defusedxml import ElementTree

from config.text import file_text, fold, storable

MAX_TEXT = 200_000  # знаков текста на 1 файл
MAX_PAGES = 300  # страниц PDF
MAX_PART = 30 * 1024 * 1024  # байт 1 части архива .docx после распаковки
MAX_CELLS = 200_000  # ячеек Excel
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class State:
    OK = "ok"  # текст есть
    EMPTY = "empty"  # файл прочитан, текста нет: скан или пустой лист
    UNSUPPORTED = "unsupported"  # вид файла без текста: фото, .doc, .xls, звук, видео
    FAILED = "failed"  # файл повреждён или больше пределов


def _tidy(text: str) -> str:
    """Пробелы и пустые строки сжаты, текст не длиннее MAX_TEXT."""
    lines = (" ".join(line.split()) for line in text.splitlines())
    text = "\n".join(line for line in lines if line)
    return text[:MAX_TEXT]


def _pdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise ValueError("encrypted")
    parts, size = [], 0
    for page in reader.pages[:MAX_PAGES]:
        piece = page.extract_text() or ""
        parts.append(piece)
        size += len(piece)
        if size > MAX_TEXT:
            break
    return "\n".join(parts)


def _docx(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as box:
        info = box.getinfo("word/document.xml")
        if info.file_size > MAX_PART:
            raise ValueError("too_big")
        root = ElementTree.fromstring(box.read(info))
    lines = []
    for paragraph in root.iter(f"{WORD}p"):
        words = [node.text or "" for node in paragraph.iter(f"{WORD}t")]
        lines.append("".join(words))
    return "\n".join(lines)


def _xlsx(data: bytes) -> str:
    from openpyxl import load_workbook

    book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    lines, cells = [], 0
    try:
        for sheet in book.worksheets:
            lines.append(f"# {sheet.title}")
            for row in sheet.iter_rows(values_only=True):
                values = [str(value) for value in row if value not in (None, "")]
                cells += len(row)
                if values:
                    lines.append(" | ".join(values))
                if cells > MAX_CELLS:
                    return "\n".join(lines)
    finally:
        book.close()
    return "\n".join(lines)


def _plain(data: bytes) -> str:
    text = file_text(data)
    return data.decode("utf-8", errors="replace") if text is None else text


def _csv(data: bytes) -> str:
    rows = csv.reader(io.StringIO(_plain(data)), delimiter=";" if b";" in data[:4096] else ",")
    return "\n".join(" | ".join(cell for cell in row if cell) for row in rows)


READERS = {".pdf": _pdf, ".docx": _docx, ".xlsx": _xlsx, ".csv": _csv, ".txt": _plain}


def extract(name: str, data: bytes) -> tuple[str, str]:
    """Состояние и текст файла. Вид файла — по расширению имени."""
    reader = READERS.get(Path(name).suffix.lower())
    if reader is None:
        return State.UNSUPPORTED, ""
    try:
        # Шрифт PDF без таблицы букв даёт нулевые байты: база их не хранит (T62).
        text = _tidy(storable(reader(data)))
    except Exception:  # noqa: BLE001 — любой сбой разбора чужого файла значит «файл не прочитан»
        return State.FAILED, ""
    return (State.OK, text) if text else (State.EMPTY, "")


def words(text: str) -> set[str]:
    """Слова для сравнения вопроса с текстом: буквы и цифры, от 3 знаков, без регистра.

    «Мёд» и «мед» — 1 слово: сравнение идёт по тому же правилу, что и поиск (config.text.fold)."""
    return {word for word in re.findall(r"[\w-]{3,}", fold(text)) if not word.isdigit()}


def excerpt(text: str, asked: set[str], size: int = 600) -> tuple[int, str]:
    """Лучший кусок текста под вопрос: число общих слов и кусок до size знаков.

    Кусок — абзац с соседями. Слов вопроса в тексте нет — счёт 0 и пустой кусок.
    """
    if not asked or not text:
        return 0, ""
    lines = text.split("\n")
    best, where = 0, -1
    for number, line in enumerate(lines):
        score = len(words(line) & asked)
        if score > best:
            best, where = score, number
    if where < 0:
        return 0, ""
    piece = lines[where]
    left, right = where - 1, where + 1
    while len(piece) < size and (left >= 0 or right < len(lines)):
        if right < len(lines):
            piece = f"{piece}\n{lines[right]}"
            right += 1
        if left >= 0 and len(piece) < size:
            piece = f"{lines[left]}\n{piece}"
            left -= 1
    return best, piece[:size]
