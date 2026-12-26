"""База файлов CRM (S30): раздел «Документы», файл из базы в диалоге, файл в ответе агента."""

import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.accounts.models import Role
from apps.agent import learning, prompt, runner
from apps.agent.models import Draft, Example, Launch, Run
from apps.audit.models import AuditLog
from apps.catalog.models import Product
from apps.channels import service as channels
from apps.channels.models import Channel, Dialog, Member, Message
from apps.jobs import service as jobs
from apps.library import service
from apps.library.models import LibraryFile

from . import test_agent_launch as agent
from . import test_channels as chat
from .conftest import post_json

LIB = "/api/v1/library"
PDF = b"%PDF-1.4 probe"
PNG = chat.PNG + b"probe-picture"
clock, gw, model, world = agent.clock, agent.gw, agent.model, agent.world
gateway_settings = chat.gateway_settings  # ключ вебхука шлюза для тестов


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"


@pytest.fixture
def people(make_user):
    return {
        "tech": make_user(email="tech@example.kz", role=Role.TECHNOLOGIST),
        "keeper": make_user(email="keeper@example.kz", role=Role.CATALOG_KEEPER),
        "accountant": make_user(email="acc@example.kz", role=Role.ACCOUNTANT),
        "manager": make_user(email="mgr@example.kz", role=Role.MANAGER),
    }


def product(name="Мука высший сорт (50кг)", code="П-1") -> Product:
    return Product.objects.create(onec_ref=f"ref-{code}", code=code, name=name,
                                  name_key=name.lower(), synced_at=timezone.now())  # fmt: skip


def put(client, name, data, **fields):
    upload = SimpleUploadedFile(name, data, content_type="application/octet-stream")
    return client.post(LIB, {"file": upload, **fields})


