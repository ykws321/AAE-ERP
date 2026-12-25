"""Почтовый ящик как канал (S25): разбор письма, подключение, чтение, ответ, запреты."""

from datetime import UTC, datetime, timedelta
from email.header import Header
from email.message import EmailMessage

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.channels import mail, openers, service
from apps.channels.models import Channel, Dialog, Message, Stop
from apps.clients.models import Client
from apps.deals.models import Deal
from apps.jobs import service as jobs
from config.text import storable

from .conftest import do_login, post_json

CHAT = "/api/v1/chat"
BOX = "sales@aae.kz"
SECRET = "probe-mail-password"


def letter(*, sender="Айгуль <aigul@cafe.kz>", subject="Прайс на глазурь", text="Пришлите прайс",
           html="", message_id="<m1@cafe.kz>", files=(), headers=None) -> bytes:  # fmt: skip
    message = EmailMessage()
    message["From"] = sender
    message["To"] = BOX
    message["Subject"] = subject
    message["Message-ID"] = message_id
    message["Date"] = "Tue, 01 Dec 2026 10:00:00 +0500"
    for name, value in (headers or {}).items():
        message[name] = value
    if html:
        message.set_content(html, subtype="html")
    else:
        message.set_content(text)
    for name, mime, data in files:
        main, sub = mime.split("/")
        message.add_attachment(data, maintype=main, subtype=sub, filename=name)
    return message.as_bytes()


# --- Разбор письма ------------------------------------------------------------------------


def test_parse_takes_sender_subject_text_and_files():
    raw = letter(text="Добрый день!\nПришлите прайс.\n\nOn Mon, 30 Nov 2026 Sales wrote:\n> старое",
                 files=[("счёт.pdf", "application/pdf", b"%PDF-probe")])  # fmt: skip
    parsed = mail.parse(raw, BOX)
    assert (parsed["address"], parsed["name"], parsed["subject"]) == (
        "aigul@cafe.kz", "Айгуль", "Прайс на глазурь")  # fmt: skip
    # Цитата прошлого письма отрезана.
    assert parsed["text"] == "Добрый день!\nПришлите прайс."
    assert parsed["message_id"] == "<m1@cafe.kz>"
    assert parsed["sent_at"] == datetime(2026, 12, 1, 5, 0, tzinfo=UTC)
    assert [(f["name"], f["mime"], f["data"], f["lost"]) for f in parsed["files"]] == [
        ("счёт.pdf", "application/pdf", b"%PDF-probe", False)]  # fmt: skip


def test_parse_drops_quoted_lines_inside_the_text():
    raw = letter(text="Согласны.\n> Цена 2400 тенге за кг\n> до пятницы\nЖдём счёт.")
    assert mail.parse(raw, BOX)["text"] == "Согласны.\nЖдём счёт."


def test_parse_turns_html_into_text_without_scripts():
    html = ("<html><head><style>p{color:red}</style></head><body><p>Цена &amp; срок?</p>"
            "<script>alert(1)</script><div>Спасибо</div></body></html>")  # fmt: skip
    assert mail.parse(letter(html=html), BOX)["text"] == "Цена & срок?\n\nСпасибо"


def test_parse_skips_own_letters_robots_and_bad_senders():
    assert mail.parse(letter(sender=f"Отдел продаж <{BOX.upper()}>"), BOX) is None
    for header in ({"List-Id": "<news.shop.kz>"}, {"Auto-Submitted": "auto-replied"},
                   {"Precedence": "bulk"}):  # fmt: skip
        assert mail.parse(letter(headers=header), BOX) is None, header
    # Отправитель без адреса — так его приносит IMAP: слово в кодировке письма.
    # Python 3.15 не собирает письмо с таким полем сам (T45): строку меняем в готовых байтах.
    bad = letter(sender="probe@sender.kz").replace(
        b"From: probe@sender.kz", b"From: " + Header("без адреса", "utf-8").encode().encode()
    )
    assert b"=?utf-8?" in bad
    assert mail.parse(bad, BOX) is None
    # Обычное письмо с «Auto-Submitted: no» — письмо человека.
    assert mail.parse(letter(headers={"Auto-Submitted": "no"}), BOX) is not None


def test_parse_gives_long_message_id_a_short_key():
    parsed = mail.parse(letter(message_id="<" + "x" * 300 + "@cafe.kz>"), BOX)
    assert parsed["message_id"].endswith("@mail>") and len(parsed["message_id"]) < 60


