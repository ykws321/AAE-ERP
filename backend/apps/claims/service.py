"""Претензии (S45). Источник: вкладка «Процессы и воронки», воронка 5 «Рекламация».

1. Принята. Менеджер записывает заказ, товар, партию и фото.
2. Проверка. Технолог и склад проверяют партию.
3. Решение. РОП выбирает: замена, возврат, скидка или отказ.
4. Исполнение. Бухгалтерия оформляет решение в 1С.
5. Закрыта. Система записывает источник проблемы: поставщик, склад или доставка.

Решение принято — менеджер сообщает его клиенту и отмечает это (D-257). Исполнения не ждёт.

Цель воронки — решение за 3 рабочих дня. Этап претензии — этап её сделки.
"""

from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.permissions import has_action, sections_of
from apps.accounts.service import person_name
from apps.audit.service import named, record
from apps.catalog import service as catalog
from apps.channels import service as channels
from apps.clients import service as clients
from apps.deals import service as deals
from apps.orders import service as orders
from config import files
from config.errors import ApiProblem
from config.text import either, note_text, one_line, record_number
from config.undo import need_undo

from .models import Claim, ClaimPhoto

# Чем журнал действий называет записи модуля (D-238).
named(Claim, "deal__client__name", seen="claims", rows=lambda user: visible(user))

# Этап и право того, кто делает его шаг.
STEPS = {
    "accepted": "claims.create",
    "check": "claims.check",
    "decision": "claims.decide",
    "execution": "claims.execute",
}
STAGES = tuple(STEPS)
# tell — решение принято, а клиент о нём не знает: на этапе «Исполнение» и у закрытых.
VIEWS = (*STAGES, "tell", "closed")
WORK_DAYS = 3
MAX_PHOTOS = 10
PAGE = 50


def visible(user):
    """Претензии, которые видит сотрудник: менеджер — свои, остальные роли с правом — все."""
    rows = Claim.objects.select_related("deal", "deal__client", "deal__owner", "product")
    return rows if has_action(user, "claims.all") else rows.filter(deal__owner=user)


def get_claim(user, claim_id: int, *, lock=False) -> Claim:
    rows = visible(user)
    if lock:
        rows = rows.select_for_update(of=("self",))
    item = rows.filter(pk=claim_id).first()
    if item is None:
        raise ApiProblem(404, "not_found")
    return item


def _need(user, action: str):
    if not has_action(user, action):
        raise ApiProblem(403, "forbidden")


def _text(value, limit: int, *, required: str = "") -> str:
    text = note_text(value, limit)
    if required and not text:
        raise ApiProblem(422, required)
    return text


def _stage(item: Claim, stage: str):
    if item.deal.result != "open" or item.deal.stage != stage:
        raise ApiProblem(409, "claim_stage")


def _facts(user, client_id: int, data: dict) -> dict:
    """Заказ, товар, партия и описание. Заказ — заказ этого клиента, который сотрудник видит."""
    out = {}
    if "order_id" in data:
        order_id = data.get("order_id")
        order = None
        if order_id is not None:
            if not isinstance(order_id, int) or isinstance(order_id, bool):
                raise ApiProblem(422, "claim_order")
            order = orders.get_order(user, order_id)
            if order.client_id != client_id:
                raise ApiProblem(422, "claim_order")
        out["order"] = order
    if "product_id" in data:
        product_id = data.get("product_id")
        if product_id is not None and (
            not isinstance(product_id, int)
            or isinstance(product_id, bool)
            or not catalog.known_ids([product_id])
        ):
            raise ApiProblem(422, "bad_product")
        out["product_id"] = product_id
    if "batch" in data:
        out["batch"] = _text(data.get("batch"), 80)
    if "problem" in data:
        out["problem"] = _text(data.get("problem"), 2000)
    return out


def create(user, data: dict, *, request=None) -> Claim:
    """Новая претензия: сделка воронки «Рекламация» на этапе «Принята» и данные претензии."""
    _need(user, "claims.create")
    client_id = data.get("client_id")
    if not isinstance(client_id, int) or isinstance(client_id, bool):
        raise ApiProblem(422, "bad_request")
    client = clients.get_client(client_id)
    facts = _facts(user, client.pk, {**data, "problem": data.get("problem")})
    if not facts.get("problem"):
        raise ApiProblem(422, "claim_problem")
    with transaction.atomic():
        deal = deals.open_claim(client, owner=user, actor=user, request=request)
        item = Claim.objects.create(deal=deal, created_by=user, **facts)
    record("claims.created", actor=user, request=request, obj=item,
           data={"deal": deal.pk, "order": item.order_id})  # fmt: skip
    return item


