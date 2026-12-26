"""Раздел «Кампании» (S40): согласие, сегмент, правила рассылки, утверждение РОП, результат."""

from datetime import datetime, time, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.campaigns import service
from apps.campaigns.models import Campaign, Recipient
from apps.channels.models import Channel, Dialog, Message, Stop
from apps.clients import service as clients
from apps.clients.models import Client, Contact
from apps.orders.models import Order

from .conftest import do_login, post_json

URL = "/api/v1/campaigns"


@pytest.fixture
def run(monkeypatch):
    """Круг рассылки в заданную минуту: часы системы стоят на ней, пока круг идёт."""
    real = timezone.now

    def _run(moment):
        monkeypatch.setattr(timezone, "now", lambda: moment)
        try:
            return service.send_round()
        finally:
            monkeypatch.setattr(timezone, "now", real)

    return _run


@pytest.fixture
def people(make_user):
    return {
        "marketer": make_user(email="mark@example.kz", role=Role.MARKETER),
        "head": make_user(email="head@example.kz", role=Role.SALES_HEAD),
        "manager": make_user(email="mgr@example.kz", role=Role.MANAGER),
    }


@pytest.fixture
def line(db):
    return Channel.objects.create(code="wa1", title="Проба", state="working", mode="send",
                                  hours_from=time(9, 0), hours_to=time(20, 0), send_days="1234567",
                                  mailing_pause_from=2, mailing_pause_to=5)  # fmt: skip


def person(line, name, *, consent=True, wrote=True, city="Алматы", channel=None):
    """Клиент с диалогом. wrote: клиент писал сам месяц назад, менеджер ответил."""
    client = Client.objects.create(name=name, name_key=name.lower(), city=city,
                                   mailing_consent=consent)  # fmt: skip
    month = timezone.now() - timedelta(days=30)
    dialog = Dialog.objects.create(channel=channel or line, chat_id=f"{client.pk}@s.whatsapp.net",
                                   phone=f"+7701{client.pk:07d}", client=client,
                                   last_at=month)  # fmt: skip
    Contact.objects.create(client=client, phone=dialog.phone, is_primary=True)
    if wrote:
        Message.objects.create(dialog=dialog, remote_id=f"in-{client.pk}", direction="in",
                               origin="client", text="Здравствуйте", sent_at=month)  # fmt: skip
        Message.objects.create(dialog=dialog, remote_id=f"out-{client.pk}", direction="out",
                               origin="phone", text="Добрый день", status="read",
                               sent_at=month + timedelta(hours=1))  # fmt: skip
    return client


def login(client, user):
    do_login(client, user.email)


def body(line, **extra):
    return {"name": "Проба новинки", "segment": "all", "channel_id": line.pk,
            "text": "Новая глазурь в наличии", **extra}  # fmt: skip


def test_audience_needs_consent_a_dialog_where_client_wrote_and_no_stop(client, people, line):
    other = Channel.objects.create(code="wa2", title="Другой", mode="send", state="working")
    person(line, "Проба да")
    person(line, "Проба писали мы", wrote=False)  # компания писала первой — не рассылаем
    person(line, "Проба без согласия", consent=False)
    stopped = person(line, "Проба стоп")
    person(line, "Проба другой номер", channel=other)
    Stop.objects.create(contact=Dialog.objects.get(client=stopped).phone)
    login(client, people["marketer"])
    found = post_json(client, f"{URL}/preview", body(line)).json()
    assert (found["recipients"], found["control"], found["approval"]) == (1, 0, False)
    assert found["ab"] is False  # 2 варианта текста — от 200 контактов
    assert (found["segment"], found["no_consent"], found["no_dialog"]) == (4, 0, 3)
    city = post_json(client, f"{URL}/preview", body(line, segment="city", city="алматы")).json()
    assert (city["segment"], city["no_consent"], city["recipients"]) == (5, 1, 1)
    elsewhere = post_json(client, f"{URL}/preview", body(line, segment="city", city="Шымкент"))
    assert elsewhere.json()["recipients"] == 0
    # От «г.» и «—» имени города не остаётся: рассылка не берёт всех клиентов без города.
    Client.objects.filter(name="Проба да").update(city="")
    for blank in (None, "  ", "г.", "—", "Город"):
        asked = body(line, segment="city", **({} if blank is None else {"city": blank}))
        assert post_json(client, f"{URL}/preview", asked).json() == {"error": "city_required"}, (
            blank
        )
        assert clients.in_city(blank or "") == set(), blank
    assert post_json(client, f"{URL}/preview", body(line, segment="vip")).json() == {
        "error": "bad_segment"
    }  # fmt: skip
    assert post_json(client, f"{URL}/preview", body(line, channel_id=other.pk + 9)).json() == {
        "error": "bad_channel"
    }  # fmt: skip
    # Номер в режиме «зеркало» не рассылает.
    mirror = Channel.objects.create(code="wa3", title="Зеркало", mode="mirror", state="working")
    assert post_json(client, f"{URL}/preview", body(line, channel_id=mirror.pk)).json() == {
        "error": "bad_channel"
    }  # fmt: skip
    login(client, people["manager"])
    assert client.get(URL).status_code == 403  # у менеджера нет раздела


