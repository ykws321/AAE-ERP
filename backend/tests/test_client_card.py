"""Карточка клиента: создание, правка, история и отмена слияния."""

import pytest

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.clients import dedup
from apps.clients.models import Client, ClientAlias, ClientPair, Contact, MergeRecord

from .conftest import do_login, post_json

CLIENTS = "/api/v1/clients"
PAIRS = "/api/v1/clients/pairs"


@pytest.fixture
def manager(client, make_user):
    user = make_user(role=Role.MANAGER)
    do_login(client)
    return user


def create(client, **body):
    return post_json(client, CLIENTS, {"name": "ТОО Ромашка", "city": "алматы", **body})


def phones(client_id):
    rows = Contact.objects.filter(client_id=client_id).order_by("-is_primary", "id")
    return [(row.phone, row.name, row.is_primary) for row in rows]


# --- Создание ------------------------------------------------------------------------


def test_manager_creates_a_card_with_phones(client, manager):
    body = {
        "contact_person": "  Айгуль   Сериковна ",
        "bin": "123456789012",
        "email": "Zakaz@Romashka.kz",
        "next_contact_on": "2026-12-05",
        "note": "Первая строка\nВторая строка",
        "contacts": [
            {"phone": "8 701 000 00 01", "name": "Айгуль"},
            {"phone": "+7 (727) 300-00-02"},
            {"phone": "87010000001"},  # повтор первого номера
            {"phone": "  "},
        ],
    }
    response = create(client, **body)
    assert response.status_code == 200, response.content
    card = response.json()
    assert (card["name"], card["city"], card["contact_person"]) == (
        "ТОО Ромашка",
        "Алматы",
        "Айгуль Сериковна",
    )
    assert (card["email"], card["next_contact_on"]) == ("zakaz@romashka.kz", "2026-12-05")
    assert card["note"] == "Первая строка\nВторая строка"
    assert [(c["phone"], c["kind"], c["is_primary"]) for c in card["contacts"]] == [
        ("+77010000001", "mobile", True),
        ("+77273000002", "landline", False),
    ]
    saved = Client.objects.get(pk=card["id"])
    assert saved.name_key == "ромашка"
    found = client.get(CLIENTS, {"q": "ромашка"}).json()
    assert [item["id"] for item in found["items"]] == [card["id"]]
    log = AuditLog.objects.get(action="clients.created")
    assert (log.actor, log.object_id, log.data["phones"]) == (manager, str(card["id"]), 2)


def test_wide_digits_become_plain_digits(client, manager):
    """Цифры полной ширины (клавиатура Китая) в номере и БИН: в базе 0–9, дубль находится."""

    def wide(text):
        return "".join(chr(0xFF10 + int(sign)) if sign.isascii() and sign.isdigit() else sign
                       for sign in text)  # fmt: skip

    card = create(client, bin=wide("123456789012"), contacts=[{"phone": wide("8 701 000 00 01")}])
    assert card.status_code == 200, card.content
    saved = Client.objects.get(pk=card.json()["id"])
    assert saved.bin == "123456789012"
    assert list(saved.contacts.values_list("phone", flat=True)) == ["+77010000001"]
    again = create(client, name="ТОО Лилия", contacts=[{"phone": "+77010000001"}])
    assert again.json() == {"error": "phone_taken"}
    found = client.get(CLIENTS, {"q": wide("0000001")}).json()
    assert [item["id"] for item in found["items"]] == [saved.pk]


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"name": "  "}, 422, "name_required"),
        ({"name": "ТОО"}, 422, "name_required"),  # одна форма собственности — не название
        ({"bin": "12345"}, 422, "bad_bin"),
        ({"bin": "12345678901a"}, 422, "bad_bin"),
        ({"bin": "12345678901²"}, 422, "bad_bin"),  # «²» проходит isdigit(), но не цифра
        ({"email": "нет почты"}, 422, "bad_email"),
        ({"status": "vip"}, 422, "bad_status"),
        ({"next_contact_on": "05.12.2026"}, 422, "bad_date"),
        ({"next_contact_on": "0026-12-05"}, 422, "bad_date"),
        ({"contacts": [{"phone": "позвонить позже"}]}, 422, "bad_phone"),
        ({"contacts": [{"phone": "8701"}]}, 422, "bad_phone"),
        # Номер и лишние цифры в 1 поле: система не угадывает, что имел в виду человек.
        ({"contacts": [{"phone": "+7 701 000 00 01, 12345"}]}, 422, "bad_phone"),
        ({"activity": "я" * 256}, 422, "too_long"),
        ({"contacts": [{"phone": "+77010000009"}]}, 409, "phone_taken"),
        ({"bin": "999999999999"}, 409, "bin_taken"),
    ],
)
def test_bad_card_is_refused(client, manager, body, status, code):
    other = Client.objects.create(name="Лютик", name_key="лютик", bin="999999999999")
    Contact.objects.create(client=other, phone="+77010000009")
    response = create(client, **body)
    assert (response.status_code, response.json()) == (status, {"error": code})
    assert Client.objects.count() == 1
    assert not AuditLog.objects.filter(action="clients.created").exists()


