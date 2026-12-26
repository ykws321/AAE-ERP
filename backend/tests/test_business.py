"""Чем занимается клиент (T62, круг 115): ответ на квалификации, рубрика найденной компании и поле
«Деятельность» — 1 факт. Без него у клиента нет сегмента: он выпадает из «Рынка», белых пятен и
кампаний по сегменту. В рабочей CRM деятельности не было у 90 карточек из 114."""

import pytest
from django.utils import timezone

from apps.accounts.models import Role, RoleGrant
from apps.audit.models import AuditLog
from apps.clients import service as clients
from apps.clients.models import Client, Contact
from apps.deals import service as deals
from apps.deals.models import Deal
from apps.pricelists import service as pricelists
from apps.pricelists.models import Industry
from apps.prospects.models import Prospect

from .conftest import post_json
from .test_channels import gateway_settings  # noqa: F401
from .test_deals import DEALS, login, move, new_lead, staff  # noqa: F401
from .test_prospects import URL as PROSPECTS
from .test_prospects import found, listed, number, people  # noqa: F401

CLIENTS = "/api/v1/clients"
UNFILLED = f"{CLIENTS}/unfilled"


def segment(client_card) -> str:
    row = {"id": 1, "name": client_card.name, "activity": client_card.activity}
    return pricelists.client_segments([row])[1]


# ---------- Квалификация и карточка ----------


@pytest.fixture
def lead(client, staff):  # noqa: F811
    login(client, staff["manager"])
    return new_lead(client, name="ТОО Проба", city="Алматы").json()


def facts(client, deal, **values):
    answer = post_json(client, f"{DEALS}/{deal['id']}/facts", values)
    assert answer.status_code == 200, answer.content
    return answer.json()["facts"]


def test_answer_from_the_deal_fills_the_card(client, lead):
    card = Client.objects.get()
    assert facts(client, lead, production=" Пекарня  на дому ")["production"] == "Пекарня на дому"
    card.refresh_from_db()
    assert card.activity == "Пекарня на дому" and segment(card) == "Пекарни и кофейни"
    log = AuditLog.objects.get(action="clients.updated")
    assert log.data["fields"] == ["activity"]
    # Исправили ответ в сделке — карточка идёт за ним. Очистили — карточка помнит.
    facts(client, lead, production="Кофейня")
    card.refresh_from_db()
    assert card.activity == "Кофейня"
    assert facts(client, lead, production="")["production"] == "Кофейня"
    card.refresh_from_db()
    assert card.activity == "Кофейня"


def test_word_written_in_the_card_stays(client, lead):
    facts(client, lead, production="Пекарня")
    card = Client.objects.get()
    post_json(client, f"{CLIENTS}/{card.pk}", {"activity": "Сеть кофеен"})
    facts(client, lead, production="Пекарня и кафе")
    card.refresh_from_db()
    assert card.activity == "Сеть кофеен"
    assert AuditLog.objects.filter(action="clients.updated").count() == 2


def test_deal_answer_does_not_replace_the_word_from_the_card(client, lead):
    """Сделка показывает слово карточки. Поправили его в сделке — карточка остаётся как была."""
    Client.objects.update(activity="Ресторан")
    assert facts(client, lead, production="Пекарня")["production"] == "Пекарня"
    assert Client.objects.get().activity == "Ресторан"
    assert not AuditLog.objects.filter(action="clients.updated").exists()


def test_deal_fills_the_card_only_with_the_right_to_edit_it(client, lead):
    """Роли оставили сделки, а правку карточек закрыли: ответ остаётся в сделке."""
    RoleGrant.objects.create(
        role=Role.MANAGER, kind=RoleGrant.Kind.ACTION, code="clients.edit", allowed=False
    )
    assert facts(client, lead, production="Пекарня")["production"] == "Пекарня"
    assert Client.objects.get().activity == ""


def test_deal_does_not_ask_what_the_card_knows(client, lead):
    deal = Deal.objects.get()
    move(client, lead["id"], "qualify")
    url = f"{DEALS}/{lead['id']}"
    assert "production" in client.get(url).json()["missing"]
    Client.objects.update(activity="Ресторан")
    seen = client.get(url).json()
    assert seen["facts"]["production"] == "Ресторан" and "production" not in seen["missing"]
    assert deals.lead_facts(deal.client_id)["production"] == "Ресторан"
    # Окно шлёт всю квалификацию: ответ из карточки в журнал правкой не идёт.
    rest = {"volume": "500 кг", "groups": "мак", "supplier": "нет"}
    facts(client, lead, production="Ресторан", **rest)
    log = AuditLog.objects.get(action="deals.facts_changed")
    assert log.data["fields"] == ["volume", "groups", "supplier"]
    assert move(client, lead["id"], "offer").json()["stage"] == "offer"


def test_other_funnels_keep_their_own_facts(client, lead):
    Client.objects.update(activity="Ресторан")
    Deal.objects.update(funnel="growth", stage="idea")
    assert deals.facts_of(Deal.objects.get()) == {}


# ---------- Поиск компаний ----------