def test_segments_pick_clients_by_rhythm_debt_orders_and_leads(people, line):
    from apps.deals.models import Deal, Rhythm

    now, today = timezone.now(), timezone.localdate()
    names = ("риск", "высокий", "уснул", "потерян", "должник", "оплатил", "активный", "давно",
             "отменён", "лид", "новый лид")  # fmt: skip
    named = {name: person(line, f"Проба {name}") for name in names}
    for name, status in (
        ("риск", "risk"),
        ("высокий", "high"),
        ("уснул", "sleeping"),
        ("потерян", "lost"),
    ):
        Rhythm.objects.create(client=named[name], orders=3, last_order_on=today, threshold_days=30,
                              expected_on=today, days=40, ratio=Decimal("1.3"),
                              status=status)  # fmt: skip
    Rhythm.objects.create(client=named["активный"], orders=3, last_order_on=today,
                          threshold_days=30, expected_on=today, days=5, ratio=Decimal("0.2"),
                          status="active")  # fmt: skip

    def order(name, stage="closed", shipped=10, paid=True, due=None):
        due_on = today + timedelta(days=due) if due is not None else None
        return Order.objects.create(client=named[name], owner=people["manager"], stage=stage,
                                    stage_at=now, shipped_at=now - timedelta(days=shipped),
                                    paid_at=now if paid else None, due_on=due_on)  # fmt: skip

    order("должник", stage="payment", paid=False, due=-1)
    order("оплатил", stage="payment", paid=False, due=0)  # срок сегодня — ещё не долг
    order("активный")
    order("давно", shipped=61)
    order("отменён", stage="cancelled")
    for name, age in (("лид", 4), ("новый лид", 2)):
        deal = Deal.objects.create(client=named[name], funnel="new_client", stage="new",
                                   stage_at=now)  # fmt: skip
        Deal.objects.filter(pk=deal.pk).update(created_at=now - timedelta(days=age))

    def picked(segment):
        found = service.segment_clients(service._target({"segment": segment}))
        return {name for name, client in named.items() if client.pk in found}

    assert picked("risk") == {"риск", "высокий", "уснул"}
    assert picked("lost") == {"потерян"}
    assert picked("debtors") == {"должник"}
    assert picked("active") == {"должник", "оплатил", "активный"}
    assert picked("leads") == {"лид"}
    assert service.segment_clients(service._target({"segment": "all"})) is None


def test_segments_by_products_class_and_waitlist(client, people, line):
    from apps.catalog.models import Product
    from apps.orders.models import Line

    now = timezone.now()

    def product(name, group):
        return Product.objects.create(onec_ref=f"ref-{name}", code=name[:5], name=name,
                                      name_key=name.lower(), group_name=group,
                                      synced_at=now)  # fmt: skip

    glaze = product("Проба глазурь", "Глазурь")
    filling, cream = product("Проба начинка", "Начинки"), product("Проба крем", "Начинки")
    named = {name: person(line, f"Проба {name}") for name in
             ("крупный", "средний", "мелкий", "старый", "ждёт", "ждёт крем")}  # fmt: skip

    def shipped(name, total, items, days=10, missing=False, stage="closed"):
        # Строка «товара нет» не даёт отгрузить заказ (S38): у такого заказа нет отгрузки.
        moment = now - timedelta(days=days)
        made = Order.objects.create(client=named[name], owner=people["manager"], stage=stage,
                                    stage_at=now, total=Decimal(total),
                                    shipped_at=None if missing else moment)  # fmt: skip
        for position, item in enumerate(items, 1):
            Line.objects.create(order=made, position=position, product=item, name=item.name,
                                quantity=Decimal(1), missing=missing,
                                missing_at=moment if missing else None)  # fmt: skip

    shipped("крупный", "800", [glaze, filling])  # 80% суммы года — класс A
    shipped("средний", "150", [filling])
    shipped("мелкий", "50", [cream])
    shipped("старый", "5000", [glaze], days=400)  # больше года: не в счёт
    shipped("средний", "1", [glaze], stage="cancelled")  # отмена: не покупка
    shipped("ждёт", "0", [glaze], missing=True, days=5)
    shipped("ждёт крем", "0", [cream], missing=True, days=100)  # больше 90 дней
    # Строка «товара нет» в отгруженном заказе — не покупка этого товара.
    odd = Order.objects.create(client=named["мелкий"], owner=people["manager"], stage="closed",
                               stage_at=now, shipped_at=now - timedelta(days=3))  # fmt: skip
    Line.objects.create(order=odd, position=1, product=glaze, name=glaze.name,
                        quantity=Decimal(1), missing=True)  # fmt: skip

    def picked(**target):
        found = service.segment_clients(service._target(target))
        return {name for name, row in named.items() if row.pk in found}

    assert picked(segment="class_a") == {"крупный"}
    assert picked(segment="product", product_id=glaze.pk) == {"крупный"}
    assert picked(segment="waitlist") == {"ждёт"}
    assert picked(segment="waitlist", product_id=cream.pk) == set()
    assert picked(segment="white_spot", group="Начинки", group_without="Глазурь") == {
        "средний",
        "мелкий",
    }
    login(client, people["marketer"])
    assert client.get(f"{URL}/setup").json()["groups"] == ["Глазурь", "Начинки"]
    assert client.get(f"{URL}/products", {"q": "глазурь"}).json() == [
        {"id": glaze.pk, "name": "Проба глазурь", "code": "Проба"}
    ]
    assert client.get(f"{URL}/products", {"q": "г"}).json() == []
    for extra, code in (
        ({"segment": "product"}, "product_required"),
        ({"segment": "product", "product_id": 999999}, "segment_product"),
        ({"segment": "white_spot", "group": "Начинки"}, "group_required"),
        ({"segment": "white_spot", "group": "Начинки", "group_without": "Нет такой"},
         "group_gone"),
        ({"segment": "white_spot", "group": "Начинки", "group_without": "Начинки"}, "same_group"),
    ):  # fmt: skip
        assert post_json(client, f"{URL}/preview", body(line, **extra)).json() == {"error": code}
    made = post_json(client, URL, body(line, segment="white_spot", group="Начинки",
                                       group_without="Глазурь")).json()  # fmt: skip
    assert (made["group"], made["group_without"], made["product"]) == ("Начинки", "Глазурь", "")
    # Группу переименовали в 1С после черновика: «не берёт глазурь» взяло бы и тех, кто берёт.
    glaze.group_name = "Глазурь и покрытия"
    glaze.save()
    refused = post_json(client, f"{URL}/{made['id']}/launch")
    assert (refused.status_code, refused.json()) == (422, {"error": "group_gone"})
    assert Campaign.objects.get(pk=made["id"]).status == "draft"
    made = post_json(client, URL, body(line, segment="product", product_id=glaze.pk,
                                       group="Начинки")).json()  # fmt: skip
    assert (made["product"], made["group"]) == ("Проба глазурь", "")  # лишнее поле не хранится
    started = post_json(client, f"{URL}/{made['id']}/launch").json()
    assert started["size"] == 1