def edit(user, claim_id: int, data: dict, *, request=None) -> Claim:
    """Менеджер дописывает заказ, товар, партию и описание, пока претензия «Принята»."""
    _need(user, "claims.create")
    with transaction.atomic():
        item = get_claim(user, claim_id, lock=True)
        _stage(item, "accepted")
        # Прежний заказ проверку не проходит заново: он мог остаться у другого менеджера.
        if data.get("order_id") == item.order_id:
            data = {name: value for name, value in data.items() if name != "order_id"}
        facts = _facts(user, item.deal.client_id, data)
        for name, value in facts.items():
            setattr(item, name, value)
        if not item.problem:
            raise ApiProblem(422, "claim_problem")
        item.save()
    record("claims.edited", actor=user, request=request, obj=item,
           data={"fields": sorted(name.removesuffix("_id") for name in facts)})  # fmt: skip
    return item


def add_photo(user, claim_id: int, *, name: str, data: bytes, request=None) -> Claim:
    """Фото товара или упаковки. Только фото, до 10 штук, пока претензия не на решении."""
    _need(user, "claims.create")
    name, mime = channels.check_upload(name, data, images_only=True)
    path = files.save("claims", name, data)
    try:
        with transaction.atomic():
            item = get_claim(user, claim_id, lock=True)
            if item.deal.result != "open" or item.deal.stage not in ("accepted", "check"):
                raise ApiProblem(409, "claim_stage")
            if item.photos.count() >= MAX_PHOTOS:
                raise ApiProblem(422, "too_many_photos")
            photo = ClaimPhoto.objects.create(
                claim=item, name=name, path=path, size=len(data), mime=mime, added_by=user
            )
    except Exception:
        files.remove(path)
        raise
    # Имя файла в журнал не идёт: в нём бывает имя клиента.
    record("claims.photo_added", actor=user, request=request, obj=item, data={"photo": photo.pk})
    return item


def photo_of(user, claim_id: int, photo_id: int):
    item = get_claim(user, claim_id)
    photo = item.photos.filter(pk=photo_id).first()
    if photo is None:
        raise ApiProblem(404, "not_found")
    path = files.path_of(photo.path)
    if not path.is_file():
        raise ApiProblem(404, "no_file")
    return path, photo.name, photo.mime


def to_check(user, claim_id: int, *, request=None) -> Claim:
    """Данные записаны: претензия идёт на проверку технологу и складу."""
    _need(user, "claims.create")
    with transaction.atomic():
        item = get_claim(user, claim_id, lock=True)
        _stage(item, "accepted")
        if not item.problem or not (item.order_id or item.product_id):
            raise ApiProblem(422, "claim_facts")
        item.deal = deals.claim_stage(item.deal_id, "check", actor=user, request=request)
    record("claims.to_check", actor=user, request=request, obj=item)
    return item


def checked(user, claim_id: int, note: str, *, request=None) -> Claim:
    """Технолог или склад проверил партию: итог проверки, претензия ждёт решения РОП."""
    _need(user, "claims.check")
    note = _text(note, 2000, required="claim_check_note")
    with transaction.atomic():
        item = get_claim(user, claim_id, lock=True)
        _stage(item, "check")
        item.check_note, item.checked_by, item.checked_at = note, user, timezone.now()
        item.save(update_fields=["check_note", "checked_by", "checked_at"])
        item.deal = deals.claim_stage(item.deal_id, "decision", actor=user, request=request)
    record("claims.checked", actor=user, request=request, obj=item)
    return item