def test_found_company_brings_all_it_knows(client, people, listed, number):  # noqa: F811
    Prospect.objects.filter(name="Пекарня Вторая").update(site="https://two.example/" + "a" * 200)
    login(client, people["manager"])
    rows = found(client, listed["criteria"])
    ids = [rows[name]["id"] for name in ("Кондитерская Мёд", "Пекарня Вторая")]
    Prospect.objects.filter(pk=ids[0]).update(site="https://med.example")
    body = {"ids": ids, "channel_id": number.pk, "text": "Здравствуйте!"}
    assert post_json(client, f"{PROSPECTS}/touch", body).json()["sent"] == 2
    med = Client.objects.get(name="Кондитерская Мёд")
    assert (med.activity, med.address, med.site) == (
        "Кондитерские, Еда", "ул. Ленина 1", "https://med.example")  # fmt: skip
    assert med.note.startswith("Поиск компаний. Instagram: ")
    assert segment(med) == "Кондитерское производство"
    other = Client.objects.get(name="Пекарня Вторая")
    # Длинный адрес сайта не режем: обрезанный не откроется. Компания из-за него не пропадает.
    assert (other.site, other.activity, other.note) == ("", "Пекарни, Еда", "Поиск компаний")


# ---------- Сегмент ----------


@pytest.mark.parametrize(
    ("activity", "name", "segment_name"),
    [
        # Имя индустрии из списка всегда даёт свой сегмент: «кондитер» есть и у домашних.
        ("Кондитерское производство", "", "Кондитерское производство"),
        ("Домашние кондитеры", "", "Домашние кондитеры"),
        ("Хлебопекарное производство", "", "Хлебопекарное производство"),
        ("Кондитерский цех", "", "Кондитерское производство"),
        ("Домашний кондитер", "", "Домашние кондитеры"),
        ("Торты на заказ, кондитер", "", "Домашние кондитеры"),
        ("Мини-пекарня", "", "Пекарни и кофейни"),
        # Деятельность важнее названия, название — только когда она ничего не говорит.
        ("Магазин", "ТОО Хлеб и мука", "Магазины и розница"),
        ("Автосервис", "Кафе Айна", "Рестораны и кафе"),
        ("", "Пекарня Колос", "Пекарни и кофейни"),
        ("", "ТОО Альфа", ""),
    ],
)
def test_segment_of_the_starter_list(db, activity, name, segment_name):
    assert segment(Client(activity=activity, name=name)) == segment_name


def test_every_industry_name_gives_its_own_segment(db):
    # Своя индустрия РОП: её имени нет среди её слов, а чужое слово в нём есть.
    Industry.objects.create(name="Кафе на колёсах", keywords="фудтрак, бургер")
    names = pricelists.industry_names()
    assert len(names) == 10 and names == sorted(names)
    rows = [{"id": name, "activity": name, "name": ""} for name in names]
    assert pricelists.client_segments(rows) == {name: name for name in names}
    Industry.objects.filter(name="Мясопереработка").update(archived_at="2026-01-01T00:00:00Z")
    assert "Мясопереработка" not in pricelists.industry_names()


# ---------- Карточки без города и деятельности ----------


def put(name, **fields):
    return Client.objects.create(name=name, name_key=name.lower(), **fields)


@pytest.fixture
def cards(staff):  # noqa: F811
    made = {
        "полная": put("полная", city="Алматы", activity="Кафе"),
        "без города": put("без города", activity="Кафе", last_contact_on="2026-12-01"),
        "без дела": put("без дела", city="Астана", last_contact_on="2026-12-20"),
        "пустая": put("пустая"),
        "отказ": put("отказ", status=Client.Status.REFUSED),
    }
    Contact.objects.create(client=made["пустая"], phone="+77010000001", is_primary=True)
    Deal.objects.create(client=made["без города"], funnel="new_client", stage="new",
                        stage_at=timezone.now(), owner=staff["manager"])  # fmt: skip
    return made


def names_of(client, **query):
    page = client.get(UNFILLED, query).json()
    return page["total"], [row["name"] for row in page["items"]]


def test_cards_to_fill_go_from_the_last_talk(client, staff, cards):  # noqa: F811
    login(client, staff["head"])
    assert names_of(client) == (3, ["без дела", "без города", "пустая"])
    assert names_of(client, limit=1, offset=1) == (3, ["без города"])
    page = client.get(UNFILLED).json()
    assert page["cities"] == ["Алматы", "Астана"]
    assert page["activities"] == pricelists.industry_names()
    assert page["items"][2]["contacts"][0]["phone"] == "+77010000001"
    post_json(client, f"{CLIENTS}/{cards['без дела'].pk}", {"activity": "Кафе"})
    assert names_of(client) == (2, ["без города", "пустая"])


def test_manager_fills_only_his_cards(client, staff, cards):  # noqa: F811
    login(client, staff["manager"])
    assert names_of(client) == (1, ["без города"])


def test_list_is_for_those_who_edit_cards(client, make_user, cards):
    login(client, make_user(email="market@example.kz", role=Role.MARKETER))
    assert client.get(UNFILLED).status_code == 403


def test_learned_word_needs_a_card_and_a_text(db):
    card = put("Проба")
    clients.learn_activity(card.pk, "")
    clients.learn_activity(card.pk + 1, "Кафе")
    card.refresh_from_db()
    assert card.activity == "" and not AuditLog.objects.filter(action="clients.updated").exists()