def test_draft_needs_a_name_and_a_text(client, people, line):
    login(client, people["marketer"])
    assert post_json(client, URL, body(line, name=" ")).json() == {
        "error": "campaign_name_required"
    }
    assert post_json(client, URL, body(line, text="")).json() == {"error": "text_required"}
    long = "а" * (service.MAX_TEXT + 1)
    assert post_json(client, URL, body(line, text_b=long)).json() == {"error": "too_long"}
    made = post_json(client, URL, body(line)).json()
    changed = post_json(client, f"{URL}/{made['id']}", body(line, name="Проба 2")).json()
    assert changed["name"] == "Проба 2" and changed["status"] == "draft"
    # Сегмент без получателей не запускается.
    assert post_json(client, f"{URL}/{made['id']}/launch").json() == {"error": "no_recipients"}
    listed = client.get(URL, {"status": "draft"}).json()
    assert [row["id"] for row in listed["items"]] == [made["id"]] and listed["counts"]["draft"] == 1
    assert client.get(URL, {"status": "old"}).json() == {"error": "bad_status"}
    assert AuditLog.objects.filter(action="campaigns.saved").count() == 2


def test_sending_follows_the_rules_of_the_number(client, people, line, noon, run):
    first = person(line, "Проба кафе")
    second = person(line, "Проба пекарня")
    third = person(line, "Проба столовая")
    login(client, people["marketer"])
    tested = post_json(client, URL, body(line, text_b="Глазурь: цена недели")).json()
    assert post_json(client, f"{URL}/{tested['id']}/launch").json() == {"error": "ab_small"}
    assert client.get(f"{URL}/{tested['id']}").json()["status"] == "draft"
    made = post_json(client, f"{URL}/{tested['id']}", body(line)).json()  # без варианта Б
    assert (made["text_b"], made["status"]) == ("", "draft")
    assert made["actions"] == ["edit", "launch", "stop"]
    started = post_json(client, f"{URL}/{made['id']}/launch").json()
    assert (started["status"], started["size"], started["control_size"]) == ("running", 3, 0)
    assert started["actions"] == ["stop"]
    assert post_json(client, f"{URL}/{made['id']}", body(line)).json() == {
        "error": "campaign_stage"
    }

    assert run(noon.replace(hour=20)) == ["hours"]  # вечер: не рассылаем
    assert run(noon.replace(hour=8, minute=59)) == ["hours"]
    line.send_days = "12345"
    line.save()
    assert run(noon + timedelta(days=3)) == ["hours"]  # суббота: не день рассылки номера
    assert run(noon) == ["sent"]
    message = Message.objects.get(dialog__client=first, direction="out", origin="system")
    assert message.text == "Новая глазурь в наличии" + service.STOP_LINE
    assert message.status == "queued" and message.opener
    assert run(noon + timedelta(minutes=1)) == ["pause"]  # пауза номера от 2 до 5 минут
    # Второй клиент ждёт ответа менеджера: ответ важнее рекламы, рассылка ему ждёт 3 часа.
    Message.objects.create(dialog=Dialog.objects.get(client=second), remote_id="in-2b",
                           direction="in", origin="client", text="Есть сахар?",
                           sent_at=noon)  # fmt: skip
    assert run(noon + timedelta(minutes=6)) == ["waiting"]
    assert Recipient.objects.get(client=second).due_at == noon + timedelta(minutes=6, hours=3)
    assert run(noon + timedelta(minutes=12)) == ["sent"]  # третий клиент не ждёт
    line.mailing_known_limit = 2
    line.save()
    assert run(noon + timedelta(hours=4)) == ["limit"]  # 2 сообщения за день — лимит номера
    # Клиент снял согласие до отправки: сообщение не уходит.
    second.mailing_consent = False
    second.save()
    assert run(noon + timedelta(days=1)) == ["skipped"]
    assert Recipient.objects.get(client=second).reason == "no_consent"
    assert run(noon + timedelta(days=1, minutes=10)) == ["done"]
    assert Campaign.objects.get().status == "done"
    assert AuditLog.objects.filter(action="campaigns.done").count() == 1

    # 1 сообщение рассылки в 7 дней: вторая кампания ждёт неделю.
    again = post_json(client, URL, body(line, name="Проба 2")).json()
    assert post_json(client, f"{URL}/{again['id']}/launch").json()["size"] == 2
    assert run(noon + timedelta(days=2)) == ["week"]
    row = Recipient.objects.get(campaign_id=again["id"], client=first)
    assert (row.state, row.due_at) == ("pending", noon + timedelta(days=3))
    # Третьему клиенту рассылка ушла в 12:12: в 12:11 через неделю 7 дней ещё не прошло.
    assert run(noon + timedelta(days=7, minutes=11)) == ["week"]
    assert run(noon + timedelta(days=8)) == ["sent"]
    assert Recipient.objects.get(campaign_id=again["id"], client=first).state == "sent"
    assert Recipient.objects.get(campaign_id=again["id"], client=third).state == "pending"


