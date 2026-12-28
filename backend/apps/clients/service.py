"""Клиенты: поиск, карточка и загрузка из файла. Другие модули зовут только этот файл."""

from datetime import date, timedelta

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Case, Exists, F, OuterRef, Q, When
from django.utils import timezone

from apps.accounts import service as accounts
from apps.accounts.permissions import has_action
from apps.audit.service import marked, named, record
from apps.jobs import service as jobs
from config.clock import read_day
from config.edits import merged
from config.errors import ApiProblem
from config.text import (
    all_words,
    alphabet,
    ascii_digits,
    either,
    fold,
    number_text,
    one_line,
    phone_like,
)

from . import dedup, importer
from .models import (
    Client,
    ClientAlias,
    ClientPair,
    Contact,
    ImportBatch,
    ImportRow,
    MergeRecord,
)

# Чем журнал действий называет записи модуля (D-238).
named(Client, "name", seen="clients")
named(ClientPair, "low__name", "high__name", seen="clients")
named(MergeRecord, "kept__name", seen="clients")
named(ImportBatch, "file_name", seen="clients")

MAX_FILE_BYTES = 10 * 1024 * 1024
# Отметка в журнале: менеджера в карточке заменил или убрал не руководитель (D-204).
REPLACED = "manager_replaced"
SAMPLE_ROWS = 50
# Поля клиента, которые загрузка заполняет из строки: поле клиента -> поле строки.
PLAIN_FIELDS = {
    "city": "city",
    "activity": "activity",
    "status": "status",
    "status_text": "status_text",
    "contact_person": "contact",
    "bin": "bin",
    "address": "address",
    "email": "email",
    "site": "site",
    "manager_name": "manager",
    "next_step": "next_step",
    "task_status": "task_status",
}
LABELS = {
    "city": "город",
    "activity": "деятельность",
    "status_text": "статус",
    "contact_person": "контакт",
    "bin": "БИН",
    "address": "адрес",
    "email": "почта",
    "site": "сайт",
    "manager_name": "менеджер",
    "next_step": "задача",
    "task_status": "статус задачи",
}


# --- Чтение -----------------------------------------------------------------


def crm_managers(rows) -> dict[int, int]:
    """Менеджер клиента по работе в CRM (T62): клиент → сотрудник.

    Это менеджер последнего заказа, а без заказов — последней сделки."""
    # Сделки и заказы зовут клиентов: импорт при вызове.
    from apps.deals import service as deals
    from apps.orders import service as orders

    ids = [client.pk for client in rows]
    return {**deals.client_owners(ids), **orders.client_owners(ids)}


def _same_person(text: str, names: dict[int, str]) -> int | None:
    """Сотрудник с таким именем: «Тимур» и «Тимур Ахметов» — 1 человек. Подходит не 1 — никто.
    Казахские буквы в файлах набирают русскими: «Асем» — это «Әсем»."""

    def parts(value: str) -> set[str]:
        return set(fold(importer.clean(value)).split())

    words = parts(text)
    same = [pk for pk, name in names.items() if words and words <= parts(name)]
    return same[0] if len(same) == 1 else None


def led_by(client: Client, person) -> bool:
    """Это клиент этого человека: его имя в карточке (T63). Поле пустое — с клиентом работал
    только он. «Чей последний заказ» мало: менеджер завёл бы черновик и отдал чужого клиента.
    Клиент сменил менеджера или его ведут на время отпуска — случай спорный, решает РОП."""
    # Эти модули зовут клиентов: импорт при вызове.
    from apps.deals import service as deals
    from apps.demand import service as demand
    from apps.samples import service as samples

    if client.manager_name:
        return _same_person(client.manager_name, accounts.person_names()) == person.pk
    ids = [client.pk]
    handed = deals.handed_clients(ids).get(client.pk)
    if handed and handed[0] != person.pk:
        return False
    others = (*demand.client_people(ids), *samples.client_people(ids))
    return card_managers([client])[client.pk] | {who for _, who in others} == {person.pk}


def lock_client(client_id: int) -> Client:
    """Карточка под замком: право на неё проверяют по той же строке, которую меняют."""
    client = Client.objects.select_for_update().filter(pk=client_id).first()
    return client or get_client(client_id)  # слитая карточка: свой ответ


def set_manager(client: Client, name: str, *, actor) -> dict:
    """Новый менеджер карточки: клиента передали (T63). Карточка уже под замком, право проверил
    deals.hand_client. Отметка для журнала: слияние после передачи не от РОП решает РОП (D-204)."""
    client.manager_name = name
    client.save(update_fields=["manager_name", "updated_at"])
    return {} if has_action(actor, "clients.merge") else {REPLACED: True}


def managed_ids(owner: int | None) -> list[int]:
    """Клиенты 1 менеджера — так, как менеджер стоит в списке: имя в карточке, а пустое поле —
    по работе в CRM. None — менеджера нет ни там, ни там (T62, круг 77)."""
    rows = list(Client.objects.only("pk", "manager_name"))
    empty = [client for client in rows if not client.manager_name]
    working = crm_managers(empty)
    if owner is None:
        return [client.pk for client in empty if client.pk not in working]
    names = accounts.person_names()
    texts = {client.manager_name for client in rows if client.manager_name}
    mine = {text for text in texts if _same_person(text, names) == owner}
    return [client.pk for client in rows
            if client.manager_name in mine or working.get(client.pk) == owner]  # fmt: skip


