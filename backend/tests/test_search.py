"""1 правило поиска по имени клиента для всех списков (T62, круг 55, D-215).

«пекарня багет» находила «Пекарня «Багет»» в «Клиентах», а в заказах, на складе
и в «Сообщениях» — нет: там поиск сверял текст знак в знак."""

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.agent.models import Run
from apps.catalog import service as catalog
from apps.catalog.models import Product
from apps.channels.models import Channel, Dialog, Message
from apps.clients import dedup
from apps.clients import service as clients
from apps.clients.models import Client, Contact
from apps.library import service as library
from apps.library.models import LibraryFile
from apps.orders.models import Order
from config.text import all_words

from .conftest import do_login, post_json

V1 = "/api/v1"
NAME = "ТОО «Пекарня-Кафе «Берёзка»"
# Так это имя набирают и вставляют люди.
FINDS = [
    NAME,
    "берёзка",
    "березка",
    "БЕРЕЗКА",
    'пекарня-кафе "Березка"',
    "кафе березка",
    "березка пекарня",
    "\u202aПекарня\u00a0Кафе  Берёзка\u202c\t",
    "тоо берез",
]
MISSES = ["березка кондитерская", "пекарня ромашка", "«»"]


@pytest.fixture
def owner(make_user):
    return make_user(email="owner@example.kz", role=Role.PLATFORM_OWNER)


@pytest.fixture
def base(client, owner):
    do_login(client, email=owner.email)
    shop, other = (
        Client.objects.create(name=name, name_key=clients.name_key(name))
        for name in (NAME, "Кондитерская «Сладкий дом»")
    )
    channel = Channel.objects.create(code="sales", title="Продажи", owner=owner)
    for number, person in enumerate((shop, other)):
        Order.objects.create(client=person, owner=owner, stage="reserve", stage_at=timezone.now())
        dialog = Dialog.objects.create(
            channel=channel, chat_id=f"7700000000{number}@s.whatsapp.net", client=person
        )
        said = Message.objects.create(
            dialog=dialog, text="Добрый день", direction="in", sent_at=timezone.now()
        )
        Run.objects.create(dialog=dialog, message=said, skill="sales", function="answer",
                           status=Run.Status.SHADOW)  # fmt: skip
    return shop


LISTS = ["/clients", "/orders/list", "/stock/orders", "/chat/dialogs", "/agent/runs"]


@pytest.mark.parametrize("path", LISTS)
def test_every_list_finds_the_client_the_same_way(client, base, path):
    def total(text):
        answer = client.get(f"{V1}{path}", {"q": text})
        assert answer.status_code == 200, answer.content
        body = answer.json()
        return body["counts"]["pick"] if "counts" in body and "total" not in body else body["total"]

    assert total("") == 2
    for text in FINDS:
        assert total(text) == 1, text
    for text in MISSES:
        assert total(text) == 0, text


def test_no_words_find_nobody(base):
    """Условие без слов не превращается в «все клиенты»."""
    assert Client.objects.filter(all_words("name", "  ")).count() == 0
    assert Client.objects.count() > 0


def test_pasted_fields_are_cleaned(client, base):
    """БИН с пробелами из Excel не принимался («слишком длинный»), а невидимый знак в имени
    прятал клиента от поиска."""
    card = {
        "name": "\u200bПроба\u00a0 вставки\ufeff",
        "bin": " 990 440\u00a0000 028 ",
        "email": "\u202aZakup@example.kz\u202c",
        "contacts": [{"phone": "\u202a8 (700) 000-11-22\u202c", "name": ""}],
    }
    answer = post_json(client, f"{V1}/clients", card)
    assert answer.status_code == 200, answer.content
    made = Client.objects.get(name="Проба вставки")
    assert (made.bin, made.email) == ("990440000028", "zakup@example.kz")
    assert Contact.objects.get(client=made).phone == "+77000001122"
    # Лишняя цифра и слово остаются ошибкой.
    for wrong in ("990 440 000 0281", "990 440 000", "БИН 990440000028"):
        answer = post_json(client, f"{V1}/clients", {"name": "Другая", "bin": wrong})
        assert (answer.status_code, answer.json()) == (422, {"error": "bad_bin"}), wrong
    assert not Client.objects.filter(name="Другая").exists()


# Казахские буквы (круг 58): на русской раскладке их нет, и «нан уйи» не находил «Нан үйі».
KAZAKH = "Пекарня «Нан үйі Ақ-Өзен»"