def decide(user, claim_id: int, decision: str, source: str, note: str = "", *,
           request=None) -> Claim:  # fmt: skip
    """Решение РОП и источник проблемы. Отказ закрывает претензию, другое решение идёт
    бухгалтерии на исполнение."""
    _need(user, "claims.decide")
    if decision not in Claim.Decision.values:
        raise ApiProblem(422, "claim_decision")
    if source not in Claim.Source.values:
        raise ApiProblem(422, "claim_source")
    note = _text(note, 1000)
    with transaction.atomic():
        item = get_claim(user, claim_id, lock=True)
        _stage(item, "decision")
        item.decision, item.source, item.decision_note = decision, source, note
        item.decided_by, item.decided_at = user, timezone.now()
        item.save(update_fields=["decision", "source", "decision_note", "decided_by",
                                 "decided_at"])  # fmt: skip
        if decision == Claim.Decision.REFUSE:
            item.deal = deals.claim_closed(item.deal_id, actor=user, request=request)
        else:
            item.deal = deals.claim_stage(item.deal_id, "execution", actor=user, request=request)
    record("claims.decided", actor=user, request=request, obj=item,
           data={"decision": decision, "source": source})  # fmt: skip
    return item


def executed(user, claim_id: int, note: str, *, request=None) -> Claim:
    """Бухгалтерия оформила решение в 1С: претензия закрыта."""
    _need(user, "claims.execute")
    note = _text(note, 1000, required="claim_execution_note")
    with transaction.atomic():
        item = get_claim(user, claim_id, lock=True)
        _stage(item, "execution")
        item.execution_note, item.executed_by, item.executed_at = note, user, timezone.now()
        item.save(update_fields=["execution_note", "executed_by", "executed_at"])
        item.deal = deals.claim_closed(item.deal_id, actor=user, request=request)
    record("claims.executed", actor=user, request=request, obj=item)
    return item


def _untold(rows):
    return rows.filter(decided_at__isnull=False, told_at__isnull=True)


def told(user, claim_id: int, *, done: bool = True, request=None) -> Claim:
    """Клиенту сообщили решение. done=False — «Вернуть»: свою отметку снимают в течение часа."""
    _need(user, "claims.create")
    with transaction.atomic():
        item = get_claim(user, claim_id, lock=True)
        if item.decided_at is None:
            raise ApiProblem(409, "claim_stage")
        if done == (item.told_at is not None):
            return item  # второе нажатие или вторая вкладка: отметка уже такая
        if not done:
            need_undo(user, item.told_by_id, item.told_at)
        item.told_by, item.told_at = (user, timezone.now()) if done else (None, None)
        item.save(update_fields=["told_by", "told_at"])
    record("claims.told" if done else "claims.untold", actor=user, request=request, obj=item)
    return item


def _my_answers(user):
    """Решения, которые клиенту сообщает этот сотрудник."""
    if not has_action(user, "claims.create"):
        return Claim.objects.none()
    return _untold(visible(user)).filter(deals.led_by(user, "deal__")).order_by("decided_at", "id")


def answers(user) -> list[dict]:
    """Экран дня менеджера: решение принято, клиент его ждёт."""
    return [
        {"id": item.pk, "client": item.deal.client, "product": item.product,
         "decision": item.decision}
        for item in _my_answers(user)[:PAGE]
    ]  # fmt: skip


def waits(user) -> dict[str, int]:
    """Сколько претензий ждут шага этого сотрудника, по представлениям раздела (D-257).

    Приём и ответ клиенту — у своих претензий, остальные шаги — у всех: их делает роль."""
    live = visible(user).filter(deal__result="open")
    out = {}
    for stage, action in STEPS.items():
        if has_action(user, action):
            rows = live.filter(deal__stage=stage)
            if stage == "accepted":
                rows = rows.filter(deals.led_by(user, "deal__"))
            out[stage] = rows.count()
    out["tell"] = _my_answers(user).count()
    return {view: count for view, count in out.items() if count}


def of_deals(deal_ids) -> dict[int, int]:
    """Сделка → её претензия."""
    return dict(Claim.objects.filter(deal_id__in=deal_ids).values_list("deal_id", "pk"))


def due_at(start: datetime) -> datetime:
    """Срок решения: 3 рабочих дня от приёма. Суббота и воскресенье не считаются."""
    moment, left = start, WORK_DAYS
    while left:
        moment += timedelta(days=1)
        if moment.weekday() < 5:
            left -= 1
    return moment


