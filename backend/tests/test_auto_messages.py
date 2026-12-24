"""Автосообщения раздела «Кампании» (S42): событие заказа пишет клиенту по правилам."""

from datetime import time, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.campaigns import service
from apps.campaigns.models import AutoMessage, AutoSent, Campaign, Recipient
from apps.channels.models import Channel, Dialog, Message, Stop
from apps.orders.models import Order

from .conftest import do_login, post_json
from .test_campaigns import person

URL = "/api/v1/campaigns/auto"


@pytest.fixture
def people(make_user):
    return {
        "marketer": make_user(email="mark@example.kz", role=Role.MARKETER),
        "head": make_user(email="head@example.kz", role=Role.SALES_HEAD),
        "manager": make_user(email="mgr@example.kz", role=Role.MANAGER),
    }


@pytest.fixture
def line(db):
    hours = {"hours_from": time(9, 0), "hours_to": time(20, 0), "send_days": "1234567"}
    return Channel.objects.create(code="wa1", title="Проба", state="working", mode="send", **hours)


@pytest.fixture
def tick(monkeypatch):
    """Обход автосообщений в заданную минуту: часы системы стоят на ней, пока обход идёт."""
    real = timezone.now

    def _tick(moment):
        monkeypatch.setattr(timezone, "now", lambda: moment)
        try:
            return service.auto_round()
        finally:
            monkeypatch.setattr(timezone, "now", real)

    return _tick


def enable(*kinds, **texts):
    service._auto_rows(create=True)
    for kind in kinds:
        row = AutoMessage.objects.get(kind=kind)
        row.enabled, row.enabled_at = True, timezone.now()
        row.text = texts.get(kind, row.text)
        row.save()


def order(client, owner, moment, **fields):
    made = Order.objects.create(client=client, owner=owner, stage=fields.pop("stage", "reserve"),
                                stage_at=moment, total=fields.pop("total", Decimal("120000")),
                                **fields)  # fmt: skip
    return made


def sent_texts(client):
    return list(
        Message.objects.filter(dialog__client=client, origin="system")
        .order_by("sent_at", "id")
        .values_list("text", flat=True)
    )


def test_auto_messages_start_off_and_the_marketer_edits_them(client, people, line, make_user):
    do_login(client, people["marketer"].email)
    shown = client.get(URL).json()
    assert [row["kind"] for row in shown["items"]] == list(service.AUTO_KINDS)
    assert not any(row["enabled"] for row in shown["items"]) and shown["can_work"]
    reserved = shown["items"][0]
    assert reserved["text"] == service.AUTO_TEXT["order_reserved"] and reserved["fields"] == [
        "номер",
        "сумма",
    ]
    payment = next(row for row in shown["items"] if row["kind"] == "payment_before")
    assert payment["fields"] == ["номер", "сумма", "срок"]
    # {срок} есть только у напоминаний об оплате; неизвестное поле — ошибка.
    for text in ("Заказ {номер}, срок {срок}", "Заказ {номера}"):
        answer = post_json(client, f"{URL}/order_reserved", {"enabled": True, "text": text})
        assert answer.json() == {"error": "bad_placeholder"}
    assert post_json(client, f"{URL}/order_reserved", {"text": " "}).json() == {
        "error": "text_required"
    }  # fmt: skip
    body = {"enabled": True, "text": "Заказ № {номер} принят.", "channel_id": line.pk + 9}
    assert post_json(client, f"{URL}/order_reserved", body).json() == {"error": "bad_channel"}
    assert post_json(client, f"{URL}/vip", body).status_code == 404
    body["channel_id"] = line.pk
    saved = post_json(client, f"{URL}/order_reserved", body).json()["items"][0]
    assert (saved["enabled"], saved["channel"], saved["updated_by"]) == (
        True,
        "Проба",
        "mark@example.kz",
    )
    # Номер не отправляет: включённое автосообщение молчит, и список называет причину (круг 60).
    assert [row["kind"] for row in client.get(URL).json()["items"] if row["held"]] == []
    line.mode = "mirror"
    line.save()
    # Не в счёт: выключенное с этим номером и включённое без выбранного номера.
    for kind, channel in (("order_packed", line), ("payment_before", None)):
        AutoMessage.objects.update_or_create(
            kind=kind, defaults={"channel": channel, "enabled": channel is None, "text": "Текст"}
        )
    held = [row["kind"] for row in client.get(URL).json()["items"] if row["held"]]
    assert held == ["order_reserved"]
    line.mode = "send"
    line.save()
    first = AutoMessage.objects.get(kind="order_reserved").enabled_at
    post_json(client, f"{URL}/order_reserved", {**body, "text": "Заказ № {номер} в работе."})
    assert AutoMessage.objects.get(kind="order_reserved").enabled_at == first  # не включали заново
    assert AuditLog.objects.filter(action="campaigns.auto_changed").count() == 2
    do_login(client, people["manager"].email)
    assert client.get(URL).status_code == 403
    do_login(client, make_user(email="acc@example.kz", role=Role.ACCOUNTANT).email)
    assert client.get(URL).status_code == 403