def card_managers(rows) -> dict[int, set]:
    """Все менеджеры карточки: кто вёл её сделки и заказы и кто записан в поле (T62, D-204).

    Имя в поле пишут по-разному: «Тимур» и «Тимур Ахметов» — 1 человек. Имя подходит ровно
    1 сотруднику — это он, иначе имя считаем отдельным человеком. Прежний менеджер, которого
    заменил не руководитель, тоже идёт в счёт: поле правит и менеджер."""
    from apps.deals import service as deals
    from apps.orders import service as orders

    ids = [client.pk for client in rows]
    found: dict[int, set] = {pk: set() for pk in ids}
    for client, person in (*deals.client_people(ids), *orders.client_people(ids)):
        found[client].add(person)
    names = accounts.person_names()
    people = {text: _same_person(text, names) for text in {row.manager_name for row in rows}}
    for client in rows:
        text = importer.clean(client.manager_name)
        if text:
            found[client.pk].add(people[client.manager_name] or text)
    for pk in replaced_managers(ids):
        found[pk].add(f"прежний менеджер карточки {pk}")
    # Свой менеджер в отпуске: замещающий не сливает его клиента и не отдаёт (T63). Имён 2: запрет
    # действует, даже если другой работы у обеих карточек нет.
    for pk in deals.lent_clients(ids):
        found[pk] |= {f"менеджер карточки {pk} в отпуске", f"замещающий карточки {pk}"}
    return found


def replaced_managers(ids) -> set[int]:
    """Карточки, где менеджера заменил или убрал не руководитель. Отметка переходит в карточку,
    которая осталась после слияния: иначе слияние с пустой карточкой стирало бы след."""
    return marked(("clients.updated", "clients.merged", "clients.handed"), Client, ids, REPLACED)


def named(text: str, path: str = "") -> Q:
    """Условие «клиента зовут так» для всех поисков (D-215). path — путь к клиенту, «client__».

    Кавычки, знаки, «ё», «ТОО» и порядок слов не важны: «багет пекарня» находит «Пекарня «Багет»».
    Казахские буквы можно набрать русскими: «нан уйи» находит «Нан үйі» (config.text.Folded).
    """
    exact = Q(**{f"{path}name__icontains": text})
    key = importer.name_key(text)
    return exact | all_words(f"{path}name_key", key) if key else exact


# Короче — это номер заказа, а не телефон.
PHONE_SEARCH = 7


def with_phone(text: str):
    """Клиенты с таким телефоном для поиска в других разделах. Текст — не телефон: None."""
    match = phone_like("phone", text, PHONE_SEARCH)
    return None if match is None else Contact.objects.filter(match).values("client")


def signed(text: str) -> Exists:
    """Условие для строк с client и phone: у телефона в карточке клиента такая подпись."""
    mine = Contact.objects.filter(client=OuterRef("client"), phone=OuterRef("phone"))
    return Exists(mine.filter(all_words("name", text)))


# Подбор клиента в заказе и прайсе: первые строки. То же число — PICK в web/src/hooks.ts.
PICK_ROWS = 8


def _like(text: str) -> Q:
    """Клиент по названию, людям карточки, городу и менеджеру."""
    found = named(text) | all_words("contact_person", text) | Q(city__folded=text)
    found |= Q(city=city_name(text) or None)
    # «Это Айна, директор»: подпись стоит у телефона, а не в карточке (T62, круг 100).
    return found | all_words("manager_name", text) | all_words("contacts__name", text)


def search_clients(
    query: str = "",
    *,
    city: str = "",
    status: str | None = None,
    leads=None,
    only_leads: bool | None = None,
    only_ids=None,
    last_ids=(),
    order: tuple[str, ...] = (),
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Client], int]:
    """Клиенты по названию, людям карточки, городу, менеджеру, БИН, телефону или почте. Отдаёт
    страницу и общее число.

    leads — подзапрос id лидов (модуль сделок). only_leads: True — только лиды, False — без лидов.
    only_ids — список из этих клиентов. order — порядок до названия: худший ритм первым.
    last_ids — эти клиенты стоят в конце: с ними уже договорились.
    """
    rows = Client.objects.all()
    if only_leads is not None:
        rows = rows.filter(id__in=leads) if only_leads else rows.exclude(id__in=leads)
    if only_ids is not None:
        rows = rows.filter(id__in=only_ids)
    if city:
        rows = rows.filter(city=city)
    if status is not None:
        rows = rows.filter(status=status)
    text = one_line(query)
    if text:
        digits = ascii_digits(text)
        condition = either(text, _like)
        if "@" in text:
            condition |= Q(email__icontains=text)
        phone = phone_like("contacts__phone", text)
        if phone is not None:
            condition |= phone | Q(bin__startswith=digits)
        rows = rows.filter(condition).distinct()
    total = rows.count()
    # Названия с буквы идут первыми. Названия из цифр и знаков идут в конце списка.
    later = [Case(When(id__in=list(last_ids), then=1), default=0)] if last_ids else []
    ordered = rows.annotate(
        no_letter=Case(When(name_key__regex=r"^[a-zа-яәғқңөұүһі]", then=0), default=1)
    ).order_by(*later, *order, "no_letter", "name_key", "id")
    page = list(ordered.prefetch_related("contacts")[offset : offset + limit])
    return page, total


def pick(query: str) -> list[dict]:
    """Строки подбора клиента в окне: номер, название, город."""
    rows, _ = search_clients(query, limit=PICK_ROWS)
    return [{"id": row.pk, "name": row.name, "city": row.city} for row in rows]


def cities() -> list[str]:
    """Города клиентов для фильтра списка."""
    names = Client.objects.exclude(city="").values_list("city", flat=True)
    return sorted(set(names), key=alphabet)


def names(ids) -> dict[int, str]:
    """Клиент → имя: другому модулю для строк экрана дня."""
    return dict(Client.objects.filter(pk__in=set(ids)).values_list("pk", "name"))


def get_client(client_id: int) -> Client:
    client = Client.objects.prefetch_related("contacts").filter(id=client_id).first()
    if client is None:
        # Окно с прежней карточкой открыто: «Запись не найдена» не говорила, что с клиентом (T62).
        if joined_to(client_id) != client_id:
            raise ApiProblem(409, "client_merged")
        raise ApiProblem(404, "not_found")
    return client