def waiting_decision() -> dict:
    """Претензии, которые ждут решения РОП, и сколько из них вышли за срок 3 рабочих дня."""
    rows = Claim.objects.filter(deal__result="open", deal__stage="decision")
    now = timezone.now()
    created = list(rows.values_list("created_at", flat=True))
    return {"count": len(created), "late": sum(1 for moment in created if due_at(moment) < now)}


def _view(rows, view: str):
    if view == "all":
        return rows
    if view == "tell":
        return _untold(rows)
    if view == "closed":
        return rows.exclude(deal__result="open")
    return rows.filter(deal__result="open", deal__stage=view)


def _like(text: str, user) -> Q:
    """Претензия по тому, что видно в её строке: номер, клиент, товар. И по телефону клиента —
    тому, кому открыты клиенты: склад и технолог телефонов не видят (как в заказах)."""
    found = either(
        text,
        lambda said: clients.named(said, "deal__client__") | catalog.titled(said, "product__"),
    )
    number = record_number(text)
    if number:
        found |= Q(pk=int(number))
    phone = clients.with_phone(text) if "clients" in sections_of(user) else None
    return found if phone is None else found | Q(deal__client__in=phone)


def listing(user, *, view: str = "accepted", client_id: int | None = None, q: str = "",
            offset: int = 0, limit: int = PAGE):  # fmt: skip
    """Претензии по этапу и счётчики этапов. С client_id — претензии этого клиента.
    Вид all — все этапы и закрытые: карточка клиента и общий поиск."""
    rows = visible(user)
    if client_id is not None:
        rows = rows.filter(deal__client_id=client_id)
    text = one_line(q)
    if text:
        rows = rows.filter(_like(text, user))
    if view not in (*VIEWS, "all"):
        raise ApiProblem(422, "claim_view")
    counts = {key: _view(rows, key).count() for key in VIEWS}
    # Очередь работы: первой стоит претензия, которая ждёт дольше. История — от новых к старым.
    page = _view(rows, view).prefetch_related("photos")
    page = page.order_by("id" if view in (*STAGES, "tell") else "-id")
    return {"items": list(page[offset : offset + limit]), "counts": counts, "waits": waits(user),
            "total": counts[view] if view in counts else page.count()}  # fmt: skip


def open_orders(user, items) -> set[int]:
    """Заказы претензий, которые сотрудник откроет. После передачи работы закрытый заказ
    остаётся у прежнего менеджера: ссылка на него вела бы в «не найдено» (T62)."""
    return orders.openable(user, {item.order_id for item in items if item.order_id})


def tellers(user, items) -> dict[int, str]:
    """Кто сообщает клиенту решение: me — тот, кто смотрит, manager — менеджер претензии.
    Кто с клиентами не говорит, вопроса не видит."""
    ids = [item.pk for item in items if item.decided_at and not item.told_at]
    if not ids or not has_action(user, "claims.create"):
        return {}
    mine = set(_my_answers(user).filter(pk__in=ids).values_list("pk", flat=True))
    return {pk: "me" if pk in mine else "manager" for pk in ids}


def out(item: Claim) -> dict:
    """Претензия для экрана. Цен нет: претензию видит склад."""
    deal = item.deal
    status = deal.stage if deal.result == "open" else "closed"
    due = due_at(item.created_at)
    return {
        "id": item.pk,
        "status": status,
        "client": {"id": deal.client_id, "name": deal.client.name},
        "deal_id": deal.pk,
        "owner": person_name(deal.owner),
        "order_id": item.order_id,
        "product": {"id": item.product_id, "name": item.product.name} if item.product else None,
        "batch": item.batch,
        "problem": item.problem,
        "photos": [{"id": photo.pk, "name": photo.name} for photo in item.photos.all()],
        "check_note": item.check_note,
        "checked_at": item.checked_at,
        "decision": item.decision,
        "source": item.source,
        "decision_note": item.decision_note,
        "decided_at": item.decided_at,
        "execution_note": item.execution_note,
        "executed_at": item.executed_at,
        # Отметку поставил человек. Старые закрытые претензии отметила сама CRM: её не показываем.
        "told_at": item.told_at if item.told_by_id else None,
        "created_at": item.created_at,
        "due_at": due,
        # Срок — на решение РОП. Решение записано — срок позади, хотя претензия ещё открыта.
        "late": status != "closed" and item.decided_at is None and due < timezone.now(),
    }