def test_documents_section_uploads_edits_and_archives(client, people, settings, monkeypatch):
    chat.login(client, people["manager"])
    # Менеджер видит раздел «Документы» (T06, вкладка «Роли и экраны»), но не правит базу.
    assert client.get(LIB).status_code == 200
    assert put(client, "проба.pdf", b"%PDF-1.4 proba").status_code == 403
    chat.login(client, people["accountant"])
    assert client.get(LIB).status_code == 200
    assert put(client, "Декларация.pdf", PDF).status_code == 403  # бухгалтер только смотрит

    chat.login(client, people["tech"])
    answer = put(client, "Декларация мука.pdf", PDF, kind="quality")
    assert answer.status_code == 200
    data = answer.json()
    assert (data["title"], data["kind"], data["mime"], data["size"]) == (
        "Декларация мука", "quality", "application/pdf", len(PDF)
    )  # fmt: skip
    item = LibraryFile.objects.get()
    assert (Path(settings.MEDIA_ROOT) / item.path).read_bytes() == PDF
    assert item.path.startswith("library/") and item.uploaded_by == people["tech"]
    for name, body, fields, code in (
        ("Копия.pdf", PDF, {}, "file_exists"),
        ("Вирус.exe", b"MZ", {}, "attachment_type"),
        ("Пусто.pdf", b"", {}, "file_required"),
        ("Прайс.pdf", b"%PDF other", {"kind": "secret"}, "bad_file_kind"),
        ("Прайс.pdf", b"%PDF long", {"title": "Т" * 161}, "too_long"),
    ):
        refused = put(client, name, body, **fields)
        assert refused.json() == {"error": code}, name
    monkeypatch.setattr(channels, "MAX_UPLOAD", 4)
    assert put(client, "Большой.pdf", b"%PDF big").json() == {"error": "file_too_big"}
    monkeypatch.undo()

    flour, sugar = product(), product("Сахар (50кг)", "П-2")
    url = f"{LIB}/{item.pk}"
    changes = {"title": " Декларация  на муку ", "note": "Партия ноябрь",
               "valid_until": "2027-03-01", "product_ids": [flour.pk, sugar.pk]}  # fmt: skip
    data = post_json(client, url, changes).json()
    assert (data["title"], data["valid_until"], data["expired"]) == (
        "Декларация на муку", "2027-03-01", False
    )  # fmt: skip
    assert sorted(row["name"] for row in data["products"]) == ["Мука высший сорт (50кг)",
                                                               "Сахар (50кг)"]  # fmt: skip
    log = AuditLog.objects.filter(action="library.updated").get()
    assert sorted(log.data["fields"]) == ["note", "products", "title", "valid_until"]
    assert "Декларация" not in str(log.data) and "Партия" not in str(log.data)
    for body, code in (
        ({"title": "  "}, "file_title_required"),
        ({"valid_until": "завтра"}, "bad_date"),
        ({"valid_until": "0202-01-05"}, "bad_date"),
        ({"product_ids": [999999]}, "not_found"),
        ({"kind": "secret"}, "bad_file_kind"),
    ):
        assert post_json(client, url, body).json() == {"error": code}, body
    # Тот же запрос второй раз: изменений нет, журнал не растёт.
    post_json(client, url, changes)
    assert AuditLog.objects.filter(action="library.updated").count() == 1
    expired = post_json(client, url, {"valid_until": str(date.today() - timedelta(days=1))})
    assert expired.json()["expired"] is True

    # Поиск: по названию, имени файла и товару. Архив — отдельный список.
    put(client, "Прайс декабрь.pdf", b"%PDF price", kind="price")
    assert [row["title"] for row in client.get(LIB, {"q": "сахар"}).json()["items"]] == [
        "Декларация на муку"
    ]
    assert client.get(LIB, {"kind": "price"}).json()["total"] == 1
    assert post_json(client, f"{url}/archive", {"archived": True}).json()["archived"] is True
    assert client.get(LIB).json()["total"] == 1
    assert client.get(LIB, {"archived": "true"}).json()["items"][0]["id"] == item.pk
    # Тот же файл снова в базе: вернуть архивный нельзя — была бы копия.
    put(client, "Ещё раз.pdf", PDF)
    assert post_json(client, f"{url}/archive", {"archived": False}).json() == {
        "error": "file_exists"
    }
    download = client.get(f"{LIB}/{item.pk}/file")
    assert download.status_code == 200 and b"".join(download.streaming_content) == PDF
    actions = set(AuditLog.objects.values_list("action", flat=True))
    assert {"library.uploaded", "library.archived"} <= actions