def joined_to(client_id: int) -> int:
    """Карточка, в которую слили клиента client_id. Не слит — тот же номер.

    1 карточку сливают дальше: запись о прежнем слиянии идёт за ней, цепочки нет."""
    if Client.objects.filter(pk=client_id).exists():
        return client_id
    entry = MergeRecord.objects.filter(absorbed_id=client_id, undone_at=None).first()
    return entry.kept_id if entry else client_id


def current_ids(client_ids) -> set[int]:
    """Номера карточек сейчас: слитую заменяет та, что осталась. Отмена слияния вернёт прежнюю."""
    rows = MergeRecord.objects.filter(absorbed_id__in=list(client_ids), undone_at=None)
    joined = dict(rows.values_list("absorbed_id", "kept_id"))
    return {joined.get(pk, pk) for pk in client_ids}


def mobile_contact(client_id: int, contact_id: int | None = None) -> tuple[Client, Contact]:
    """Мобильный телефон клиента для сообщения: названный контакт или первый в карточке."""
    client = get_client(client_id)
    contacts = list(client.contacts.all())
    if contact_id is not None:
        contacts = [contact for contact in contacts if contact.pk == contact_id]
        if not contacts:
            raise ApiProblem(404, "not_found")
    mobile = [contact for contact in contacts if contact.kind == Contact.Kind.MOBILE]
    if not mobile:
        raise ApiProblem(422, "no_mobile_phone")
    return client, mobile[0]


def on_card(**extra) -> Exists:
    """Телефон записи (`phone`) стоит в карточке её клиента (`client_id`). Человек ушёл, его телефон
    убрали из карточки — CRM сама ему больше не пишет (T62)."""
    return Exists(
        Contact.objects.filter(client_id=OuterRef("client_id"), phone=OuterRef("phone"), **extra)
    )


def recipients(client_id: int) -> list[Contact]:
    """Кому можно написать: мобильные телефоны карточки, основной — первый."""
    rows = get_client(client_id).contacts.all()
    return [contact for contact in rows if contact.kind == Contact.Kind.MOBILE]


def mobile_number(text: str) -> str:
    """Мобильный номер из текста человека: «8 701 000 00 01» → «+77010000001». Иначе bad_phone."""
    raw = importer.open_whatsapp(str(text or "")).strip()
    digits = ascii_digits(raw)
    found = importer.phone_from_digits(digits, raw.startswith("+"), "")
    if found is None or found[1] != "mobile":
        raise ApiProblem(422, "bad_phone")
    return found[0]


def phone_of(text: str, city: str = "") -> str:
    """Телефон из текста в виде «+7…» (мобильный или городской). Нет 1 номера — пусто."""
    found = importer.extract(" ".join(str(text or "").split()), city)
    return found.phones[0]["number"] if len(found.phones) == 1 and not found.loose else ""


def name_key(name: str) -> str:
    """Ключ названия для поиска дублей: без формы собственности, знаков и регистра."""
    return importer.name_key(str(name or ""))


def known_client(phones, email: str = "", key: str = "", city: str = "") -> Client | None:
    """Клиент базы с этим телефоном, почтой или названием в этом городе (S78: дубли с базой)."""
    numbers = [number for number in phones if number]
    if numbers:
        found = Contact.objects.filter(phone__in=numbers).select_related("client").first()
        if found is not None:
            return found.client
    if email:
        found = Client.objects.filter(email=email.lower()).first()
        if found is not None:
            return found
    if key and (place := city_name(city)):
        rows = Client.objects.filter(name_key__folded=key).order_by("id")
        same = (fold(key), fold(place))
        return next(
            (row for row in rows if (fold(row.name_key), fold(city_name(row.city))) == same), None
        )
    return None


# --- Карточка: создание и правка ------------------------------------------------


def find_by_phone(text: str, city: str = "") -> Client | None:
    """Клиент с этим телефоном. Номер приходит в любом виде. Плохой номер — ошибка."""
    found = importer.extract(" ".join(text.split()), city)
    if len(found.phones) != 1 or found.loose:
        raise ApiProblem(422, "bad_phone")
    contact = (
        Contact.objects.filter(phone=found.phones[0]["number"])
        .select_related("client")
        .order_by("client_id")
        .first()
    )
    return contact.client if contact else None


def find_by_email(address: str) -> Client | None:
    """Клиент с этой почтой (S25): письмо в ящик компании находит карточку."""
    address = " ".join(str(address or "").split()).lower()
    return Client.objects.filter(email=address).order_by("id").first() if address else None


# Поля, которые человек правит руками. Статус задачи и статус из файла приходят из Excel.
EDITABLE = (
    "name", "city", "activity", "status", "contact_person", "bin", "address", "email", "site",
    "note", "manager_name", "next_contact_on", "next_step",
)  # fmt: skip
# Правка этих полей меняет список похожих клиентов.
KEY_FIELDS = {"name", "city", "contact_person", "bin", "email"}


