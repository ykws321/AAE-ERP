"""У клиента несколько людей (T62, круг 87): кому CRM пишет и кого называет."""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.channels import service as channels
from apps.channels.models import Channel, Dialog, Member, Message, Stop
from apps.clients import service as clients
from apps.clients.models import Client, Contact

from .conftest import do_login, post_json

CARD = "/api/v1/clients"
CHAT = "/api/v1/chat"
BOSS, BOOK = "+77011110001", "+77011110002"


@pytest.fixture
def manager(make_user):
    return make_user(email="mgr@example.kz", role=Role.MANAGER)


@pytest.fixture
def line(manager):
    row = Channel.objects.create(code="wa1", title="Проба", state="working", mode="send",
                                 owner=manager)  # fmt: skip
    Member.objects.create(channel=row, user=manager)
    return row


def firm(name, *people):
    row = Client.objects.create(name=name, name_key=name.lower(), city="Алматы",
                                mailing_consent=True)  # fmt: skip
    for index, (phone, label) in enumerate(people):
        Contact.objects.create(client=row, phone=phone, name=label, is_primary=index == 0)
    return row


def talk(line, client, address, *, days=1, title="", phone=None):
    """Диалог, где клиент писал сам days дней назад."""
    moment = timezone.now() - timedelta(days=days)
    chat = address if "@" in address else f"{address[1:]}@s.whatsapp.net"
    row = Dialog.objects.create(channel=line, chat_id=chat, client=client, title=title,
                                phone=address if phone is None else phone,
                                last_at=moment)  # fmt: skip
    Message.objects.create(dialog=row, remote_id=f"in-{row.pk}", direction="in", origin="client",
                           text="Здравствуйте", sent_at=moment)  # fmt: skip
    return row


def chosen(line, client):
    """Кому уйдёт автосообщение и рассылка: правило 1."""
    auto = channels.client_dialog(client.pk)
    assert channels.client_dialog(client.pk, line.pk) == auto
    assert channels.mailing_dialogs(line.pk, [client.pk]).get(client.pk) == auto
    return auto


def test_crm_writes_to_the_main_phone_first(line):
    cafe = firm("Проба кафе", (BOSS, "Директор"), (BOOK, "Бухгалтер"))
    boss, book = talk(line, cafe, BOSS, days=9), talk(line, cafe, BOOK, days=1)
    # Бухгалтер писал последним, но основной телефон — директор: туда же пишут кнопки сотрудника.
    assert chosen(line, cafe) == boss.pk
    Stop.objects.create(contact=channels.openers.contact(boss))
    assert chosen(line, cafe) == book.pk


def test_person_removed_from_the_card_gets_nothing_from_the_crm(client, manager, line):
    cafe = firm("Проба кафе", (BOSS, "Директор"), (BOOK, "Бухгалтер"))
    talk(line, cafe, BOOK, days=1)
    assert chosen(line, cafe) is not None
    do_login(client, manager.email)
    answer = post_json(client, f"{CARD}/{cafe.pk}", {"contacts": [{"phone": BOSS, "name": ""}]})
    assert answer.status_code == 200, answer.json()
    assert chosen(line, cafe) is None
    # Переписка остаётся в карточке: историю клиента CRM не прячет.
    assert Dialog.objects.get().client_id == cafe.pk


def test_dialog_follows_the_person_to_the_new_company(client, manager, line):
    old, new = firm("Проба кафе", (BOSS, ""), (BOOK, "Бухгалтер")), firm("Проба пекарня")
    book = talk(line, old, BOOK)
    private = talk(line, None, "+77011110003")
    Dialog.objects.filter(pk=private.pk).update(is_personal=True)
    do_login(client, manager.email)
    post_json(client, f"{CARD}/{old.pk}", {"contacts": [{"phone": BOSS, "name": ""}]})
    people = [{"phone": BOOK, "name": "Бухгалтер"}, {"phone": "+77011110003", "name": ""}]
    assert post_json(client, f"{CARD}/{new.pk}", {"contacts": people}).status_code == 200
    book.refresh_from_db()
    private.refresh_from_db()
    assert (book.client_id, private.client_id) == (new.pk, None)  # личный диалог CRM не трогает
    assert (chosen(line, old), chosen(line, new)) == (None, book.pk)


def test_new_card_takes_the_dialog_that_had_no_card(client, manager, line):
    lone = talk(line, None, BOSS)
    do_login(client, manager.email)
    body = {"name": "Проба кафе", "city": "Алматы", "contacts": [{"phone": BOSS, "name": ""}]}
    card = post_json(client, CARD, body).json()
    lone.refresh_from_db()
    assert lone.client_id == card["id"]


def test_old_mail_address_gets_nothing(manager):
    box = Channel.objects.create(code="mail1", title="Ящик", kind="email", state="working",
                                 mode="send")  # fmt: skip
    cafe = firm("Проба кафе")
    mail = talk(box, cafe, "old@example.kz", phone="")
    assert chosen(box, cafe) == mail.pk  # почты в карточке нет: сравнить не с чем
    for address, expected in (("OLD@example.kz", mail.pk), ("new@example.kz", None)):
        Client.objects.filter(pk=cafe.pk).update(email=address)
        assert chosen(box, cafe) == expected