def test_paused_number_does_not_send(client, people, line, noon, run):
    person(line, "Проба кафе")
    login(client, people["marketer"])
    made = post_json(client, URL, body(line)).json()
    post_json(client, f"{URL}/{made['id']}/launch")
    line.paused_at = noon
    line.save()
    assert run(noon) == ["channel_off"]
    line.paused_at, line.state = None, "lost"
    line.save()
    assert run(noon) == ["channel_off"]
    assert Recipient.objects.get().state == "pending"


@pytest.mark.parametrize("off", ["mirror", "pause", "stopped"])
def test_number_that_cannot_send_holds_only_its_own_campaign(client, people, line, noon, run, off):
    """С номера сняли отправку при идущей рассылке: обход падал, кампании после неё молчали."""
    spare = Channel.objects.create(code="wa2", title="Второй", state="working", mode="send",
                                   hours_from=time(9, 0), hours_to=time(20, 0),
                                   send_days="1234567")  # fmt: skip
    person(line, "Проба кафе")
    person(spare, "Проба пекарня", channel=spare)
    login(client, people["marketer"])
    ids = [post_json(client, URL, body(channel)).json()["id"] for channel in (line, spare)]
    for number in ids:
        post_json(client, f"{URL}/{number}/launch")
    off = {"mirror": {"mode": "mirror"}, "pause": {"paused_at": noon},
           "stopped": {"state": "stopped"}}[off]  # fmt: skip
    Channel.objects.filter(pk=line.pk).update(**off)
    assert run(noon) == ["channel_off", "sent"]
    # Экран говорит, почему сообщения не уходят, и только у этой кампании.
    draft = Campaign.objects.create(name="Черновик", segment="all", channel=line, text="Привет")
    held = {row["id"]: row["held"] for row in client.get(URL).json()["items"]}
    assert [held[number] for number in (*ids, draft.pk)] == [True, False, False]
    draft.delete()
    Channel.objects.filter(pk=line.pk).update(mode="send", state="working", paused_at=None)
    assert client.get(f"{URL}/{ids[0]}").json()["held"] is False
    assert run(noon + timedelta(minutes=1))[0] == "sent"


def test_word_stop_drops_the_consent(line):
    from apps.channels import service as channels

    client = person(line, "Проба стоп")
    channels._stop(Dialog.objects.get(client=client))
    client.refresh_from_db()
    assert client.mailing_consent is False and client.mailing_consent_at is None
    assert AuditLog.objects.filter(action="clients.consent_dropped").count() == 1
    channels._stop(Dialog.objects.get(client=client))  # второй «стоп»: запись 1
    assert AuditLog.objects.filter(action="clients.consent_dropped").count() == 1