def test_order_events_write_service_messages_once(people, line, noon, tick):
    buyer = person(line, "Проба кафе", consent=False)  # сервис о заказе не требует согласия
    enable("order_reserved", "order_documents", "order_packed")
    old = order(buyer, people["manager"], timezone.now() - timedelta(days=1))  # до включения
    fresh = order(buyer, people["manager"], noon)
    # Клиент ждёт ответа менеджера: сообщение о заказе всё равно идёт, это не реклама.
    Message.objects.create(dialog=Dialog.objects.get(client=buyer), remote_id="in-wait",
                           direction="in", origin="client", text="Когда доставка?",
                           sent_at=noon - timedelta(minutes=30))  # fmt: skip
    assert tick(noon.replace(hour=20, minute=30)) == ["later"]  # вечер: ждёт утра
    assert tick(noon) == ["sent"]
    assert sent_texts(buyer) == [
        f"Заказ № {fresh.pk} подтверждён. Сумма: 120 000 ₸. Сообщим, когда товар будет готов."
    ]
    assert tick(noon + timedelta(minutes=5)) == []  # второй обход не пишет второй раз
    assert not AutoSent.objects.filter(order=old).exists()
    # Документы: только у заказа «с документами». Сборка: пока заказ не отгружен.
    Order.objects.filter(pk=fresh.pk).update(stage="documents", docs_ready_at=noon, docs="without")
    assert tick(noon + timedelta(minutes=10)) == []
    Order.objects.filter(pk=fresh.pk).update(docs="with")
    Order.objects.filter(pk=fresh.pk).update(packed_at=noon, shipped_at=noon)
    assert tick(noon + timedelta(minutes=15)) == ["sent"]
    assert sent_texts(buyer)[-1] == f"Документы по заказу № {fresh.pk} готовы."
    # «Стоп»: автосообщение не уходит, запись «пропущено» не даёт писать снова.
    other = person(line, "Проба пекарня")
    Stop.objects.create(contact=Dialog.objects.get(client=other).phone)
    packed = order(other, people["manager"], noon, stage="payment", packed_at=noon)
    assert tick(noon + timedelta(minutes=20)) == ["skipped"]
    assert AutoSent.objects.get(order=packed).reason == "no_dialog"
    assert tick(noon + timedelta(minutes=25)) == []