def _clean_card(data: dict) -> dict:
    """Проверяет поля карточки и приводит их к виду базы. Чужие ключи отбрасывает."""
    clean = {}
    for name in EDITABLE:
        if name not in data:
            continue
        value = data[name]
        if name == "next_contact_on":
            clean[name] = read_day(value) if value else None
            continue
        text = str(value or "")
        text = text.strip() if name == "note" else one_line(text)
        if name == "bin":
            text = text.replace(" ", "")  # «990 440 000 028» из Excel и договора
        limit = Client._meta.get_field(name).max_length
        if limit and len(text) > limit:
            # Лишняя цифра в БИН — это неверный БИН, а не «слишком длинный текст».
            raise ApiProblem(422, "bad_bin" if name == "bin" else "too_long")
        clean[name] = text
    if "name" in clean and not importer.name_key(clean["name"]):
        raise ApiProblem(422, "name_required")
    if clean.get("status") and clean["status"] not in Client.Status.values:
        raise ApiProblem(422, "bad_status")
    if clean.get("bin"):
        bin_digits = number_text(clean["bin"], 12)
        if bin_digits is None or len(bin_digits) != 12:
            raise ApiProblem(422, "bad_bin")
        clean["bin"] = bin_digits
    if clean.get("email"):
        clean["email"] = clean["email"].lower()
        try:
            validate_email(clean["email"])
        except ValidationError:
            raise ApiProblem(422, "bad_email") from None
    if "city" in clean:
        clean["city"] = importer.normalize_city(clean["city"])
    return clean


def _clean_phones(items: list[dict], city: str) -> list[dict]:
    """Телефоны формы: номер в виде +7…, вид и подпись. Плохой номер — ошибка."""
    phones, seen = [], set()
    for item in items:
        text = " ".join(str(item.get("phone") or "").split())
        if not text:
            continue
        found = importer.extract(text, city)
        if len(found.phones) != 1 or found.loose:
            raise ApiProblem(422, "bad_phone")
        number = found.phones[0]["number"]
        if number in seen:
            continue
        seen.add(number)
        label = " ".join(str(item.get("name") or "").split())[:120]
        phones.append({"phone": number, "kind": found.phones[0]["kind"], "name": label})
    return phones


def _check_free(clean: dict, phones: list[dict] | None, own_id: int | None):
    """Телефон и БИН принадлежат 1 клиенту. Второй клиент с ними — ошибка, а не дубль."""
    others = Client.objects.exclude(pk=own_id) if own_id else Client.objects.all()
    if clean.get("bin") and others.filter(bin=clean["bin"]).exists():
        raise ApiProblem(409, "bin_taken")
    numbers = [item["phone"] for item in phones or []]
    taken = Contact.objects.filter(phone__in=numbers)
    if own_id:
        taken = taken.exclude(client_id=own_id)
    if taken.exists():
        raise ApiProblem(409, "phone_taken")


def _follow(client: Client, phones: list[str]) -> None:
    """Телефон встал в карточку: переписка с этим человеком теперь принадлежит ей."""
    from apps.channels import service as channels  # каналы зовут клиентов: импорт при вызове

    channels.follow_phones(client.pk, phones)


def _after_change(client_id: int, *, actor, request) -> Client:
    """Новый поиск похожих клиентов. Поиск мог слить карточку: тогда отдаём ту, что осталась."""
    dedup.scan(actor=actor, request=request)
    return get_client(joined_to(client_id))


def create_client(data: dict, *, actor, request=None) -> Client:
    clean = _clean_card(data)
    if "name" not in clean:
        raise ApiProblem(422, "name_required")
    phones = _clean_phones(data.get("contacts") or [], clean.get("city", ""))
    with transaction.atomic():
        _check_free(clean, phones, None)
        client = Client.objects.create(**clean, name_key=importer.name_key(clean["name"]))
        for index, item in enumerate(phones):
            Contact.objects.create(client=client, is_primary=index == 0, **item)
        _follow(client, [item["phone"] for item in phones])
    record(
        "clients.created",
        actor=actor,
        request=request,
        obj=client,
        data={"name": client.name, "city": client.city, "phones": len(phones)},
    )
    return _after_change(client.pk, actor=actor, request=request)


def _join_phones(client: Client, phones: list[dict], was: list[dict] | None) -> list[dict]:
    """Телефоны после правки формы. Коллега или слияние карточек добавили телефон, пока форма
    была открыта: он остаётся, как и чужая подпись и выбор основного (D-351)."""
    if was is None:
        return phones
    have = {contact.phone: contact for contact in client.contacts.all()}
    mine = {item["phone"]: item for item in phones}
    seen = {item["phone"]: item["name"] for item in was}
    keep = merged(have, mine, seen)
    main = next((phone for phone, contact in have.items() if contact.is_primary), None)
    # Первый телефон в форме тот же, что при открытии (или его не было): основной не меняли.
    if main in keep and (not was or keep[0] == was[0]["phone"]):
        keep.sort(key=lambda phone: phone != main)
    found = []
    for phone in keep:
        contact, item = have.get(phone), mine.get(phone)
        if contact and (item is None or item["name"] == seen.get(phone)):
            item = {"phone": phone, "kind": contact.kind, "name": contact.name}
        found.append(item)
    return found