def test_document_asks_for_a_new_one_before_it_expires(client, people):
    """Срок сертификата выходил молча: агент переставал его предлагать, а человек, который ведёт
    базу, узнавал об этом от клиента (T62)."""
    keeper = people["keeper"]
    chat.login(client, keeper)
    today = timezone.localdate()
    goods = [product(), product("Сахар", "П-2")]
    left = {"вышел": -1, "сегодня": 0, "скоро": 30, "нескоро": 31}
    ids = {}
    for number, (title, days) in enumerate(left.items()):
        made = put(client, f"{number}.pdf", PDF + bytes([number]), title=title, kind="quality")
        ids[title] = made.json()["id"]
        post_json(client, f"{LIB}/{ids[title]}", {
            "valid_until": str(today + timedelta(days=days)), "note": "партии 2026 года",
            "product_ids": [row.pk for row in goods]})  # fmt: skip
    ids["без срока"] = put(client, "p.png", PNG, title="без срока").json()["id"]

    def due(**query):
        page = client.get(LIB, {"due": "true", **query}).json()
        return page["total"], [row["title"] for row in page["items"]]

    assert due() == (3, ["вышел", "сегодня", "скоро"])  # ближайший срок сверху
    assert due(q="вышел") == (1, ["вышел"])
    assert client.get(f"{LIB}/due").json() == {"count": 3, "asked": 0, "bare": 0}
    marks = {row["title"]: (row["expired"], row["soon"]) for row in client.get(LIB).json()["items"]}
    assert marks == {
        "вышел": (True, False),
        "сегодня": (False, True),
        "скоро": (False, True),
        "нескоро": (False, False),
        "без срока": (False, False),
    }

    # Новый файл встаёт на место прежнего: заново вносить товары не нужно.
    file = SimpleUploadedFile("новый.pdf", PDF + b"next")
    answer = client.post(f"{LIB}/{ids['вышел']}/replace", {"file": file})
    assert answer.status_code == 200, answer.content
    made = answer.json()
    assert made["id"] not in ids.values()
    assert (made["title"], made["kind"], made["note"], made["valid_until"], made["name"]) == (
        "вышел", "quality", "партии 2026 года", None, "новый.pdf")  # fmt: skip
    assert {row["name"] for row in made["products"]} == {row.name for row in goods}
    assert LibraryFile.objects.get(pk=ids["вышел"]).archived_at is not None
    assert due() == (2, ["сегодня", "скоро"])
    log = AuditLog.objects.filter(action__startswith="library.").order_by("-id")[:2]
    assert {(row.action, row.object_id) for row in log} == {
        ("library.uploaded", str(made["id"])), ("library.archived", str(ids["вышел"]))}  # fmt: skip

    # Отказ ничего не меняет: такой файл уже есть, прежний в архиве, файла нет.
    def swap(file_id, data=PDF + b"other"):
        file = SimpleUploadedFile("a.pdf", data)
        reply = client.post(f"{LIB}/{file_id}/replace", {"file": file})
        return reply.status_code, reply.json()["error"]

    count = LibraryFile.objects.count()
    assert swap(ids["сегодня"], PDF + b"next") == (409, "file_exists")
    assert swap(ids["вышел"]) == (409, "file_archived")
    assert swap(999999) == (404, "not_found")
    assert LibraryFile.objects.count() == count and due()[0] == 2

    # Базу ведёт не каждый: менеджер числа и замены не получает.
    chat.login(client, people["manager"])
    assert client.get(f"{LIB}/due").status_code == 403
    assert swap(ids["сегодня"]) == (403, "forbidden")


def test_manager_sends_a_file_from_the_library(client, people, gw, settings):
    item = service.upload(name="Фото муки.png", data=PNG, kind="photo", actor=people["tech"])
    archived = service.upload(name="Старый прайс.pdf", data=PDF, kind="price",
                              actor=people["tech"])  # fmt: skip
    service.set_archived(archived.pk, True, actor=people["tech"])
    line = Channel.objects.create(code="wa7", title="Проба", state="working", mode="send",
                                  owner=people["manager"])  # fmt: skip
    Member.objects.create(channel=line, user=people["manager"])
    chat.hook(client, chat.upsert("wa7", "IN-1"))
    dialog = Dialog.objects.get()
    chat.login(client, people["manager"])
    listed = client.get("/api/v1/chat/library").json()
    assert [row["id"] for row in listed["items"]] == [item.pk]  # архив окно не видит
    preview = client.get(f"/api/v1/chat/library/{item.pk}/file")
    assert preview.status_code == 200 and preview["Content-Disposition"].startswith("inline")
    # Ответ с файлом читается до конца: открытый файл Windows не даёт удалить ниже (T31).
    assert b"".join(preview.streaming_content) == PNG
    assert client.get(f"/api/v1/chat/library/{archived.pk}/file").json() == {
        "error": "file_archived"
    }

    url = f"/api/v1/chat/dialogs/{dialog.pk}/send-library"
    sent = post_json(client, url, {"file_id": item.pk, "caption": "Наша мука"})
    assert sent.status_code == 200
    data = sent.json()
    assert (data["kind"], data["text"], data["library_id"]) == ("image", "Наша мука", item.pk)
    message = Message.objects.get(pk=data["id"])
    assert message.media_path.startswith("channels/wa7/") and message.media_name == "Фото муки.png"
    assert jobs.work_once(chat.later()) is True
    assert gw.sent[-1][2:5] == ("image", "image/png", "Фото муки.png")
    item.refresh_from_db()
    assert item.sent == 1
    assert post_json(client, url, {"file_id": archived.pk}).json() == {"error": "file_archived"}
    (Path(settings.MEDIA_ROOT) / item.path).unlink()
    assert post_json(client, url, {"file_id": item.pk}).json() == {"error": "no_file"}
    assert post_json(client, url, {"file_id": 999999}).json() == {"error": "not_found"}
    log = AuditLog.objects.filter(action="chat.file_sent").get()
    assert log.data["library"] == item.pk