def test_big_campaign_waits_for_the_head_and_keeps_a_control_group(client, people, line, noon, run):
    for number in range(210):
        person(line, f"Проба {number:03d}")
    login(client, people["marketer"])
    shown = post_json(client, f"{URL}/preview", body(line)).json()
    assert (shown["recipients"], shown["control"], shown["approval"]) == (189, 21, True)
    assert shown["ab"] is True
    made = post_json(client, URL, body(line, text_b="Глазурь: цена недели")).json()
    started = post_json(client, f"{URL}/{made['id']}/launch").json()
    assert (started["status"], started["size"], started["control_size"]) == ("approval", 189, 21)
    assert started["actions"] == ["stop"]
    assert post_json(client, f"{URL}/{made['id']}/approve").status_code == 403
    rows = Recipient.objects.filter(campaign_id=made["id"], control=False)
    assert rows.filter(variant="b").count() == 94 and rows.filter(variant="a").count() == 95
    assert run(noon) == []  # ждёт РОП: не идёт
    login(client, people["head"])
    assert client.get(f"{URL}/{made['id']}").json()["actions"] == [
        *("approve", "return"),
    ]
    approved = post_json(client, f"{URL}/{made['id']}/approve").json()
    assert approved["status"] == "running" and approved["approved_by"] == "head@example.kz"
    assert approved["actions"] == ["stop"]
    assert post_json(client, f"{URL}/{made['id']}/approve").json() == {"error": "campaign_stage"}
    # Контрольная группа сообщение не получает.
    control = Recipient.objects.filter(campaign_id=made["id"], control=True).first()
    assert run(noon) == ["sent"]
    sent = Recipient.objects.get(campaign_id=made["id"], state="sent")
    assert sent.client_id != control.client_id
    listed = client.get(URL, {"status": "running"}).json()
    assert [(row["id"], row["sent"]) for row in listed["items"]] == [(made["id"], 1)]
    assert listed["counts"] == {"draft": 0, "approval": 0, "running": 1, "done": 0, "stopped": 0}
    stopped = post_json(client, f"{URL}/{made['id']}/stop").json()
    assert stopped["status"] == "stopped" and stopped["results"]["pending"] == 0
    assert stopped["results"]["sent"] == 1 and stopped["actions"] == []
    # Варианты текста: первое сообщение получил вариант А.
    a, b = stopped["results"]["variants"]
    assert (a["variant"], a["sent"], b["variant"], b["sent"]) == ("a", 1, "b", 0)
    assert b["conversion"] is None
    assert run(noon + timedelta(minutes=30)) == []
    assert AuditLog.objects.filter(action="campaigns.stopped").count() == 1


def test_head_returns_a_campaign_with_a_reason(client, people, line):
    """РОП мог только остановить: автор не знал почему и собирал кампанию заново (T62, круг 74)."""
    for number in range(101):
        person(line, f"Проба {number:03d}")
    login(client, people["marketer"])
    made = f"{URL}/{post_json(client, URL, body(line)).json()['id']}"
    assert post_json(client, f"{made}/launch").json()["status"] == "approval"
    assert post_json(client, f"{made}/return", {"note": "Нет"}).status_code == 403
    login(client, people["head"])
    for note, code in ((" ", "campaign_note_required"), ("а" * 501, "too_long")):
        assert post_json(client, f"{made}/return", {"note": note}).json() == {"error": code}
    back = post_json(client, f"{made}/return", {"note": " Скидку не обещаем "}).json()
    assert (back["status"], back["return_note"]) == ("draft", "Скидку не обещаем")
    assert (back["size"], back["control_size"], Recipient.objects.count()) == (0, 0, 0)
    assert post_json(client, f"{made}/return", {"note": "Ещё"}).json() == {
        "error": "campaign_stage"
    }
    # Автор правит текст, и причина ещё на виду. Новый запуск её снимает и собирает получателей.
    login(client, people["marketer"])
    assert post_json(client, made, body(line, text="Без скидки")).json()["return_note"]
    again = post_json(client, f"{made}/launch").json()
    assert (again["status"], again["size"], again["return_note"]) == ("approval", 101, "")
    assert AuditLog.objects.filter(action="campaigns.returned").count() == 1


def test_a_draft_can_be_removed(client, people, line):
    """CRM сама готовит черновики каждый месяц, а убрать лишний было нельзя (T62, круг 74)."""
    login(client, people["marketer"])
    made = f"{URL}/{post_json(client, URL, body(line)).json()['id']}"
    gone = post_json(client, f"{made}/stop").json()
    assert (gone["status"], gone["size"], gone["actions"]) == ("stopped", 0, [])
    assert client.get(URL, {"status": "draft"}).json()["items"] == []
    assert post_json(client, f"{made}/stop").json() == {"error": "campaign_stage"}


def test_head_decides_on_the_text_he_sees(client, people, line):
    """Кампанию вернули, исправили и запустили снова: старое окно РОП её не утверждает."""
    for number in range(101):
        person(line, f"Проба {number:03d}")
    login(client, people["marketer"])
    made = f"{URL}/{post_json(client, URL, body(line)).json()['id']}"
    old = post_json(client, f"{made}/launch").json()["updated_at"]
    login(client, people["head"])
    fresh = post_json(client, f"{made}/return", {"note": "Без скидки"}).json()["updated_at"]
    assert fresh != old
    login(client, people["marketer"])
    post_json(client, made, body(line, text="Другой текст"))
    now = post_json(client, f"{made}/launch").json()["updated_at"]
    login(client, people["head"])

    def decide(step, seen):
        return post_json(client, f"{made}/{step}", {"note": "Нет"}, HTTP_X_SEEN=seen)

    for step in ("approve", "return"):
        assert decide(step, old).json() == {"error": "changed_elsewhere"}
    assert Campaign.objects.get().status == "approval"
    assert decide("approve", now).json()["status"] == "running"