def test_payment_reminders_come_the_day_before_and_after_the_due_date(people, line, noon, tick):
    buyer = person(line, "Проба кафе")
    enable("payment_before", "payment_overdue")
    shipped = {"stage": "payment", "shipped_at": noon - timedelta(days=10)}
    day = timezone.localdate(noon)
    tomorrow = order(buyer, people["manager"], noon, due_on=day + timedelta(days=1), **shipped)
    late = order(buyer, people["manager"], noon, due_on=day - timedelta(days=1), **shipped)
    order(buyer, people["manager"], noon, due_on=day - timedelta(days=4), **shipped)  # давно
    order(buyer, people["manager"], noon, due_on=day + timedelta(days=1), paid_at=noon,
          **shipped)  # fmt: skip
    order(buyer, people["manager"], noon, due_on=day + timedelta(days=1), stage="reserve")
    # Часть клиент уже заплатил (T78): напоминание называет остаток.
    part = order(buyer, people["manager"], noon, due_on=day + timedelta(days=1),
                 paid_sum=50000, left_sum=70000, **shipped)  # fmt: skip
    # Клиент вернул весь товар: он ничего не должен, напоминаний нет.
    for days in (1, -1):
        order(buyer, people["manager"], noon, due_on=day + timedelta(days=days), left_sum=0,
              **shipped)  # fmt: skip
    assert sorted(tick(noon)) == ["sent", "sent", "sent"]
    when = (day + timedelta(days=1)).strftime("%d.%m.%Y")
    texts = sent_texts(buyer)
    assert f"Напоминаем: срок оплаты заказа № {tomorrow.pk} на 120 000 ₸ — завтра, {when}." in texts
    assert any(text.startswith(f"Срок оплаты заказа № {late.pk}") for text in texts)
    rest = f"№ {part.pk} на остаток 70\u00a0000\u00a0₸ — завтра, {when}."
    assert f"Напоминаем: срок оплаты заказа {rest}" in texts


def test_overdue_reminder_waits_while_the_client_waits_for_an_answer(people, line, noon, tick):
    buyer = person(line, "Проба кафе")
    enable("payment_overdue")
    day = timezone.localdate(noon)
    order(buyer, people["manager"], noon, stage="payment", shipped_at=noon - timedelta(days=9),
          due_on=day - timedelta(days=1))  # fmt: skip
    Message.objects.create(dialog=Dialog.objects.get(client=buyer), remote_id="in-wait",
                           direction="in", origin="client", text="Когда доставка?",
                           sent_at=noon - timedelta(minutes=30))  # fmt: skip
    assert tick(noon) == ["later"]
    assert not AutoSent.objects.exists()  # запись до отправки снята: следующий обход попробует
    # 2 обхода одновременно: заказ уже записан — второй обход не пишет клиенту.
    row = AutoMessage.objects.get(kind="payment_overdue")
    fact = Order.objects.values("id", "client_id", "total", "due_on").get()
    AutoSent.objects.create(kind=row.kind, order_id=fact["id"], client_id=buyer.pk, state="sent")
    rules = {line.pk: service._channel(line.pk)}
    assert service._auto_one(row, fact, noon, rules) == "taken"


def test_first_order_message_is_an_ad(people, line, noon, tick):
    enable("first_order", "survey")
    agreed, silent, busy = (person(line, f"Проба {name}", consent=name != "без")
                            for name in ("да", "без", "рассылка"))  # fmt: skip
    for client in (agreed, silent, busy):
        order(client, people["manager"], noon, stage="closed", shipped_at=noon - timedelta(days=4))
    # «Рассылка» получила кампанию 2 дня назад: реклама ждёт 7 дней.
    campaign = Campaign.objects.create(name="Проба", segment="all", channel=line, text="Проба",
                                       status="done")  # fmt: skip
    Recipient.objects.create(campaign=campaign, client=busy, dialog_id=0, state="sent",
                             due_at=noon, sent_at=noon - timedelta(days=2))  # fmt: skip
    assert sorted(tick(noon)) == ["later", "sent", "skipped"]
    assert AutoSent.objects.get(client=silent).reason == "no_consent"
    assert len(sent_texts(agreed)) == 1 and sent_texts(busy) == []
    # Реклама: о её отказе говорит раздел «Кампании», а не экран дня менеджера.
    assert not Message.objects.get(dialog__client=agreed, origin="system").notice
    # Знакомство — реклама: кампания этому клиенту ждёт неделю.
    assert service._had_ad(agreed.pk, noon + timedelta(days=6))
    assert not service._had_ad(agreed.pk, noon + timedelta(days=8))
    # Второй заказ — не первый: знакомства нет.
    order(agreed, people["manager"], noon, stage="closed", shipped_at=noon - timedelta(days=3))
    assert tick(noon + timedelta(minutes=5)) == ["later"]  # только «Рассылка» ждёт
    # 3-й заказ через 2 дня после отгрузки — опрос, без согласия.
    order(agreed, people["manager"], noon, stage="closed", shipped_at=noon - timedelta(days=1))
    assert tick(noon + timedelta(minutes=10)) == ["later"]
    assert sorted(tick(noon + timedelta(days=1, minutes=10))) == ["later", "sent"]
    assert sent_texts(agreed)[-1] == service.AUTO_TEXT["survey"]