def test_card_needs_a_name_and_the_right_role(client, make_user):
    assert post_json(client, CLIENTS, {"name": "Ромашка"}).status_code == 401
    make_user(role=Role.MARKETER)
    do_login(client)
    assert post_json(client, CLIENTS, {"name": "Ромашка"}).json() == {"error": "forbidden"}
    client.logout()
    make_user(email="m@example.kz", role=Role.MANAGER)
    do_login(client, email="m@example.kz")
    assert post_json(client, CLIENTS, {"city": "Алматы"}).json() == {"error": "name_required"}
    assert Client.objects.count() == 0
    actions = client.get("/api/v1/me").json()["actions"]
    assert actions == [
        "chat.work",
        "claims.create",
        "clients.act",
        "clients.edit",
        "clients.pairs",
        "deals.work",
        "orders.onec_sale",
        "orders.ship_mark",
        "orders.work",
        "payments.check",
        "prices.history",
        "prices.send",
        "prospects.touch",
        "samples.request",
        "samples.result",
    ]


# --- Правка --------------------------------------------------------------------------


def test_manager_edits_only_the_fields_he_sends(client, manager):
    card = create(
        client,
        activity="Кондитерский цех",
        contacts=[{"phone": "+77010000001", "name": "Айгуль"}, {"phone": "+77010000002"}],
    ).json()
    url = f"{CLIENTS}/{card['id']}"
    body = {
        "name": "ТОО Ромашка Плюс",
        "status": "active",
        "contacts": [{"phone": "+77010000002", "name": "бухгалтер"}, {"phone": "8 701 000 00 03"}],
    }
    edited = post_json(client, url, body)
    assert edited.status_code == 200, edited.content
    saved = Client.objects.get(pk=card["id"])
    assert (saved.name, saved.name_key, saved.status) == (
        "ТОО Ромашка Плюс",
        "ромашка плюс",
        "active",
    )
    assert (saved.activity, saved.city) == ("Кондитерский цех", "Алматы")  # не трогали
    assert phones(saved.pk) == [
        ("+77010000002", "бухгалтер", True),
        ("+77010000003", "", False),
    ]
    log = AuditLog.objects.get(action="clients.updated")
    assert log.data == {"fields": ["name", "status"], "phones_added": 1, "phones_removed": 1}
    assert "Ромашка" not in str(log.data)  # журнал хранит имена полей, а не значения
    # Пустое значение очищает поле. Запрос без изменений не пишет в журнал.
    assert post_json(client, url, {"activity": ""}).json()["activity"] == ""
    assert post_json(client, url, {"status": "active"}).status_code == 200
    assert AuditLog.objects.filter(action="clients.updated").count() == 2


def test_bad_edit_changes_nothing(client, manager):
    card = create(client, contacts=[{"phone": "+77010000001"}]).json()
    other = create(client, name="Лютик", bin="999999999999", contacts=[{"phone": "+77010000009"}])
    url = f"{CLIENTS}/{card['id']}"
    cases = [
        ({"name": ""}, 422, "name_required"),
        ({"bin": "999999999999"}, 409, "bin_taken"),
        ({"name": "Новое", "contacts": [{"phone": "+77010000009"}]}, 409, "phone_taken"),
        ({"name": "Новое", "contacts": [{"phone": "плохой"}]}, 422, "bad_phone"),
    ]
    for body, status, code in cases:
        response = post_json(client, url, body)
        assert (response.status_code, response.json()) == (status, {"error": code}), body
    saved = Client.objects.get(pk=card["id"])
    assert (saved.name, saved.bin, phones(saved.pk)) == (
        "ТОО Ромашка",
        "",
        [("+77010000001", "", True)],
    )
    assert post_json(client, f"{CLIENTS}/999999", {"name": "Нет"}).status_code == 404
    # Свой БИН и свой телефон карточка хранит без ошибки.
    own = post_json(client, f"{CLIENTS}/{other.json()['id']}", {"bin": "999999999999"})
    assert own.status_code == 200
    client.logout()
    assert post_json(client, url, {"name": "Чужой"}).status_code == 401