def test_unknown_field_never_reaches_a_client(client, people, line):
    """«Здравствуйте, {имя}!» уходило клиентам со скобками: кампания поле не проверяла."""
    person(line, "Проба")
    login(client, people["head"])
    bad = {"error": "bad_placeholder"}
    assert post_json(client, URL, body(line, text="Здравствуйте, {имя}!")).json() == bad
    assert post_json(client, URL, body(line, text_b="Срок {срок}")).json() == bad
    made = post_json(client, URL, body(line, text="Ваши цены: {прайс}")).json()
    # Тексты, записанные до проверки: их ловят запуск и решение РОП.
    Campaign.objects.update(text="Здравствуйте, {имя}!")
    assert post_json(client, f"{URL}/{made['id']}/launch").json() == bad
    Campaign.objects.update(status="approval")
    assert post_json(client, f"{URL}/{made['id']}/approve").json() == bad


def test_head_launches_a_big_campaign_himself(client, people, line):
    for number in range(101):
        person(line, f"Проба {number:03d}")
    login(client, people["head"])
    made = post_json(client, URL, body(line)).json()
    started = post_json(client, f"{URL}/{made['id']}/launch").json()
    assert (started["status"], started["size"], started["control_size"]) == ("running", 101, 0)
    assert started["approved_by"] == "head@example.kz"


def test_results_count_orders_for_14_days_and_the_net_effect(client, people, line, noon, run):
    buyer = person(line, "Проба кафе")
    login(client, people["marketer"])
    made = post_json(client, URL, body(line)).json()
    post_json(client, f"{URL}/{made['id']}/launch")
    assert run(noon) == ["sent"]
    Message.objects.filter(dialog__client=buyer, origin="system").update(status="read")
    Message.objects.create(dialog=Dialog.objects.get(client=buyer), remote_id="in-answer",
                           direction="in", origin="client", text="Сколько стоит?",
                           sent_at=noon + timedelta(hours=1))  # fmt: skip
    for days, total in ((3, "5000"), (20, "9000")):  # заказ через 20 дней — не результат
        order = Order.objects.create(client=buyer, owner=people["manager"], stage="reserve",
                                     stage_at=noon, total=Decimal(total))  # fmt: skip
        Order.objects.filter(pk=order.pk).update(created_at=noon + timedelta(days=days))
    result = client.get(f"{URL}/{made['id']}").json()["results"]
    assert (result["sent"], result["delivered"], result["read"]) == (1, "100.0", "100.0")
    assert (result["replied"], result["conversion"]) == ("100.0", "100.0")
    assert (result["revenue"], result["revenue_per_message"]) == ("5000.00", "5000.00")
    assert (result["unsubscribed"], result["effect"]) == ("0.0", None)  # контроля нет
    assert result["variants"] == []  # 1 текст


def test_results_do_not_count_messages_that_did_not_go(people, line, noon):
    """Номер принял 4 сообщения, 1 не ушло: «Отправлено 4» было неправдой (T62)."""
    campaign = Campaign.objects.create(name="Проба", segment="all", channel=line, text="Проба",
                                       status="done", size=4, started_at=noon,
                                       created_by=people["marketer"])  # fmt: skip
    for number, status in enumerate(("read", "sent", "unsure", "failed")):
        client = person(line, f"Проба {number}")
        dialog = Dialog.objects.get(client=client)
        message = Message.objects.create(dialog=dialog, remote_id=f"m{number}", direction="out",
                                         origin="system", text="Проба", status=status,
                                         sent_at=noon)  # fmt: skip
        Recipient.objects.create(campaign=campaign, client=client, dialog_id=dialog.pk,
                                 due_at=noon, state="sent", message_id=message.pk,
                                 sent_at=noon)  # fmt: skip
    result = service.results(campaign)
    assert (result["sent"], result["lost"], result["delivered"]) == (3, 1, Decimal("33.3"))
    # Число в списке и в окне — то же, что в результате.
    assert service.out(campaign, people["marketer"])["sent"] == 3
    assert [row.sent_count for row in service._rows()] == [3]
    # Не ушло ни одно: делить не на что.
    Message.objects.filter(remote_id__startswith="m").update(status="failed")
    result = service.results(campaign)
    assert (result["sent"], result["lost"], result["delivered"]) == (0, 4, None)
    assert result["revenue_per_message"] is None