# --- Агент прикладывает файл базы ------------------------------------------------------------


def files_answer(text, files, action="draft"):
    return json.dumps({"action": action, "text": text, "note": "Сводка", "files": files})


def test_agent_picks_only_offered_files(world, clock):
    boss = world["boss"]
    # Фото старше прайса: выше его ставит только совпадение слов с сообщением клиента.
    photo = service.upload(name="Фото глазури.png", data=PNG, kind="photo", actor=boss)
    clock.step(minutes=1)
    price = service.upload(name="Прайс декабрь.pdf", data=PDF, kind="price", actor=boss)
    old = service.upload(name="Декларация 2025.pdf", data=b"%PDF old", kind="quality", actor=boss)
    service.update(old.pk, {"valid_until": "2025-12-31"}, actor=boss)
    gone = service.upload(name="Архив.pdf", data=b"%PDF gone", kind="other", actor=boss)
    service.set_archived(gone.pk, True, actor=boss)
    glaze = product("Глазурь шоколадная (5кг)", "Г-1")
    service.update(photo.pk, {"product_ids": [glaze.pk]}, actor=boss)

    offered = runner.offer_files("Пришлите фото шоколадной глазури")
    assert [row.pk for row in offered] == [photo.pk, price.pk]  # срок истёк и архив — нет
    lines = prompt.file_lines(offered)
    assert lines[0] == f"{photo.pk}: фото товара «Фото глазури»; товары: Глазурь шоколадная (5кг)"

    picked = runner.chosen_files(
        files_answer("Отправляю", [photo.pk, str(price.pk), old.pk, photo.pk, True, "x", None]),
        offered,
    )
    assert picked == [{"id": photo.pk, "title": "Фото глазури"},
                      {"id": price.pk, "title": "Прайс декабрь"}]  # fmt: skip
    assert runner.chosen_files("просто текст", offered) == []
    assert runner.chosen_files(files_answer("x", "12"), offered) == []
    assert runner.chosen_files(files_answer("x", ["²", "9" * 30]), offered) == []  # не падает
    many = [service.upload(name=f"Фото {n}.png", data=PNG + bytes([n]), kind="photo",
                           actor=boss) for n in range(4)]  # fmt: skip
    offered = runner.offer_files("фото")
    assert len(runner.chosen_files(files_answer("x", [row.pk for row in many]), offered)) == 3

    system = prompt.system("", files=True)
    assert '"files"' in system and "Файл прикладывай только из блока «Файлы базы»" in system
    assert '"files"' not in prompt.system("") and "не обещай клиенту файл" in prompt.system("")