def test_reply_subject_and_checks():
    assert mail.reply_subject("Re: RE: Fwd: Прайс") == "Re: Прайс"
    assert mail.reply_subject("Ответ: Счёт") == "Re: Счёт"
    assert mail.reply_subject("") == ""
    assert mail.valid_address("sales@aae.kz") and not mail.valid_address("sales@aae")
    assert not mail.valid_address("a b@aae.kz") and not mail.valid_address("<x>@aae.kz")
    assert mail.valid_host("imap.mail.kz") and not mail.valid_host("imap..kz")
    assert not mail.valid_host("-imap.kz") and not mail.valid_host("imap.kz/x")


# --- Ящик в системе -----------------------------------------------------------------------


@pytest.fixture
def staff(make_user):
    return {
        "m1": make_user(email="m1@example.kz", role=Role.MANAGER, first_name="Тимур"),
        "head": make_user(email="head@example.kz", role=Role.SALES_HEAD),
        "boss": make_user(email="boss@example.kz", role=Role.PLATFORM_OWNER),
    }


def login(client, user):
    client.logout()
    do_login(client, email=user.email)


class FakeBox:
    """Ящик для тестов: письма лежат в списке, отправка пишет письма в список."""

    def __init__(self):
        self.inbox: list[tuple[int, bytes]] = []
        self.sent = []
        self.error = None
        self.validity = 7

    def check(self, settings, password):
        assert password == SECRET
        if self.error:
            raise self.error
        return {"uidvalidity": self.validity, "uid": max((uid for uid, _ in self.inbox), default=0)}

    def fetch(self, settings, password, *, after, validity):
        if self.error:
            raise self.error
        found = [(uid, raw) for uid, raw in self.inbox if uid > after]
        mails = [p for _, raw in found if (p := mail.parse(raw, settings["address"]))]
        return {"uidvalidity": self.validity, "uid": max([after, *(u for u, _ in found)]),
                "mails": mails}  # fmt: skip

    def send(self, settings, password, message):
        if self.error:
            raise self.error
        self.sent.append(message)
        return str(message["Message-ID"])