def test_net_effect_subtracts_the_control_group(people, line, noon, run):
    campaign = Campaign.objects.create(name="Проба", segment="all", channel=line, text="Проба",
                                       status="done", size=2, control_size=2, started_at=noon,
                                       created_by=people["marketer"])  # fmt: skip
    buyers = []
    for number in range(4):
        client = person(line, f"Проба {number}")
        dialog = Dialog.objects.get(client=client)
        control = number >= 2
        message, moment = None, noon + timedelta(hours=2 * number)  # 1-й в 12:00, 2-й в 14:00
        if not control:
            message = Message.objects.create(dialog=dialog, remote_id=f"m{number}",
                                             direction="out", origin="system", text="Проба",
                                             status="delivered", sent_at=moment)  # fmt: skip
        Recipient.objects.create(campaign=campaign, client=client, dialog_id=dialog.pk,
                                 control=control, due_at=noon,
                                 state="pending" if control else "sent",
                                 message_id=message.pk if message else None,
                                 sent_at=None if control else moment)  # fmt: skip
        buyers.append(client)
    for client in (buyers[0], buyers[1], buyers[2]):  # 2 из 2 с рассылкой, 1 из 2 в контроле
        order = Order.objects.create(client=client, owner=people["manager"], stage="closed",
                                     stage_at=noon, total=Decimal("100"))  # fmt: skip
        Order.objects.filter(pk=order.pk).update(created_at=noon + timedelta(days=1))
    # Заказ после 14 дней от своего сообщения — не результат, даже внутри окна другого клиента.
    late = Order.objects.create(client=buyers[0], owner=people["manager"], stage="closed",
                                stage_at=noon, total=Decimal("100"))  # fmt: skip
    Order.objects.filter(pk=late.pk).update(created_at=noon + timedelta(days=14, hours=1))
    # Отменённый заказ — не результат.
    order = Order.objects.create(client=buyers[3], owner=people["manager"], stage="cancelled",
                                 stage_at=noon, total=Decimal("100"))  # fmt: skip
    Order.objects.filter(pk=order.pk).update(created_at=noon + timedelta(days=1))
    # Отписка и ответ в 13:00: после сообщения 1-го клиента и до сообщения 2-го.
    for client in buyers[:2]:
        dialog = Dialog.objects.get(client=client)
        stop = Stop.objects.create(contact=dialog.phone, dialog=dialog)
        Stop.objects.filter(pk=stop.pk).update(created_at=noon + timedelta(hours=1))
        Message.objects.create(dialog=dialog, remote_id=f"in-late-{client.pk}", direction="in",
                               origin="client", text="Спасибо",
                               sent_at=noon + timedelta(hours=1))  # fmt: skip
    result = service.results(campaign)
    assert (result["unsubscribed"], result["replied"]) == (Decimal("50.0"), Decimal("50.0"))
    assert (result["conversion"], result["revenue"]) == (Decimal("100.0"), Decimal("200"))
    assert result["control_conversion"] == Decimal("50.0")
    assert result["effect"] == Decimal("50.0")
    assert result["pending"] == 0  # контрольная группа не ждёт отправки
    # Контрольная группа не получает сообщение: идущая кампания без других получателей кончается.
    Campaign.objects.filter(pk=campaign.pk).update(status="running")
    assert run(noon + timedelta(hours=5)) == ["done"]


def test_control_group_and_hours_limits():
    assert (service._control(199), service._control(200), service._control(250)) == (0, 20, 25)
    rules = {"days": "1234567", "hours_from": time(7, 0), "hours_to": time(22, 0)}
    morning = timezone.make_aware(datetime(2026, 12, 2, 8, 30))
    evening = timezone.make_aware(datetime(2026, 12, 2, 20, 30))
    # Часы номера шире 9:00–20:00: реклама всё равно идёт только с 9:00 до 20:00.
    assert not service._in_hours(rules, morning) and not service._in_hours(rules, evening)
    assert service._in_hours(rules, morning.replace(hour=9, minute=0))


def test_employee_records_the_consent_in_the_client_card(client, people, line, make_user):
    buyer = person(line, "Проба кафе", consent=False)
    url = f"/api/v1/clients/{buyer.pk}/consent"
    login(client, people["marketer"])  # маркетолог видит клиентов, согласие пишет менеджер
    assert post_json(client, url, {"consent": True}).status_code == 403
    login(client, people["manager"])
    card = post_json(client, url, {"consent": True}).json()
    assert card["mailing_consent"] is True and card["mailing_consent_at"]
    assert post_json(client, url, {"consent": True}).json()["mailing_consent"] is True
    assert AuditLog.objects.filter(action="clients.consent_changed").count() == 1
    assert client.get(f"/api/v1/clients/{buyer.pk}").json()["mailing_consent"] is True
    card = post_json(client, url, {"consent": False}).json()
    assert (card["mailing_consent"], card["mailing_consent_at"]) == (False, None)
    assert AuditLog.objects.filter(action="clients.consent_changed").count() == 2
    assert post_json(client, "/api/v1/clients/999999/consent", {"consent": True}).json() == {
        "error": "not_found"
    }  # fmt: skip
    login(client, make_user(email="store@example.kz", role=Role.STOREKEEPER))
    assert post_json(client, url, {"consent": True}).status_code == 403


