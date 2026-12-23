"""База знаний (S74): текст из PDF, Word и Excel, поиск по тексту, выдержки агенту."""

import io
import zipfile

import pytest
from django.utils import timezone
from openpyxl import Workbook
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from apps.agent import prompt
from apps.clients import importer
from apps.jobs import service as jobs
from apps.library import service
from apps.library import text as texts
from apps.library.models import LibraryFile
from config.text import file_text

from . import test_agent_launch as agent

clock, gw, model, world = agent.clock, agent.gw, agent.model, agent.world


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"


def pdf(*lines: str) -> bytes:
    """PDF с текстовым слоем. Латиница: базовый шрифт PDF не знает кириллицы."""
    out = io.BytesIO()
    page = canvas.Canvas(out, pagesize=A4)
    for number, line in enumerate(lines):
        page.drawString(72, 800 - 20 * number, line)
    page.save()
    return out.getvalue()


def scan_pdf() -> bytes:
    """PDF без текста: так выглядит скан."""
    out = io.BytesIO()
    page = canvas.Canvas(out, pagesize=A4)
    page.rect(72, 600, 200, 100, fill=1)
    page.save()
    return out.getvalue()


WORD_XML = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
    "{body}</w:body></w:document>"
)


def docx(*paragraphs: str, raw: str | None = None) -> bytes:
    body = "".join(f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as box:
        box.writestr("word/document.xml", raw if raw is not None else WORD_XML.format(body=body))
    return out.getvalue()


def xlsx(rows) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "Прайс"
    for row in rows:
        sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


# --- Текст из файла ------------------------------------------------------------------------


def test_text_from_pdf_word_excel_csv_and_txt():
    state, text = texts.extract("spec.pdf", pdf("Glaze white 5 kg", "Shelf life 12 months"))
    assert state == "ok" and "Shelf life 12 months" in text
    state, text = texts.extract(
        "Спецификация.DOCX", docx("Глазурь белая", "Срок хранения 12 месяцев")
    )
    assert (state, text) == ("ok", "Глазурь белая\nСрок хранения 12 месяцев")
    state, text = texts.extract("прайс.xlsx", xlsx([["Товар", "Цена"], ["Глазурь", 2400], [None]]))
    assert (state, text) == ("ok", "# Прайс\nТовар | Цена\nГлазурь | 2400")
    state, text = texts.extract("список.csv", "Товар;Цена\nКакао;3100\n".encode("cp1251"))
    assert (state, text) == ("ok", "Товар | Цена\nКакао | 3100")
    assert texts.extract("заметка.txt", "  Доставка   по\n\n Алматы ".encode()) == (
        "ok", "Доставка по\nАлматы")  # fmt: skip


def test_files_without_text_say_why():
    assert texts.extract("скан.pdf", scan_pdf()) == ("empty", "")
    assert texts.extract("фото.png", b"\x89PNG") == ("unsupported", "")
    assert texts.extract("старый.doc", b"\xd0\xcf\x11\xe0") == ("unsupported", "")
    assert texts.extract("битый.pdf", b"%PDF-1.4 broken") == ("failed", "")
    assert texts.extract("битый.docx", b"PK not a zip") == ("failed", "")


def test_word_file_with_xml_entities_is_refused():
    """Файл Word с сущностями XML («взрыв» при разборе) система не читает."""
    bomb = ('<?xml version="1.0"?><!DOCTYPE w [<!ENTITY a "aaaaaaaaaa">'
            '<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>&b;</w:t></w:r></w:p></w:body></w:document>")  # fmt: skip
    assert texts.extract("бомба.docx", docx(raw=bomb)) == ("failed", "")


def test_text_is_cut_to_the_limit(monkeypatch):
    monkeypatch.setattr(texts, "MAX_TEXT", 10)
    assert texts.extract("длинный.txt", ("слово " * 50).encode()) == ("ok", "слово слов")


def test_excerpt_takes_the_best_paragraph_with_neighbours():
    text = "Общие сведения\nГлазурь белая 5 кг\nСрок хранения 12 месяцев при +18\nДоставка"
    score, piece = texts.excerpt(text, texts.words("Какой срок хранения у глазури?"), size=60)
    assert score == 2 and piece.startswith("Глазурь белая") and "Срок хранения 12" in piece
    assert texts.excerpt(text, texts.words("цена какао"), size=60) == (0, "")
    assert texts.words("Срок 12 мес, Срок!") == {"срок", "мес"}


# --- Файлы базы в системе -----------------------------------------------------------------

SPEC = docx("Глазурь белая 5 кг", "Срок хранения глазури 12 месяцев")


def test_new_file_gets_its_text_by_the_job_and_search_finds_it(
    world, django_capture_on_commit_callbacks
):
    boss = world["boss"]
    with django_capture_on_commit_callbacks(execute=True):
        data = docx("Глазурь белая 5 кг", "Срок хранения 12 месяцев")
        item = service.upload(name="Спецификация глазури.docx", data=data, kind="quality",
                              actor=boss)  # fmt: skip
    assert item.text_state == ""  # текст читает задание, а не запрос загрузки
    assert jobs.work_once(timezone.now()) is True
    item.refresh_from_db()
    assert (item.text_state, item.text) == ("ok", "Глазурь белая 5 кг\nСрок хранения 12 месяцев")
    rows, total = service.search("месяцев")
    assert total == 1 and rows[0].pk == item.pk and rows[0].text_chars == len(item.text)
    assert service.search("какао")[1] == 0


def test_file_missing_on_disk_is_failed_not_stuck(world):
    item = service.upload(name="Паспорт.pdf", data=pdf("Passport"), kind="quality",
                          actor=world["boss"])  # fmt: skip
    LibraryFile.objects.filter(pk=item.pk).update(path="library/gone.pdf")
    service._text_job({})
    assert LibraryFile.objects.get(pk=item.pk).text_state == "failed"


def test_excerpts_skip_archive_and_expired_documents(world):
    boss = world["boss"]
    spec = service.upload(name="Спецификация.docx", data=SPEC, kind="quality", actor=boss)
    old = service.upload(name="Старая.docx", data=docx("Срок хранения глазури 6 месяцев"),
                         kind="quality", actor=boss)  # fmt: skip
    gone = service.upload(name="Архив.docx", data=docx("Срок хранения глазури 3 месяца"),
                          kind="other", actor=boss)  # fmt: skip
    service._text_job({})
    service.update(old.pk, {"valid_until": "2025-12-31"}, actor=boss)
    service.set_archived(gone.pk, True, actor=boss)
    found = service.excerpts("Какой срок хранения у глазури?")
    assert [row["id"] for row in found] == [spec.pk]
    assert "12 месяцев" in found[0]["excerpt"] and found[0]["title"] == "Спецификация"
    assert service.excerpts("ок") == [] and service.excerpts("цена какао") == []


def test_agent_gets_excerpts_from_the_knowledge_base(world, model, clock):
    boss = world["boss"]
    service.upload(name="Спецификация.docx", data=SPEC, kind="quality", actor=boss)
    service._text_job({})
    agent.launch("first_reply", "learn")
    agent.say("Какой срок хранения у белой глазури?")
    agent.work(clock)
    user = model.calls[-1]["user"]
    assert "# Выдержки из базы знаний" in user and "Срок хранения глазури 12 месяцев" in user
    assert "«Выдержки из базы знаний»" in model.calls[-1]["system"]
    # Без выдержек блока нет.
    assert "Выдержки" not in prompt.user(dialog=agent.dialog(), messages=[], deal_facts={},
                                         instruction="", previous="")  # fmt: skip


def test_pdf_with_a_zero_byte_does_not_hold_other_files(world, monkeypatch):
    """Postgres не хранит нулевой байт: запись падала, и файлы после этого ждали вечно (T62)."""
    boss = world["boss"]
    first = service.upload(name="Паспорт.pdf", data=pdf("Passport"), kind="quality", actor=boss)
    second = service.upload(name="Срок.txt", data="12 месяцев".encode(), kind="quality", actor=boss)
    monkeypatch.setitem(texts.READERS, ".pdf", lambda data: "Глазурь\0 белая \ud83d")
    service._text_job({})
    for item in (first, second):
        item.refresh_from_db()
    assert (first.text_state, first.text) == ("ok", "Глазурь белая ?")
    assert (second.text_state, second.text) == ("ok", "12 месяцев")


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1251", "utf-16"])
def test_text_file_is_read_in_every_encoding_excel_writes(encoding):
    data = "Клиент;Телефон\nКафе «Лён»;+7 727 000 00 01".encode(encoding)
    assert file_text(data) == "Клиент;Телефон\nКафе «Лён»;+7 727 000 00 01"
    assert texts.extract("прайс.txt", data)[0] == "ok"
    rows = importer.read_book(data, "клиенты.csv")[0].rows
    assert [cells for _, cells in rows][1] == ["Кафе «Лён»", "+7 727 000 00 01"]
    assert file_text(b"\x98") is None and file_text(b"\xff\xfe\x00") is None