def update_client(client_id: int, data: dict, *, actor, request=None) -> Client:
    """Правка карточки. В запросе только те поля, которые человек меняет."""
    clean = _clean_card(data)
    with transaction.atomic():
        client = Client.objects.select_for_update().filter(pk=client_id).first()
        if client is None:
            get_client(client_id)  # слитая карточка: свой ответ
            raise ApiProblem(404, "not_found")
        phones = None
        if data.get("contacts") is not None:
            city = clean.get("city", client.city)
            was = data.get("contacts_was")
            phones = _join_phones(client, _clean_phones(data["contacts"], city),
                                  None if was is None else _clean_phones(was, city))  # fmt: skip
        _check_free(clean, phones, client.pk)
        changed = [name for name, value in clean.items() if getattr(client, name) != value]
        if "manager_name" in changed and actor and not has_action(actor, "clients.manager"):
            raise ApiProblem(403, "manager_locked")
        replaced = "manager_name" in changed and bool(client.manager_name)
        for name in changed:
            setattr(client, name, clean[name])
        if "name" in changed:
            client.name_key = importer.name_key(client.name)
        if changed:
            client.save()
        added = removed = relabeled = 0
        if phones is not None:
            have = {contact.phone: contact for contact in client.contacts.all()}
            wanted = [item["phone"] for item in phones]
            removed = len(have.keys() - set(wanted))
            client.contacts.exclude(phone__in=wanted).delete()
            for index, item in enumerate(phones):
                contact = have.get(item["phone"])
                if contact is None:
                    Contact.objects.create(client=client, is_primary=index == 0, **item)
                    added += 1
                elif (contact.name, contact.is_primary) != (item["name"], index == 0):
                    contact.name, contact.is_primary = item["name"], index == 0
                    contact.save(update_fields=["name", "is_primary"])
                    relabeled += 1
            _follow(client, [phone for phone in wanted if phone not in have])
        if not (changed or added or removed or relabeled):
            return get_client(client_id)
        # Журнал хранит имена полей, а не значения: в полях стоят имена и телефоны людей.
        # Запись идёт вместе с правкой: по отметке о замене менеджера работает запрет (D-204).
        mark = {REPLACED: True} if replaced and not has_action(actor, "clients.merge") else {}
        record(
            "clients.updated",
            actor=actor,
            request=request,
            obj=client,
            data={"fields": changed, "phones_added": added, "phones_removed": removed, **mark},
        )
    if KEY_FIELDS & set(changed) or added or removed:
        return _after_change(client_id, actor=actor, request=request)
    return get_client(client_id)


def learn_activity(client_id: int, text: str, *, was: str = "", actor=None, request=None) -> None:
    """Чем занимается клиент: ответ из сделки встаёт в карточку, и клиент попадает в сегмент (T62).

    Меняем пустое поле и прежний ответ was. Другое слово в карточке написал человек: оно остаётся.
    """
    if not text:
        return
    with transaction.atomic():
        card = Client.objects.select_for_update().filter(pk=client_id).first()
        if card is None or card.activity not in ("", was):
            return
        card.activity = text
        card.save(update_fields=["activity", "updated_at"])
        record("clients.updated", actor=actor, request=request, obj=card,
               data={"fields": ["activity"], "phones_added": 0, "phones_removed": 0})  # fmt: skip


def unfilled(owner: int | None, *, limit: int, offset: int) -> tuple[list[Client], int]:
    """Карточки без города или деятельности: без них клиента нет ни в сегменте, ни в регионе (T62).

    owner — только клиенты этого менеджера, None — все. Кто отказался, тех не заполняем.
    Первым стоит тот, с кем говорили недавно: его помнят."""
    rows = Client.objects.filter(Q(city="") | Q(activity="")).exclude(status=Client.Status.REFUSED)
    if owner is not None:
        rows = rows.filter(pk__in=managed_ids(owner))
    page = rows.prefetch_related("contacts").order_by(
        F("last_contact_on").desc(nulls_last=True), "-pk"
    )
    return list(page[offset : offset + limit]), rows.count()


def append_note(client_id: int, line: str, *, actor, request=None) -> Client:
    """Добавляет строку в конец заметки клиента. Например, сообщение из переписки (S29)."""
    line = str(line or "").strip()
    if not line:
        raise ApiProblem(422, "text_required")
    with transaction.atomic():
        client = Client.objects.select_for_update().filter(pk=client_id).first()
        if client is None:
            raise ApiProblem(404, "not_found")
        note = client.note.rstrip()
        client.note = f"{note}\n{line}" if note else line
        client.save(update_fields=["note", "updated_at"])
    # Журнал хранит имя поля, а не текст: в заметке имена и телефоны людей.
    record("clients.updated", actor=actor, request=request, obj=client,
           data={"fields": ["note"], "phones_added": 0, "phones_removed": 0})  # fmt: skip
    return client


# --- Загрузка из файла ---------------------------------------------------------


def start_import(*, data: bytes, file_name: str, user, request=None) -> ImportBatch:
    """Шаг 1: читает листы файла, находит заголовок и колонки, готовит проверку."""
    if len(data) > MAX_FILE_BYTES:
        raise ApiProblem(413, "file_too_large")
    try:
        table = importer.build_table(importer.read_book(data, file_name))
    except importer.TableError as problem:
        raise ApiProblem(422, problem.code) from problem
    if not table.rows:
        raise ApiProblem(422, "empty_file")
    with transaction.atomic():
        batch = ImportBatch.objects.create(
            file_name=file_name[:255],
            sheets=table.sheets,
            columns=table.columns,
            mapping=table.mapping,
            # Листы названы городами: город строки берём из имени листа.
            options={
                "city_from_sheet": any(importer.city_from_sheet(s["name"]) for s in table.sheets)
            },
            uploaded_by=user,
        )
        ImportRow.objects.bulk_create(
            [
                ImportRow(batch=batch, position=place, sheet=sheet[:120], number=number, raw=cells)
                for place, (sheet, number, cells) in enumerate(table.rows)
            ],
            batch_size=1000,
        )
        _replan(batch)
    record(
        "clients.import_started",
        actor=user,
        request=request,
        obj=batch,
        data={"file": batch.file_name, "rows": len(table.rows)},
    )
    return batch


def get_import(batch_id: int, user) -> ImportBatch:
    """Загрузку видит тот, кто её начал, и владелец платформы."""
    batch = ImportBatch.objects.filter(id=batch_id).first()
    if batch is None or not (batch.uploaded_by_id == user.id or user.role == "platform_owner"):
        raise ApiProblem(404, "not_found")
    return batch