@pytest.fixture
def box(monkeypatch, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"
    fake = FakeBox()
    for name in ("check", "fetch", "send"):
        monkeypatch.setattr(mail, name, getattr(fake, name))
    return fake


MAILBOX = {"kind": "email", "title": "Почта продаж", "mail_address": BOX,
           "imap_host": "imap.aae.kz", "imap_port": 993, "smtp_host": "smtp.aae.kz",
           "smtp_port": 465, "mail_password": SECRET}  # fmt: skip


def new_box(client, staff, **extra):
    login(client, staff["head"])
    body = {**MAILBOX, "owner_id": staff["m1"].pk, **extra}
    return post_json(client, f"{CHAT}/channels", body)


def test_sales_head_adds_mailbox_and_password_stays_secret(client, staff, box):
    made = new_box(client, staff)
    assert made.status_code == 200, made.content
    data = made.json()
    assert (data["kind"], data["mail_address"], data["mail_login"], data["state"]) == (
        "email", BOX, BOX, "new")  # fmt: skip
    assert data["mail_password_set"] is True and SECRET not in made.content.decode()
    channel = Channel.objects.get()
    assert channel.code == f"mail{channel.pk}" and SECRET not in channel.mail_secret
    # Пароль не идёт в журнал.
    assert all(SECRET not in str(row.data) for row in AuditLog.objects.all())
    for bad in ({"mail_address": "sales@aae"}, {"imap_host": "imap..kz"}, {"smtp_port": 0},
                {"imap_host": ""}, {"kind": "telegram"}):  # fmt: skip
        answer = post_json(client, f"{CHAT}/channels", {**MAILBOX, **bad})
        assert answer.status_code == 422, bad
    # Менеджер ящик не добавляет.
    login(client, staff["m1"])
    assert post_json(client, f"{CHAT}/channels", MAILBOX).status_code == 403


def test_connect_reads_new_letters_only_and_makes_a_lead(client, staff, box):
    box.inbox.append((40, letter(message_id="<old@cafe.kz>", text="Старое письмо")))
    channel_id = new_box(client, staff).json()["id"]
    connected = post_json(client, f"{CHAT}/channels/{channel_id}/connect").json()
    assert (connected["state"], connected["link_error"]) == ("working", "")
    # Письмо до подключения система не читает.
    box.inbox.append((41, letter(files=[("фото.png", "image/png", b"\x89PNG-probe")])))
    box.inbox.append((42, letter(sender="Рассылка <news@shop.kz>", message_id="<n@shop.kz>",
                                 headers={"List-Id": "<news.shop.kz>"})))  # fmt: skip
    service._mail_job({})
    dialog = Dialog.objects.get()
    assert (dialog.chat_id, dialog.phone, dialog.title, dialog.unread) == (
        "aigul@cafe.kz", "", "Айгуль", 2)  # fmt: skip
    rows = list(dialog.messages.order_by("id"))
    assert [(m.kind, m.subject, m.text, m.remote_id) for m in rows] == [
        ("text", "Прайс на глазурь", "Пришлите прайс", "<m1@cafe.kz>"),
        ("image", "Прайс на глазурь", "", "<m1@cafe.kz>#1"),
    ]
    assert rows[1].media_name == "фото.png" and rows[1].media_path
    client_card = Client.objects.get()
    assert (client_card.name, client_card.email) == ("Айгуль", "aigul@cafe.kz")
    lead = Deal.objects.get()
    assert (lead.client, lead.owner, lead.source) == (client_card, staff["m1"], "email")
    assert Channel.objects.get().mail_uid == 42
    # Повтор прохода ничего не дублирует. Знакомый адрес находит ту же карточку.
    Channel.objects.update(mail_uid=40)
    box.inbox.append((43, letter(message_id="<m2@cafe.kz>", subject="Re: Прайс на глазурь")))
    service._mail_job({})
    assert (
        Message.objects.count() == 3 and Client.objects.count() == 1 and Deal.objects.count() == 1
    )


def test_known_client_letter_finds_the_card_without_a_new_lead(client, staff, box):
    known = Client.objects.create(name="Магазин Ольги", name_key="магазин ольги",
                                  email="olga@shop.kz")  # fmt: skip
    channel_id = new_box(client, staff).json()["id"]
    post_json(client, f"{CHAT}/channels/{channel_id}/connect")
    box.inbox.append((1, letter(sender="Ольга <Olga@Shop.kz>", message_id="<o1@shop.kz>")))
    service._mail_job({})
    assert Dialog.objects.get().client == known
    assert (Client.objects.count(), Deal.objects.count()) == (1, 0)


def test_new_password_is_written_as_a_fact_only(client, staff, box):
    channel_id = new_box(client, staff).json()["id"]
    changed = post_json(client, f"{CHAT}/channels/{channel_id}", {"mail_password": "new-secret-9"})
    assert changed.status_code == 200 and "new-secret-9" not in changed.content.decode()
    entry = AuditLog.objects.get(action="chat.channel_changed")
    assert entry.data == {"mail_password": True}


def test_wrong_password_stops_reading_and_says_why(client, staff, box):
    channel_id = new_box(client, staff).json()["id"]
    box.error = mail.MailError("mail_login")
    failed = post_json(client, f"{CHAT}/channels/{channel_id}/connect").json()
    assert (failed["state"], failed["link_error"]) == ("failed", "mail_login")
    box.error = None
    post_json(client, f"{CHAT}/channels/{channel_id}/connect")
    # Пароль сменили на сервере: проход останавливает чтение, ошибку видит консоль.
    box.error = mail.MailError("mail_login")
    with pytest.raises(jobs.Failed):
        service._mail_job({})
    channel = Channel.objects.get()
    assert (channel.state, channel.link_error) == ("failed", "mail_login")
    assert channel.lost_at is not None  # «Мой день» скажет: письма не приходят (T62)
    # Сервер не ответил: чтение остаётся, следующий проход попробует снова.
    Channel.objects.update(state="working", lost_at=None)
    box.error = mail.MailError("mail_unreachable", retry=True)
    with pytest.raises(jobs.Failed):
        service._mail_job({})
    lost = Channel.objects.get().lost_at
    assert Channel.objects.get().state == "working" and lost is not None
    with pytest.raises(jobs.Failed):
        service._mail_job({})
    assert Channel.objects.get().lost_at == lost  # время первой потери
    box.error = None
    service._mail_job({})
    assert Channel.objects.get().lost_at is None
    # Ящик отключил человек.
    post_json(client, f"{CHAT}/channels/{channel_id}/logout")
    channel = Channel.objects.get()
    assert (channel.state, channel.lost_at) == ("stopped", None)


@pytest.fixture
def talk(client, staff, box):
    channel_id = new_box(client, staff).json()["id"]
    post_json(client, f"{CHAT}/channels/{channel_id}/connect")
    # Письмо с вложением: ответ ссылается на письмо, а не на его вложение.
    box.inbox.append((1, letter(files=[("счёт.pdf", "application/pdf", b"%PDF-probe")])))
    service._mail_job({})
    Channel.objects.update(mode="send")
    login(client, staff["m1"])
    return Dialog.objects.get()


def test_manager_answers_a_letter_with_reply_subject(client, staff, box, talk):
    url = f"{CHAT}/dialogs/{talk.pk}/send"
    data = post_json(client, url, {"text": "Прайс во вложении"}).json()
    assert data["status"] == "queued"
    assert jobs.work_once(timezone.now() + timedelta(minutes=5)) is True
    sent = box.sent[0]
    assert (sent["To"], sent["Subject"], sent["In-Reply-To"]) == (
        "Айгуль <aigul@cafe.kz>", "Re: Прайс на глазурь", "<m1@cafe.kz>")  # fmt: skip
    assert sent["From"] == f"Почта продаж <{BOX}>" and "Прайс во вложении" in sent.get_content()
    row = Message.objects.get(pk=data["id"])
    assert (row.status, row.subject, row.remote_id) == (
        "sent", "Re: Прайс на глазурь", str(sent["Message-ID"]))  # fmt: skip
    assert Deal.objects.get().stage == "qualify"  # ответ письмом ведёт лид так же (D-259)
    item = client.get(f"{CHAT}/dialogs/{talk.pk}/messages").json()["items"][-1]
    assert item["subject"] == "Re: Прайс на глазурь"
    dialogs = client.get(f"{CHAT}/dialogs").json()["items"]
    assert [(row["channel_kind"], row["address"]) for row in dialogs] == [
        ("email", "aigul@cafe.kz")
    ]
    # Поиск по адресу отправителя находит диалог письма.
    found = client.get(f"{CHAT}/dialogs", {"q": "aigul@cafe"}).json()["items"]
    assert [row["id"] for row in found] == [talk.pk]
    assert client.get(f"{CHAT}/dialogs", {"q": "nobody@cafe"}).json()["items"] == []


def test_refused_letter_fails_and_unsure_letter_is_not_sent_twice(client, staff, box, talk):
    url = f"{CHAT}/dialogs/{talk.pk}/send"
    later = timezone.now() + timedelta(minutes=5)
    first = post_json(client, url, {"text": "Первое"}).json()
    box.error = mail.MailError("mail_refused")
    jobs.work_once(later)
    assert Message.objects.get(pk=first["id"]).status == "failed"
    second = post_json(client, url, {"text": "Второе"}).json()
    box.error = mail.MailError("mail_unsure")
    jobs.work_once(later)
    row = Message.objects.get(pk=second["id"])
    assert (row.status, row.fail_code) == ("unsure", "send_unsure")
    assert box.sent == []


def test_mailbox_has_no_voice_reactions_or_qr_and_mails_campaigns(client, staff, box, talk):
    incoming = talk.messages.first()
    answer = post_json(client, f"{CHAT}/messages/{incoming.pk}/react", {"emoji": "👍"})
    assert (answer.status_code, answer.json()) == (422, {"error": "not_in_mail"})
    card = {"name": "Тимур", "phone": "+77011234567"}
    answer = post_json(client, f"{CHAT}/dialogs/{talk.pk}/send-contact", card)
    assert (answer.status_code, answer.json()) == (422, {"error": "not_in_mail"})
    login(client, staff["head"])
    answer = client.get(f"{CHAT}/channels/{talk.channel_id}/qr")
    assert (answer.status_code, answer.json()) == (422, {"error": "not_in_mail"})
    # Ящик в режиме «чтение и отправка» делает рассылку кампаний с темой письма (S75, D-136).
    assert [row["kind"] for row in service.mailing_channels()] == ["email"]
    # Выход ящика не зовёт шлюз WhatsApp: система перестаёт читать почту.
    stopped = post_json(client, f"{CHAT}/channels/{talk.channel_id}/logout").json()
    assert stopped["state"] == "stopped"


def test_long_address_fits_and_stop_word_keeps_it_whole(client, staff, box):
    channel_id = new_box(client, staff).json()["id"]
    post_json(client, f"{CHAT}/channels/{channel_id}/connect")
    # Адрес длиннее 80 знаков: диалог и запись «стоп» хранят его целиком.
    address = "a" * 60 + "@" + "b" * 60 + ".kz"
    box.inbox.append((1, letter(sender=f"Клиент <{address}>", text="стоп")))
    service._mail_job({})
    dialog = Dialog.objects.get()
    assert (dialog.chat_id, Message.objects.get().text) == (address, "стоп")
    assert Stop.objects.get().contact == address


def test_stop_letter_with_a_signature_stops_the_campaign_mail(client, staff, box, talk):
    # Письмо кампании просит ответить «стоп» (S75). Почтовая программа ставит под ответом
    # подпись, а цитату система уже убрала: «стоп» в первой строке — отказ.
    signed = "Стоп\n\n--\nАйгуль, кафе «Ромашка»\nОтправлено с iPhone"
    box.inbox.append((2, letter(message_id="<m2@cafe.kz>", subject="Re: Новинка", text=signed)))
    # Отрицательная проверка: вопрос со словом «стоп» в начале — не отказ.
    asked = "Стоп, а сколько стоит доставка?\n\n--\nАйгуль"
    box.inbox.append((3, letter(sender="Асель <asel@cafe.kz>", message_id="<m3@cafe.kz>",
                                text=asked)))  # fmt: skip
    service._mail_job({})
    assert list(Stop.objects.values_list("contact", flat=True)) == ["aigul@cafe.kz"]
    # Сообщение WhatsApp подписи не имеет: там отказ — только всё сообщение целиком.
    assert openers.is_stop("Стоп\nСпасибо", letter=True)
    assert not openers.is_stop("Стоп\nСпасибо")


def test_letter_with_a_zero_byte_does_not_stop_the_mailbox(client, staff, box):
    """Postgres не хранит нулевой байт: запись падала, и ящик больше не читался (T62, круг 61)."""
    channel_id = new_box(client, staff).json()["id"]
    post_json(client, f"{CHAT}/channels/{channel_id}/connect")
    broken = letter(text="Нужен @прайс", files=[("a@b.pdf", "application/pdf", b"%PDF-probe")])
    broken = broken.replace(b"a@b.pdf", b"a\x00b.pdf").replace("Нужен @".encode(), b"\x00")
    broken = broken.replace(b"Subject: ", b"Subject: =?utf-8?B?AAE=?= ")
    box.inbox.append((41, broken))
    box.inbox.append((42, letter(sender="Болат <bolat@cafe.kz>", message_id="<m2@cafe.kz>")))
    service._mail_job({})
    assert Channel.objects.get().mail_uid == 42
    assert {dialog.chat_id for dialog in Dialog.objects.all()} == {"aigul@cafe.kz", "bolat@cafe.kz"}
    file = Message.objects.get(kind="file")
    assert file.media_name == "ab.pdf" and file.media_path
    assert not any("\0" in row.text + row.subject for row in Message.objects.all())


def test_letter_without_text_shows_its_subject_in_the_list(client, staff, box):
    """Строка диалога была пустой: о чём письмо, видно только внутри (T77)."""
    channel_id = new_box(client, staff).json()["id"]
    post_json(client, f"{CHAT}/channels/{channel_id}/connect")
    box.inbox.append((41, letter(subject="Счёт на оплату", text="")))
    service._mail_job({})
    row = client.get(f"{CHAT}/dialogs").json()["items"][0]
    assert (row["last_text"], row["last_kind"]) == ("Счёт на оплату", "text")
    box.inbox.append((42, letter(subject="Счёт", text="Оплатите", message_id="<m3@cafe.kz>")))
    service._mail_job({})
    assert client.get(f"{CHAT}/dialogs").json()["items"][0]["last_text"] == "Оплатите"


def test_letter_with_a_long_number_and_a_file_is_stored(client, staff, box):
    """Номер вложения длиннее номера письма: «<…>#1». База отказывала, и ящик останавливался."""
    channel_id = new_box(client, staff).json()["id"]
    post_json(client, f"{CHAT}/channels/{channel_id}/connect")
    number = f"<{'m' * 150}@cafe.kz>"
    assert len(number) == 160
    files = [("a.pdf", "application/pdf", b"%PDF-probe")]
    box.inbox.append((41, letter(message_id=number, files=files)))
    service._mail_job({})
    assert Channel.objects.get().mail_uid == 41
    assert Message.objects.filter(remote_id=f"{number}#1", kind="file").exists()


def test_no_control_sign_reaches_the_base_or_breaks_excel():
    """1 знак «07» в имени клиента ронял выгрузку всего отчёта (T62, круг 111)."""
    from openpyxl import Workbook

    every = "".join(chr(code) for code in range(0x20))
    clean = storable(f"Мука{every}соль")
    assert clean == "Мука\t\n\n\n\rсоль"  # перенос строки Word и страницы — это перенос строки
    Workbook().active.append([clean])
    assert storable({"name": "Кафе\x07 Арай"}) == {"name": "Кафе Арай"}


def test_storable_keeps_everything_but_the_signs_postgres_refuses():
    row = {"text": "Цена\0 5\n🙂", "half": "\ud83d", "list": ["а\0", 1, None], "data": b"\0"}
    assert storable(row) == {"text": "Цена 5\n🙂", "half": "?", "list": ["а", 1, None],
                             "data": b"\0"}  # fmt: skip