def test_number_counter_counts_first_messages_for_today_and_7_days(client, people, line):
    """S76: счётчик номера — все сообщения первым; ошибка, ответ и старше 7 дней не входят."""
    from apps.channels import service as chat

    dialog = Dialog.objects.get(client=person(line, "Кафе 1"))
    other = Channel.objects.create(code="wa2", title="Второй", state="working", mode="send")
    now = timezone.now()
    for rid, opener, status, days in (("op-1", True, "sent", 0), ("op-2", True, "failed", 0),
                                      ("op-3", True, "read", 2), ("op-4", True, "read", 8),
                                      ("re-1", False, "sent", 0)):  # fmt: skip
        Message.objects.create(dialog=dialog, remote_id=rid, direction="out", origin="system",
                               text=rid, opener=opener, status=status,
                               sent_at=now - timedelta(days=days))  # fmt: skip
    assert chat.first_counts([line.pk, other.pk]) == {
        line.pk: {"today": 1, "week": 2},
        other.pk: {"today": 0, "week": 0},
    }
    login(client, people["head"])
    listed = client.get("/api/v1/chat/channels").json()["items"]
    mine = next(item for item in listed if item["id"] == line.pk)
    assert (mine["first_today"], mine["first_week"]) == (1, 2)


def test_campaign_picker_shows_the_mailing_load_of_the_number(
    client, people, line, noon, run, monkeypatch
):
    """S76: номер в списке кампании — лимит и сообщения рассылки за сегодня."""
    person(line, "Кафе 1")
    login(client, people["marketer"])
    made = post_json(client, URL, body(line)).json()
    post_json(client, f"{URL}/{made['id']}/launch")
    assert run(noon) == ["sent"]
    assert service.sent_today(line.pk, noon) == 1
    assert service.sent_today(line.pk, noon + timedelta(days=1)) == 0
    # Часы на полдне теста: сессия входа для этого дня не годится, поэтому — вызов сервиса.
    monkeypatch.setattr(timezone, "now", lambda: noon + timedelta(minutes=5))
    row = next(item for item in service.setup(people["marketer"])["channels"]
               if item["id"] == line.pk)  # fmt: skip
    assert (row["limit"], row["sent_today"]) == (50, 1)


def test_mailbox_campaign_needs_a_subject_and_sends_a_letter(client, people, noon, run):
    """S75: кампания с почтового ящика — тема обязательна, письмо уходит с темой, лимит ящика."""
    box = Channel.objects.create(code="mail9", kind="email", title="Почта продаж", state="working",
                                 mode="send", hours_from=time(9, 0), hours_to=time(20, 0),
                                 send_days="1234567", mail_address="sales@aae.kz",
                                 mailing_known_limit=1)  # fmt: skip
    person(box, "Бар")  # второй клиент писал на ящик: ему письмо не уйдёт сегодня — лимит
    cafe = Client.objects.create(name="Кафе", name_key="кафе", mailing_consent=True)
    month = timezone.now() - timedelta(days=30)
    letter = Dialog.objects.create(channel=box, chat_id="cafe@example.kz", client=cafe,
                                   last_at=month)  # fmt: skip
    Message.objects.create(dialog=letter, remote_id="<in@cafe>", direction="in", origin="client",
                           text="Пришлите прайс", subject="Прайс", sent_at=month)  # fmt: skip
    Message.objects.create(dialog=letter, remote_id="<out@aae>", direction="out", origin="system",
                           text="Прайс во вложении", status="sent",
                           sent_at=month + timedelta(hours=1))  # fmt: skip
    login(client, people["marketer"])
    setup = client.get(f"{URL}/setup").json()
    assert {(row["id"], row["kind"]) for row in setup["channels"]} == {(box.pk, "email")}
    answer = post_json(client, URL, body(box))
    assert (answer.status_code, answer.json()) == (422, {"error": "subject_required"})
    # Тема длиннее поля не режется молча: письмо ушло бы с обрывком (D-352).
    answer = post_json(client, URL, body(box, subject="Т" * 161))
    assert (answer.status_code, answer.json()) == (422, {"error": "too_long"})
    made = post_json(client, URL, body(box, subject="  Новая  глазурь в наличии ")).json()
    assert (made["subject"], made["channel_kind"]) == ("Новая глазурь в наличии", "email")
    post_json(client, f"{URL}/{made['id']}/launch")
    assert run(noon) == ["sent"]
    assert run(noon + timedelta(minutes=10)) == ["limit"]  # 1 письмо в день — лимит ящика
    sent = Message.objects.get(direction="out", opener=True)
    assert (sent.dialog.channel, sent.subject) == (box, "Новая глазурь в наличии")
    assert sent.text.endswith(service.STOP_LINE)


def test_whatsapp_campaign_keeps_no_subject(client, people, line, noon, run):
    """Отрицательная проверка: у WhatsApp темы нет, даже если она пришла в запросе."""
    person(line, "Кафе 1")
    login(client, people["marketer"])
    made = post_json(client, URL, body(line, subject="Тема")).json()
    assert (made["subject"], made["channel_kind"]) == ("", "whatsapp")
    post_json(client, f"{URL}/{made['id']}/launch")
    assert run(noon) == ["sent"]
    assert Message.objects.get(direction="out", origin="system").subject == ""