def set_mapping(
    batch: ImportBatch, mapping: dict, city_from_sheet: bool | None = None
) -> ImportBatch:
    """Шаг 2: человек поправил колонки. Система считает проверку заново."""
    clean: dict[str, int | None] = dict.fromkeys(importer.FIELDS)
    used = set()
    for name, index in mapping.items():
        if name not in clean:
            raise ApiProblem(422, "bad_mapping")
        if index is not None:
            if not isinstance(index, int) or not 0 <= index < len(batch.columns) or index in used:
                raise ApiProblem(422, "bad_mapping")
            used.add(index)
        clean[name] = index
    if clean["name"] is None and clean["phone"] is None:
        raise ApiProblem(422, "bad_mapping")
    with transaction.atomic():
        batch = _lock_open(batch)
        batch.mapping = clean
        if city_from_sheet is not None:
            batch.options = {**batch.options, "city_from_sheet": city_from_sheet}
        _replan(batch)
    return batch


def commit_import(batch: ImportBatch, *, user, request=None) -> ImportBatch:
    """Шаг 3: создаёт и дополняет клиентов. Вся загрузка — 1 транзакция."""
    with transaction.atomic():
        batch = _lock_open(batch)
        if batch.mapping.get("name") is None and batch.mapping.get("phone") is None:
            raise ApiProblem(422, "bad_mapping")
        # Между проверкой и загрузкой база могла измениться: считаем план заново.
        rows = _replan(batch)
        created, skipped = 0, 0
        existing: dict[int, bool] = {}  # id клиента базы -> изменился ли он
        by_place: dict[int, Client] = {}
        for row in rows:
            if row.action == "skip":
                skipped += 1
                continue
            parsed = row.parsed
            phones = [p for p in parsed["phones"] if p["number"] not in parsed["conflicts"]]
            if row.action == "new":
                client = Client(
                    name=parsed["name"],
                    name_key=parsed["key"],
                    note=parsed["note"],
                    source_key=parsed["print"],
                    last_contact_on=_date(parsed["last_contact"]),
                    next_contact_on=_date(parsed["next_contact"]),
                    **{name: parsed[source] for name, source in PLAIN_FIELDS.items()},
                )
                client.save()
                _add_contacts(client, phones)
                created += 1
            else:
                if row.action == "merge_file":
                    client = by_place[int(row.target)]
                else:
                    client = Client.objects.select_for_update().get(id=int(row.target))
                changed = _merge(client, parsed, phones, where=str(row))
                if row.action == "merge_existing" or client.id in existing:
                    existing[client.id] = existing.get(client.id, False) or changed
            by_place[row.position] = client
            row.client = client
        ImportRow.objects.bulk_update(rows, ["client"], batch_size=1000)
        # Итог считает клиентов, а не строки: 2 строки 1 клиента дают 1 клиента.
        result = {
            "created": created,
            "updated": sum(existing.values()),
            "unchanged": len(existing) - sum(existing.values()),
            "skipped": skipped,
        }
        batch.stats = {**batch.stats, "result": result}
        batch.status = ImportBatch.Status.COMMITTED
        batch.committed_at = timezone.now()
        batch.save()
    record(
        "clients.import_committed",
        actor=user,
        request=request,
        obj=batch,
        data={"file": batch.file_name, **result},
    )
    # После загрузки система ищет похожих клиентов и ставит вопросы руководителю.
    found = dedup.scan(actor=user, request=request)
    batch.stats["result"] |= {"merged": found["merged"], "pairs": found["new_questions"]}
    batch.save(update_fields=["stats"])
    return batch


def import_rows(batch: ImportBatch, *, only_problems=False, limit=SAMPLE_ROWS, offset=0):
    rows = batch.rows.all()
    if only_problems:
        rows = rows.exclude(problems=[])
    return list(rows[offset : offset + limit])


# --- Внутренние функции ---------------------------------------------------------


def _date(text: str) -> date | None:
    return date.fromisoformat(text) if text else None


def _lock_open(batch: ImportBatch) -> ImportBatch:
    """Берёт загрузку под замок. Закрытую загрузку и загрузку без строк менять нельзя."""
    batch = ImportBatch.objects.select_for_update().get(id=batch.id)
    if batch.status != ImportBatch.Status.PREVIEW or batch.rows_pruned_at is not None:
        raise ApiProblem(409, "import_closed")
    return batch


IMPORT_ROWS_DAYS = 30


@jobs.handler("clients.prune_import_rows", every=24 * 3600)
def prune_import_rows(payload: dict | None = None) -> dict:
    """Строки загрузок старше 30 дней удаляются: в них копия файла с именами и телефонами.

    Загрузка остаётся: имя файла, листы, колонки и итоги. Клиенты и их отпечатки не меняются.
    Незавершённую загрузку после удаления строк закончить нельзя: файл загружают заново.
    """
    now = timezone.now()
    old = ImportBatch.objects.filter(
        created_at__lt=now - timedelta(days=IMPORT_ROWS_DAYS), rows_pruned_at=None
    )
    batches, rows = 0, 0
    for batch_id in old.values_list("id", flat=True):
        with transaction.atomic():
            batch = ImportBatch.objects.select_for_update().get(id=batch_id)
            if batch.rows_pruned_at is not None:
                continue  # другой процесс успел раньше
            rows += ImportRow.objects.filter(batch=batch).delete()[0]
            batch.rows_pruned_at = now
            batch.save(update_fields=["rows_pruned_at"])
            batches += 1
    if batches:
        record("clients.import_rows_pruned", data={"batches": batches, "rows": rows})
    return {"batches": batches, "rows": rows}