def test_agent_attaches_files_in_draft_and_auto_modes(client, world, model, clock, gw,
                                                      monkeypatch):  # fmt: skip
    boss = world["boss"]
    price = service.upload(name="Прайс декабрь.pdf", data=PDF, kind="price", actor=boss)
    agent.launch("first_reply", "draft")
    model.answer = files_answer("Прайс во вложении", [price.pk, 777])
    agent.say("Добрый вечер, пришлите прайс")
    agent.work(clock)
    draft = Draft.objects.get()
    assert draft.files == [{"id": price.pk, "title": "Прайс декабрь"}]
    assert "# Файлы базы" in model.calls[0]["user"]
    assert f"- {price.pk}: прайс «Прайс декабрь»" in model.calls[0]["user"]
    agent.login(client, world["m1"])
    box = client.get(f"{agent.AGENT}/dialogs/{agent.dialog().pk}/draft").json()["draft"]
    assert box["files"] == [{"id": price.pk, "title": "Прайс декабрь"}]
    # Черновик не шлёт файл сам: файл уходит только по кнопке менеджера.
    assert not Message.objects.filter(direction="out").exists()

    # Режим «сам»: текст, потом файл базы. Архивный файл не уходит, журнал знает причину.
    Launch.objects.update(state="off")
    agent.launch("first_reply", "auto")
    gone = service.upload(name="Старый.pdf", data=b"%PDF gone", kind="other", actor=boss)
    model.answer = files_answer("Прайс во вложении", [gone.pk, price.pk])
    other = "77015556677@s.whatsapp.net"
    agent.say("Здравствуйте, нужен прайс", jid=other)
    real_send = runner.send_files

    def archive_first(dialog_id, files):
        service.set_archived(gone.pk, True, actor=boss)
        return real_send(dialog_id, files)

    monkeypatch.setattr(runner, "send_files", archive_first)
    agent.work(clock)
    clock.step(minutes=1)  # файл ждёт в очереди номера паузу после текста
    gw.next_id = "OUT-2"  # у каждого сообщения свой номер в WhatsApp
    agent.work(clock)
    run = Run.objects.filter(dialog__chat_id=other).get()
    assert (run.status, run.files, run.reason) == (
        "sent", [{"id": price.pk, "title": "Прайс декабрь"}], "file_archived"
    )  # fmt: skip
    out = list(Message.objects.filter(dialog__chat_id=other, direction="out").order_by("id"))
    assert [(row.origin, row.kind, row.library_file_id) for row in out] == [
        ("agent", "text", None), ("agent", "file", price.pk)
    ]  # fmt: skip
    assert [row[2] for row in gw.sent[-2:]] == ["Прайс во вложении", "file"]
    price.refresh_from_db()
    assert price.sent == 1
    agent.login(client, world["head"])
    runs = client.get(f"{agent.AGENT}/runs")
    assert runs.status_code == 200
    rows = {row["id"]: row for row in runs.json()["items"]}
    assert rows[run.pk]["files"] == [{"id": price.pk, "title": "Прайс декабрь"}]


def test_examples_remember_library_files(world, clock, gw):
    boss = world["boss"]
    price = service.upload(name="Прайс декабрь.pdf", data=PDF, kind="price", actor=boss)
    agent.say("Здравствуйте, пришлите прайс на муку")
    dialog = agent.dialog()
    item, data = service.for_send(price.pk)
    channels.send_file(world["m1"], dialog.pk, name=item.name, data=data, library_id=item.pk)
    agent.work(clock)
    agent.say("Спасибо, получил")
    learning.learn_dialog(dialog.pk)
    example = Example.objects.get()
    assert example.files == [{"kind": "file", "name": "Прайс декабрь.pdf", "library": price.pk}]
    text = learning.examples_text([example])[0]
    assert f"файл «Прайс декабрь.pdf», файл базы №{price.pk}" in text


def test_files_without_a_product_are_listed_until_someone_names_it(client, people):
    """После загрузки пачкой сертификат без товара не виден в заказе, и CRM об этом молчала
    (T62, круг 114). Прайсу и скану товар не нужен."""
    chat.login(client, people["tech"])
    ids = {
        kind: put(client, f"{kind}.pdf", PDF + kind.encode(), kind=kind).json()["id"]
        for kind in ("quality", "photo", "price", "scan", "other")
    }

    def bare(**query):
        page = client.get(LIB, {"bare": "true", **query}).json()
        assert page["total"] == len(page["items"])
        return {row["id"] for row in page["items"]}

    count = lambda: client.get(f"{LIB}/due").json()["bare"]  # noqa: E731
    assert (bare(), count()) == ({ids["quality"], ids["photo"]}, 2)
    assert bare(kind="photo") == {ids["photo"]} and bare(q="quality") == {ids["quality"]}
    assert client.get(LIB).json()["total"] == 5

    post_json(client, f"{LIB}/{ids['quality']}", {"product_ids": [product().pk]})
    assert (bare(), count()) == ({ids["photo"]}, 1)
    post_json(client, f"{LIB}/{ids['photo']}/archive", {"archived": True})
    assert (bare(), count()) == (set(), 0)