def test_list_counts_sent_and_skipped_for_30_days(client, people, line, noon, tick):
    buyer = person(line, "Проба кафе")
    enable("order_reserved")
    order(buyer, people["manager"], noon)
    tick(noon)
    do_login(client, people["head"].email)
    row = client.get(URL).json()["items"][0]
    assert (row["sent"], row["skipped"], row["enabled"]) == (1, 0, True)
    assert row["last_sent_at"]
    AutoSent.objects.update(created_at=timezone.now() - timedelta(days=31))
    assert client.get(URL).json()["items"][0]["sent"] == 0


def test_hours_of_the_number_apply(people, line, noon, tick):
    buyer = person(line, "Проба кафе")
    enable("order_reserved")
    order(buyer, people["manager"], noon)
    line.hours_from, line.hours_to = time(13, 0), time(17, 0)
    line.save()
    assert tick(noon) == ["later"]
    assert tick(noon.replace(hour=13)) == ["sent"]


# ---------- «Снова в наличии» (S43, D-186): приход по листу ожидания пишет клиенту ----------


def waiting(buyer, owner, name, arrived_at, state="arrived"):
    from apps.catalog.models import Product
    from apps.demand.models import Waiting

    product = Product.objects.create(onec_ref=f"ref-{name}", code=name[:5], name=name,
                                     name_key=name.lower(), synced_at=timezone.now())  # fmt: skip
    return Waiting.objects.create(client=buyer, product=product, quantity=Decimal("10"),
                                  docs="without", owner=owner, state=state,
                                  arrived_at=arrived_at)  # fmt: skip


def test_back_in_stock_tells_the_waiting_client_once_and_closes_the_record(people, line, noon,
                                                                          tick):  # fmt: skip
    from apps.demand.models import Waiting

    buyer = person(line, "Кафе Ожидание", consent=False)  # сам просил сообщить: не реклама
    stranger = person(line, "Без диалога", wrote=False)
    Dialog.objects.filter(client=stranger).delete()
    before = waiting(buyer, people["manager"], "Глазурь старая", timezone.now() - timedelta(days=1))
    enable("back_in_stock")
    glaze = waiting(buyer, people["manager"], "Глазурь шоколадная 5 кг", noon)
    lost = waiting(stranger, people["manager"], "Какао 1 кг", noon)
    still = waiting(buyer, people["manager"], "Ещё ждёт", None, state="waiting")
    assert sorted(tick(noon)) == ["sent", "skipped"]
    assert sent_texts(buyer)[-1] == (
        "Товар «Глазурь шоколадная 5 кг» снова в наличии. "
        "Оформить заказ? Ответьте на это сообщение."
    )
    assert AutoSent.objects.get(waiting=glaze).state == "sent"
    assert AutoSent.objects.get(waiting=lost).reason == "no_dialog"
    states = dict(Waiting.objects.values_list("pk", "state"))
    # Сообщили — запись закрыта; без диалога — задача менеджера остаётся; до включения — не пишем.
    assert (states[glaze.pk], states[lost.pk], states[before.pk], states[still.pk]) == (
        "done", "arrived", "arrived", "waiting")  # fmt: skip
    assert AuditLog.objects.filter(action="demand.told").count() == 1
    assert tick(noon + timedelta(minutes=5)) == []  # 1 сообщение на запись
    assert len(sent_texts(buyer)) == 1