def _replan(batch: ImportBatch) -> list[ImportRow]:
    """Разбирает строки по колонкам, ищет дубли в файле и в базе, считает итоги проверки."""
    rows = list(batch.rows.all())
    from_sheet = batch.options.get("city_from_sheet", False)
    sheet_city = {
        sheet["name"]: importer.city_from_sheet(sheet["name"]) if from_sheet else ""
        for sheet in batch.sheets
    }
    parsed = [
        (row.position, importer.parse_row(row.raw, batch.mapping, sheet_city.get(row.sheet, "")))
        for row in rows
    ]
    phones = {number for _, item in parsed for number in item.numbers}
    bins = {item.bin for _, item in parsed if item.bin}
    prints = {item.print for _, item in parsed if item.print}
    keys = {fold(item.key) for _, item in parsed if item.key}
    # Сортировка от нового клиента к старому: в словаре остаётся самый старый клиент.
    by_phone = dict(
        Contact.objects.filter(phone__in=phones).order_by("-id").values_list("phone", "client_id")
    )
    by_bin = dict(Client.objects.filter(bin__in=bins).order_by("-id").values_list("bin", "id"))
    # Отпечаток слитой карточки ведёт к клиенту, в которого её слили.
    by_print = dict(
        ClientAlias.objects.filter(source_key__in=prints).values_list("source_key", "client_id")
    )
    by_print.update(
        Client.objects.filter(source_key__in=prints).order_by("-id").values_list("source_key", "id")
    )
    by_key = {
        (key, city): client_id
        for key, city, client_id in Client.objects.order_by("-id").values_list(
            "name_key", "city", "id"
        )
        if fold(key) in keys
    }
    steps = importer.plan(parsed, by_phone, by_bin, by_print, by_key)
    db_ids = {
        int(ref.split(":")[1])
        for step in steps.values()
        for ref in (f"db:{step.target}" if step.action == "merge_existing" else "", step.twin)
        if ref.startswith("db:")
    }
    db_names = dict(Client.objects.filter(id__in=db_ids).values_list("id", "name"))
    by_position = {row.position: row for row in rows}

    def describe(ref: str) -> str:
        """Понятное имя цели: название клиента базы или лист и строка файла."""
        kind, _, value = ref.partition(":")
        if kind == "db":
            return db_names.get(int(value), "")
        return str(by_position[int(value)]) if value else ""

    # Менеджер файла — сотрудник CRM: в карточку идёт полное имя. Не нашли — говорим до загрузки.
    names = {person["id"]: person["name"] for person in accounts.staff()}
    people = {text: _same_person(text, names) for text in {item.manager for _, item in parsed}}
    for _, item in parsed:
        if person := people[item.manager]:
            item.manager = names[person][:120]
        elif item.manager:
            item.problems.append("unknown_manager")

    stats = {"rows": len(rows), "new": 0, "merge_existing": 0, "merge_file": 0, "skip": 0}
    problems: dict[str, int] = {}
    for row, (_, item) in zip(rows, parsed, strict=True):
        step = steps[row.position]
        notes = list(item.problems)
        if step.conflicts:
            notes.append("phone_conflict")
        if step.twin:
            notes.append("possible_duplicate")
        target_ref = ""
        if step.action == "merge_existing":
            target_ref = f"db:{step.target}"
        elif step.action == "merge_file":
            target_ref = f"file:{step.target}"
        row.parsed = {
            **item.as_dict(),
            "conflicts": step.conflicts,
            "target_text": describe(target_ref or step.twin),
        }
        row.action, row.matched_by, row.target, row.problems = (
            step.action,
            step.matched_by,
            step.target,
            notes,
        )
        stats[step.action] += 1
        for code in notes:
            problems[code] = problems.get(code, 0) + 1
    ImportRow.objects.bulk_update(
        rows, ["parsed", "action", "matched_by", "target", "problems"], batch_size=1000
    )
    batch.stats = {
        **stats,
        "problems": problems,
        "phones": sum(len(item.phones) for _, item in parsed),
    }
    batch.save()
    return rows


def _add_contacts(client: Client, phones: list[dict]) -> bool:
    """Добавляет новые телефоны. Подпись пишет только в пустое поле."""
    changed = False
    known = {contact.phone: contact for contact in client.contacts.all()}
    fresh = [phone["number"] for phone in phones if phone["number"] not in known]
    for phone in phones:
        contact = known.get(phone["number"])
        if contact is None:
            known[phone["number"]] = Contact.objects.create(
                client=client,
                phone=phone["number"],
                kind=phone["kind"],
                name=phone["label"],
                is_primary=not known,
            )
            changed = True
        elif phone["label"] and not contact.name:
            contact.name = phone["label"]
            contact.save(update_fields=["name"])
            changed = True
    if fresh:
        _follow(client, fresh)
    return changed


def _merge(client: Client, parsed: dict, phones: list[dict], *, where: str) -> bool:
    """Дополняет клиента строкой файла. Заполненное поле система не меняет.

    Значение строки, которое не совпало с полем клиента, идёт в заметку: текст не теряется.
    """
    changed, extra = [], []
    if parsed["key"] != client.name_key:
        extra.append(f"название «{parsed['name']}»")
    for name, source in PLAIN_FIELDS.items():
        value, current = parsed[source], getattr(client, name)
        if not value or value == current:
            continue
        if not current:
            setattr(client, name, value)
            changed.append(name)
        elif name in LABELS and importer.clean(value) not in importer.clean(current):
            extra.append(f"{LABELS[name]} «{value}»")
    last, upcoming = _date(parsed["last_contact"]), _date(parsed["next_contact"])
    if last and (client.last_contact_on is None or last > client.last_contact_on):
        client.last_contact_on = last
        changed.append("last_contact_on")
    if upcoming and client.next_contact_on is None:
        client.next_contact_on = upcoming
        changed.append("next_contact_on")
    lines = [parsed["note"]] if parsed["note"] else []
    if extra:
        lines.append(f"Из файла ({where}): " + "; ".join(extra))
    for line in lines:
        if line not in client.note:
            client.note = (client.note + "\n" + line).strip()
            changed.append("note")
    if changed:
        client.save(update_fields=[*dict.fromkeys(changed), "updated_at"])
    return _add_contacts(client, phones) or bool(changed)


# ---------- Согласие на рассылку ----------