def test_edit_refreshes_the_questions_about_similar_clients(client, manager):
    first = create(client, contacts=[{"phone": "+77010000001"}]).json()
    second = create(client, name="Лютик", contacts=[{"phone": "+77010000002"}]).json()
    assert ClientPair.objects.count() == 0
    post_json(client, f"{CLIENTS}/{second['id']}", {"name": "Ромашка"})
    pair = ClientPair.objects.get()
    assert (pair.low_id, pair.high_id, pair.status) == (first["id"], second["id"], "open")
    # Название снова другое: вопрос уходит.
    post_json(client, f"{CLIENTS}/{second['id']}", {"name": "Лютик"})
    assert ClientPair.objects.count() == 0


def test_card_with_the_email_of_an_old_card_joins_the_old_card(client, manager):
    old = create(client, email="zakaz@romashka.kz", contacts=[{"phone": "+77010000001"}]).json()
    new = create(
        client,
        name="Ромашка кондитерская",
        email="ZAKAZ@romashka.kz",
        activity="Торты",
        contacts=[{"phone": "+77010000002"}],
    )
    # Общая почта: система сливает сама. Ответ — карточка, которая осталась.
    assert new.json()["id"] == old["id"]
    assert Client.objects.count() == 1
    assert [row[0] for row in phones(old["id"])] == ["+77010000001", "+77010000002"]
    entry = MergeRecord.objects.get()
    assert (entry.auto, entry.reasons, entry.kept_id) == (True, ["same_email"], old["id"])


# --- История и отмена слияния --------------------------------------------------------


def merged_pair(client):
    """2 карточки «Сластена» слиты ответом руководителя. Отдаёт (осталась, убрана, запись)."""
    kept = Client.objects.create(
        name="Сластена", name_key="сластена", city="Алматы", note="Наша заметка", source_key="k1"
    )
    Contact.objects.create(client=kept, phone="+77010000001", is_primary=True)
    gone = Client.objects.create(
        name="ИП Сластена",
        name_key="сластена",
        city="Алматы",
        activity="Торты",
        contact_person="Айгуль",
        note="Чужая заметка",
        source_key="g1",
        last_contact_on="2026-11-01",
    )
    Contact.objects.create(client=gone, phone="+77010000002", name="цех", is_primary=True)
    ClientAlias.objects.create(client=gone, source_key="g0")
    dedup.scan()
    pair = ClientPair.objects.get()
    answer = post_json(client, f"{PAIRS}/{pair.id}", {"verdict": "same", "keep": kept.id})
    assert answer.status_code == 200, answer.content
    return kept, gone, MergeRecord.objects.get()