def test_back_in_stock_waits_while_the_client_waits_for_the_manager(people, line, noon, tick):
    from apps.demand.models import Waiting

    buyer = person(line, "Кафе Вопрос", consent=False)
    enable("back_in_stock")
    row = waiting(buyer, people["manager"], "Сахарная пудра", noon)
    Message.objects.create(dialog=Dialog.objects.get(client=buyer), remote_id="in-ask",
                           direction="in", origin="client", text="Есть ли пудра?",
                           sent_at=noon - timedelta(minutes=10))  # fmt: skip
    assert tick(noon) == ["later"]
    assert not AutoSent.objects.exists() and Waiting.objects.get(pk=row.pk).state == "arrived"


def test_message_that_did_not_go_is_not_counted_as_sent(client, people, line, noon, tick):
    """Номер принял автосообщение, а отправить не смог: список писал «отправлено», запись листа
    ожидания закрывалась, и о приходе товара клиент не узнавал (T62)."""
    from apps.demand.models import Waiting

    buyer = person(line, "Кафе Отказ", consent=False)
    enable("order_reserved", "back_in_stock")
    order(buyer, people["manager"], noon)
    glaze = waiting(buyer, people["manager"], "Глазурь", noon)
    syrup = waiting(buyer, people["manager"], "Сироп", noon)
    assert tick(noon) == ["sent"] * 3
    # Сообщение о заказе — не реклама: его отказ виден на экране дня.
    assert set(Message.objects.filter(origin="system").values_list("notice", flat=True)) == {True}

    def state(row):
        return Waiting.objects.get(pk=row.pk).state

    def mark(kind, status, **source):
        row = AutoSent.objects.get(kind=kind, **source)
        Message.objects.filter(pk=row.message_id).update(status=status)

    mark("back_in_stock", "unsure", waiting=syrup)
    assert tick(noon + timedelta(minutes=5)) == []
    assert (state(glaze), state(syrup)) == ("done", "done")  # могло и дойти: решает человек
    mark("back_in_stock", "failed", waiting=glaze)
    mark("order_reserved", "failed")
    assert tick(noon + timedelta(minutes=10)) == []  # второй раз CRM сама не пишет
    assert (state(glaze), state(syrup)) == ("arrived", "done")
    row = AuditLog.objects.get(action="demand.waiting_reopened")
    assert row.data == {"by": "auto_message"}
    # Менеджер сообщил сам и закрыл запись: следующий обход её не открывает.
    Waiting.objects.filter(pk=glaze.pk).update(state="done", closed_at=noon)
    tick(noon + timedelta(minutes=15))
    assert state(glaze) == "done"

    do_login(client, people["head"].email)
    counts = {row["kind"]: (row["sent"], row["lost"], row["skipped"])
              for row in client.get(URL).json()["items"]}  # fmt: skip
    assert counts["order_reserved"] == (0, 1, 0)
    assert counts["back_in_stock"] == (1, 1, 0)
    assert counts["order_packed"] == (0, 0, 0)


def test_messages_about_payment_and_stock_wait_for_the_exchange(people, line, noon, tick):
    """Обмен с 1С стоит: клиент мог уже заплатить, а CRM писала «оплата просрочена» (T62)."""
    from apps.onec.models import SyncRun

    late, soon, buyer = (person(line, f"Кафе {n}", consent=False) for n in range(3))
    enable("order_reserved", "payment_before", "payment_overdue", "back_in_stock")
    day = timezone.localdate(noon)
    shipped = {"stage": "payment", "shipped_at": noon - timedelta(days=5)}
    order(late, people["manager"], noon, **shipped, due_on=day - timedelta(days=1))
    order(soon, people["manager"], noon, **shipped, due_on=day + timedelta(days=1))
    order(buyer, people["manager"], noon)
    waiting(buyer, people["manager"], "Глазурь", noon)
    run = SyncRun.objects.create(run="r1")
    SyncRun.objects.filter(pk=run.pk).update(finished_at=noon - timedelta(minutes=16))
    assert tick(noon) == ["sent"]  # заказ в резерве — дело CRM, 1С тут ни при чём
    assert AutoSent.objects.get().kind == "order_reserved"
    SyncRun.objects.filter(pk=run.pk).update(finished_at=noon - timedelta(minutes=1))
    assert tick(noon) == ["sent"] * 3