def test_window_names_the_people_and_the_file_goes_to_the_chosen_one(client, manager, line):
    office = "+77272500000"
    cafe = firm("Проба кафе", (BOSS, "Директор"), (BOOK, "Бухгалтер"))
    Contact.objects.create(client=cafe, phone=office, kind="landline")
    stranger = firm("Проба пекарня", ("+77011110009", ""))
    boss, book = talk(line, cafe, BOSS), talk(line, cafe, BOOK, title="Aika")
    do_login(client, manager.email)
    people = client.get(f"{CHAT}/recipients?client_id={cafe.pk}").json()
    assert [(row["phone"], row["name"], row["is_primary"]) for row in people] == [
        (BOSS, "Директор", True),
        (BOOK, "Бухгалтер", False),
    ]
    order = post_json(client, "/api/v1/orders", {"client_id": cafe.pk}).json()["id"]
    url = f"/api/v1/orders/{order}/send"
    assert post_json(client, url, {}).status_code == 200
    assert post_json(client, url, {"contact_id": people[1]["id"]}).status_code == 200
    files = Message.objects.filter(direction="out").order_by("id")
    assert [row.dialog_id for row in files] == [boss.pk, book.pk]
    # Телефон другого клиента: файл не уходит.
    other = {"contact_id": stranger.contacts.get().pk}
    assert post_json(client, url, other).status_code == 404
    # Список чатов и шапка называют человека по карточке: «Aika» не говорит, кто это.
    rows = client.get(f"{CHAT}/dialogs").json()["items"]
    assert {row["title"]: row["contact"] for row in rows} == {"": "Директор", "Aika": "Бухгалтер"}


def test_window_asks_for_the_number_when_nobody_wrote_yet(client, manager, line):
    """Номеров у сотрудника 2, а с человеком не писали: отправка отвечала «Выберите номер», а
    выбрать его в окне было негде."""
    cafe = firm("Проба кафе", (BOSS, "Директор"), (BOOK, "Бухгалтер"))
    boss = talk(line, cafe, BOSS)
    do_login(client, manager.email)

    def numbers():
        rows = client.get(f"{CHAT}/recipients?client_id={cafe.pk}").json()
        return {row["name"]: [number["id"] for number in row["numbers"]] for row in rows}

    assert numbers() == {"Директор": [], "Бухгалтер": []}  # номер 1: выбирать не из чего
    more = [Channel.objects.create(code=code, title=code, state="working", mode=mode, kind=kind,
                                   owner=manager)
            for code, mode, kind in (("wa2", "send", "whatsapp"), ("wa3", "mirror", "whatsapp"),
                                     ("ig1", "send", "instagram"))]  # fmt: skip
    Member.objects.bulk_create(Member(channel=row, user=manager) for row in more)
    foreign = Channel.objects.create(code="wa4", title="Чужой", state="working", mode="send",
                                     owner=manager)  # fmt: skip
    # С директором уже пишут: номер известен. Для бухгалтера — только номера, что умеют отправлять.
    assert numbers() == {"Директор": [], "Бухгалтер": [line.pk, more[0].pk]}
    order = post_json(client, "/api/v1/orders", {"client_id": cafe.pk}).json()["id"]
    url = f"/api/v1/orders/{order}/send"
    book = {"contact_id": cafe.contacts.get(phone=BOOK).pk}
    assert post_json(client, url, book).json() == {"error": "choose_number"}
    assert post_json(client, url, {**book, "channel_id": foreign.pk}).status_code == 404
    assert not Message.objects.filter(direction="out").exists()
    assert post_json(client, url, {**book, "channel_id": more[0].pk}).status_code == 200
    fresh = Dialog.objects.exclude(pk=boss.pk).get()
    assert (fresh.channel, fresh.phone) == (more[0], BOOK)
    assert Message.objects.get(direction="out").dialog == fresh
    assert numbers() == {"Директор": [], "Бухгалтер": []}  # теперь пишут и с ним


def test_only_people_who_write_to_clients_see_the_recipients(client, make_user, line):
    cafe = firm("Проба кафе", (BOSS, ""))
    allowed = set()
    for role in Role.values:
        do_login(client, make_user(email=f"{role}@example.kz", role=role).email)
        if client.get(f"{CHAT}/recipients?client_id={cafe.pk}").status_code == 200:
            allowed.add(role)
        client.logout()
    assert allowed == {Role.MANAGER, Role.TEAM_LEAD, Role.SALES_HEAD, Role.PLATFORM_OWNER}


def test_dialog_follows_the_phone_from_a_file(line):
    old, new = firm("Проба кафе", (BOSS, "")), firm("Проба пекарня")
    book = talk(line, old, BOOK)
    clients._add_contacts(new, [{"number": BOOK, "kind": "mobile", "label": ""}])
    book.refresh_from_db()
    assert book.client_id == new.pk


def test_phone_on_another_card_is_not_the_phone_of_this_client(line):
    old, new = firm("Проба кафе"), firm("Проба пекарня")
    book = talk(line, old, BOOK)
    Contact.objects.create(client=new, phone=BOOK)  # в обход форм: диалог остался за прежней
    assert chosen(line, old) is None
    assert Dialog.objects.get(pk=book.pk).client_id == old.pk