def set_consent(client_id: int, consent: bool, *, actor, request=None) -> Client:
    """Сотрудник записывает согласие клиента на рассылку или снимает его."""
    with transaction.atomic():
        client = Client.objects.select_for_update().filter(pk=client_id).first()
        if client is None:
            get_client(client_id)  # слитая карточка: свой ответ
            raise ApiProblem(404, "not_found")
        if client.mailing_consent == consent:
            return client
        client.mailing_consent = consent
        client.mailing_consent_at = timezone.now() if consent else None
        client.mailing_consent_by = actor if consent else None
        client.save(update_fields=["mailing_consent", "mailing_consent_at", "mailing_consent_by"])
    record("clients.consent_changed", actor=actor, request=request, obj=client,
           data={"consent": consent})  # fmt: skip
    return client


def drop_consent(client_id: int | None) -> None:
    """Клиент написал «стоп»: согласие на рассылку снято."""
    if client_id is None:
        return
    changed = Client.objects.filter(pk=client_id, mailing_consent=True).update(
        mailing_consent=False, mailing_consent_at=None, mailing_consent_by=None
    )
    if changed:
        record("clients.consent_dropped", obj=Client(pk=client_id), data={"by": "stop"})


def consenting(client_ids) -> set[int]:
    """Клиенты с согласием на рассылку из списка. None — все клиенты с согласием."""
    rows = Client.objects.filter(mailing_consent=True)
    if client_ids is not None:
        rows = rows.filter(pk__in=list(client_ids))
    return set(rows.values_list("pk", flat=True))


def city_name(text: str) -> str:
    """1 имя города: «Қарағанды» и «г. караганды» — «Караганда»."""
    return importer.normalize_city(str(text or ""))


def in_city(city: str) -> set[int]:
    """Клиенты города: сегмент «Регион». Регистр и язык имени не важны.

    От «г.» и «—» имени не остаётся: это никто, а не все клиенты без города."""
    name = city_name(city)
    if not name:
        return set()
    return set(Client.objects.filter(city__iexact=name).values_list("pk", flat=True))


# Поля карточки для панели «Качество данных» (S50, D-093). Полная карточка — телефон, город и
# деятельность: без них клиента нельзя найти по номеру и взять в сегмент кампании.
CARD_FIELDS = ("phone", "city", "activity", "bin", "contact_person", "address", "email",
               "onec_ref")  # fmt: skip
FULL_CARD = ("phone", "city", "activity")


def card_quality() -> dict:
    """Заполнение карточек: всего клиентов, заполнено по полям, полные карточки, открытые
    вопросы «похожие клиенты»."""
    rows = Client.objects.all()
    with_phone = Q(Exists(Contact.objects.filter(client=OuterRef("pk"))))
    have = {"phone": with_phone}
    for field in CARD_FIELDS[1:]:
        have[field] = ~Q(**{field: ""})
    full = Q()
    for field in FULL_CARD:
        full &= have[field]
    return {
        "total": rows.count(),
        "fields": {field: rows.filter(have[field]).count() for field in CARD_FIELDS},
        "full": rows.filter(full).count(),
        "pairs_open": ClientPair.objects.filter(status=ClientPair.Status.OPEN).count(),
    }


# Веса контрольного разряда БИН и ИИН: первый проход, второй — если остаток 10.
BIN_WEIGHTS = (tuple(range(1, 12)), (3, 4, 5, 6, 7, 8, 9, 10, 11, 1, 2))


def bin_checked(code: str) -> bool:
    """БИН или ИИН Казахстана: 12 цифр, последняя — контрольная по весам BIN_WEIGHTS."""
    if len(code) != 12 or not code.isascii() or not code.isdigit():
        return False
    digits = [int(char) for char in code]
    for weights in BIN_WEIGHTS:
        rest = sum(digit * weight for digit, weight in zip(digits, weights, strict=False)) % 11
        if rest != 10:
            return rest == digits[11]
    return False


def set_onec_ref(client_id: int, ref: str) -> bool:
    """Ссылка 1С клиента: контрагент создан или найден по БИН (S92). Задание шло без ссылки —
    её не было, или прежнего покупателя в 1С удалили. Живую ссылку ответ задания не меняет.

    Пока 1С отвечала, карточку могли слить: ссылка приходит в общую."""
    from apps.ledger import service as ledger  # продажи зовут клиентов: импорт при вызове

    with transaction.atomic():
        card = Client.objects.select_for_update().filter(pk=joined_to(client_id)).first()
        if card is None or (card.onec_ref and not ledger.buyer_deleted(card.onec_ref)):
            return False
        return bool(Client.objects.filter(pk=card.pk).update(onec_ref=ref))


def fill_bin(client_id: int, code: str) -> bool:
    """БИН из 1С в пустое поле карточки (T72). Неверный или занятый БИН не пишем."""
    if not bin_checked(code) or Client.objects.filter(bin=code).exists():
        return False
    return bool(Client.objects.filter(pk=client_id, bin="").update(bin=code))


def drop_bin(client_id: int, code: str) -> None:
    """«Вернуть» после fill_bin: снимаем только тот БИН, который поставили."""
    Client.objects.filter(pk=client_id, bin=code).update(bin="")


def ids_by_bin() -> dict[str, int]:
    """БИН или ИИН → клиент CRM (S58): контрагент 1С находит свою карточку. Пустой БИН — нет."""
    rows = Client.objects.exclude(bin="").order_by("pk").values_list("bin", "pk")
    found: dict[str, int] = {}
    for bin_code, pk in rows:
        found.setdefault(bin_code, pk)
    return found


def market_rows() -> list[dict]:
    """Клиенты для панели «Рынок» (S60): номер, название, город, деятельность. Сегмент клиента
    модуль прайсов находит по деятельности и названию."""
    rows = Client.objects.order_by("pk").values("id", "name", "city", "activity")
    return list(rows)