def test_head_undoes_a_merge(client, make_user):
    head = make_user(role=Role.SALES_HEAD, first_name="Алия", last_name="Рахим")
    do_login(client)
    kept, gone, entry = merged_pair(client)
    kept.refresh_from_db()
    assert (kept.activity, kept.contact_person) == ("Торты", "Айгуль")
    assert kept.note == "Наша заметка\nЧужая заметка"
    # После слияния человек сам правит 1 поле: отмена его не трогает.
    post_json(client, f"{CLIENTS}/{kept.id}", {"contact_person": "Айгуль Сериковна"})
    history = client.get(f"{CLIENTS}/{kept.id}/merges").json()
    assert [(m["id"], m["name"], m["auto"], m["by"], m["undone"]) for m in history] == [
        (entry.id, "ИП Сластена", False, "Алия Рахим", False)
    ]
    assert history[0]["back"] is None

    undone = post_json(client, f"{CLIENTS}/merges/{entry.id}/undo")
    assert undone.status_code == 200, undone.content
    back = undone.json()
    assert (back["id"], back["name"], back["activity"]) == (gone.id, "ИП Сластена", "Торты")
    assert (back["note"], back["last_contact_on"]) == ("Чужая заметка", "2026-11-01")
    assert phones(gone.id) == [("+77010000002", "цех", True)]
    kept.refresh_from_db()
    assert (kept.activity, kept.contact_person, kept.note) == (
        "",
        "Айгуль Сериковна",
        "Наша заметка",
    )
    assert kept.last_contact_on is None
    assert phones(kept.id) == [("+77010000001", "", True)]
    restored = Client.objects.get(pk=gone.id)
    assert restored.created_at == gone.created_at
    assert sorted(restored.aliases.values_list("source_key", flat=True)) == ["g0"]
    assert not kept.aliases.exists()
    # Система не спрашивает и не сливает эту пару снова.
    assert ClientPair.objects.get().status == ClientPair.Status.DIFFERENT
    assert post_json(client, f"{PAIRS}/scan").json() == {"merged": 0, "new_questions": 0, "open": 0}
    after = client.get(f"{CLIENTS}/{kept.id}/merges").json()[0]
    assert (after["undone"], after["back"]) == (True, gone.id)
    again = post_json(client, f"{CLIENTS}/merges/{entry.id}/undo")
    assert (again.status_code, again.json()) == (409, {"error": "merge_undone"})
    assert post_json(client, f"{CLIENTS}/merges/999999/undo").status_code == 404
    log = AuditLog.objects.get(action="clients.merge_undone")
    assert (log.actor, log.data) == (head, {"restored": gone.id, "merge": entry.id})
    # Карточку потом удалили: ссылки на неё нет.
    Client.objects.filter(pk=gone.id).delete()
    assert client.get(f"{CLIENTS}/{kept.id}/merges").json()[0]["back"] is None


def test_manager_sees_the_history_but_does_not_undo(client, make_user):
    make_user(role=Role.SALES_HEAD)
    do_login(client)
    kept, _gone, entry = merged_pair(client)
    client.logout()
    make_user(email="m@example.kz", role=Role.MANAGER)
    do_login(client, email="m@example.kz")
    assert len(client.get(f"{CLIENTS}/{kept.id}/merges").json()) == 1
    refused = post_json(client, f"{CLIENTS}/merges/{entry.id}/undo")
    assert (refused.status_code, refused.json()) == (403, {"error": "forbidden"})
    assert Client.objects.count() == 1
    assert client.get(f"{CLIENTS}/999999/merges").status_code == 404


def test_undo_of_an_automatic_merge_stays_undone(client, make_user):
    make_user(role=Role.SALES_HEAD)
    do_login(client)
    old = create(client, email="zakaz@romashka.kz", contacts=[{"phone": "+77010000001"}]).json()
    create(client, name="Лютик", email="zakaz@romashka.kz", contacts=[{"phone": "+77010000002"}])
    entry = MergeRecord.objects.get()
    back = post_json(client, f"{CLIENTS}/merges/{entry.id}/undo").json()
    assert (back["name"], back["email"]) == ("Лютик", "zakaz@romashka.kz")
    assert Client.objects.count() == 2
    assert phones(old["id"]) == [("+77010000001", "", True)]
    # Общая почта осталась, но человек сказал «разные»: новый поиск карточки не сливает.
    assert post_json(client, f"{PAIRS}/scan").json() == {"merged": 0, "new_questions": 0, "open": 0}
    assert Client.objects.count() == 2


def test_undo_leaves_a_shared_phone_on_both_cards(db):
    first = Client.objects.create(name="Ромашка", name_key="ромашка", city="Алматы")
    second = Client.objects.create(name="Лютик", name_key="лютик", city="Астана")
    for owner in (first, second):
        Contact.objects.create(client=owner, phone="+77010000001", is_primary=True)
    Contact.objects.create(client=second, phone="+77010000002")
    assert dedup.scan()["merged"] == 1  # общий телефон: система сливает сама
    assert [row[0] for row in phones(first.id)] == ["+77010000001", "+77010000002"]
    dedup.undo(MergeRecord.objects.get().id)
    assert phones(first.id) == [("+77010000001", "", True)]
    assert phones(second.id) == [("+77010000001", "", True), ("+77010000002", "", False)]
    assert dedup.scan() == {"merged": 0, "new_questions": 0, "open": 0}