@pytest.mark.parametrize("path", LISTS)
@pytest.mark.parametrize("text", ["нан үйі", "НАН ҮЙІ", "нан уйи", "үйi ақ", "ак озен", "НАН УЙИ"])
def test_kazakh_name_is_found_by_russian_letters(client, base, path, text):
    base.name, base.name_key = KAZAKH, clients.name_key(KAZAKH)
    base.save()
    body = client.get(f"{V1}{path}", {"q": text}).json()
    assert (body["total"] if "total" in body else body["counts"]["pick"]) == 1


def test_russian_name_is_found_by_kazakh_letters_and_city_and_contact_too(client, base):
    base.city, base.contact_person = "Қарағанды", "Әсел 100%_точно"
    base.save()
    total = lambda q: client.get(f"{V1}/clients", {"q": q}).json()["total"]  # noqa: E731
    for text in ("пекарңя", "караганды", "асел", "ӘСЕЛ", "100%_"):
        assert total(text) == 1, text
    for text in ("асел_", "100_%", "караг%ы", "караганда"):  # знаки шаблона — просто знаки
        assert total(text) == 0, text


# Круг 59: то же правило у товаров, файлов и поиска похожих клиентов.
def goods(name, code):
    key, now = catalog.name_key(name), timezone.now()
    return Product.objects.create(
        onec_ref=f"ref-{code}", code=code, name=name, name_key=key, synced_at=now
    )


@pytest.mark.parametrize("text", ["қант", "кант", "КАНТ 25", "мөлдiр кант", "молдир"])
def test_product_is_found_by_russian_letters(db, text):
    sugar = goods("Қант мөлдір (25кг)", "П-1")
    goods("Мука высший сорт (50кг)", "П-2")
    assert [row.pk for row in catalog.search_products(text)[0]] == [sugar.pk]


def test_words_of_a_client_find_the_product_by_russian_letters(db):
    sugar = goods("Глазурь қантты (5кг)", "П-1")
    goods("Мука высший сорт (50кг)", "П-2")
    assert catalog.match_ids("глазури кантты?") == ([sugar.pk], True)


@pytest.mark.parametrize("field", ["title", "name", "note", "text"])
def test_file_is_found_whatever_letters_are_typed(db, field):
    fields = {"title": "Прайс", "name": "a.pdf", "digest": "1", "path": "library/a.pdf", "size": 1}
    wanted = LibraryFile.objects.create(**{**fields, field: "Мёд және Қант_1"})
    LibraryFile.objects.create(**{**fields, "title": "Сертификат", "digest": "2"})
    for text in ("мед", "МЁД", "кант", "қант жане", "кант_1"):
        assert [row.pk for row in library.search(text)[0]] == [wanted.pk], text
    for text in ("мёд соль", "кант%1"):
        assert library.search(text)[1] == 0, text


def test_file_text_answers_the_question_in_other_letters(db):
    LibraryFile.objects.create(
        title="Условия", name="a.pdf", digest="1", path="library/a.pdf", size=1, text_state="ok",
        text="Доставка по городу\nМёд храните при 20 градусах",
    )  # fmt: skip
    found = library.excerpts("как хранить мед?")
    assert len(found) == 1 and "Мёд храните" in found[0]["excerpt"]


def pair_of(first, second, city=("Алматы", "Алматы")):
    made = [
        Client.objects.create(name=name, name_key=clients.name_key(name), city=place)
        for name, place in zip((first, second), city, strict=True)
    ]
    dedup.scan()
    rows, total = dedup.list_pairs(limit=10, offset=0)
    assert Client.objects.filter(pk__in=[row.pk for row in made]).count() == 2  # решает человек
    return total


def test_the_same_kazakh_name_becomes_a_question(db):
    assert pair_of("Нан үйі", "ТОО «Нан уйи»") == 1


def test_the_same_city_in_other_letters_is_the_same_city(db):
    assert pair_of("Достық нан", "Достык нан", ("Қостанай", "Костанай")) == 1


def test_other_names_and_cities_are_not_a_question(db):
    assert pair_of("Нан үйі", "Нан уйи", ("Алматы", "Астана")) == 0
    assert pair_of("Береке нан", "Сладкий дом") == 0


def test_found_company_is_known_by_russian_letters(db):
    name = "Нан үйі"
    made = Client.objects.create(name=name, name_key=clients.name_key(name), city="Қостанай")
    known = lambda key, city: clients.known_client([], key=clients.name_key(key), city=city)  # noqa: E731
    assert known("Нан уйи", "костанай") == made
    for key, city in (("Нан", "костанай"), ("Нан уйи", "стан"), ("Нан уйи", "")):
        assert known(key, city) is None, (key, city)
