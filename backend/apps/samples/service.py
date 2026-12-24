"""Образцы (S44). Источник: вкладка «Процессы и воронки», воронки 1 и 3, и «Роли и экраны».

Менеджер создаёт заявку из сделки. Склад выдаёт образцы: сделка идёт в «Тест у клиента»,
менеджер получает задачу «получить отзыв» через 5 дней. Менеджер или технолог записывает
отзыв клиента. Технолог пишет заметку о тесте. Цен в заявке нет: её видит склад.
"""

from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from apps.accounts.permissions import has_action
from apps.accounts.service import person_name
from apps.audit.service import named, record
from apps.catalog import service as catalog
from apps.deals import service as deals
from config.errors import ApiProblem
from config.text import note_text

from .models import SampleLine, SampleRequest

# Чем журнал действий называет записи модуля (D-238).
named(SampleRequest, "client__name", seen=("samples", "stock"), rows=lambda user: visible(user))

Status = SampleRequest.Status
VIEWS = {
    "requested": [Status.REQUESTED],
    "issued": [Status.ISSUED],
    "done": [Status.DONE],
    "cancelled": [Status.CANCELLED],
}
# Очередь работы: первой стоит заявка, которая ждёт дольше. История — от новых к старым.
QUEUES = ("requested", "issued")
MAX_LINES = 20
MAX_QUANTITY = Decimal("1000")
PAGE = 50


def visible(user):
    """Заявки, которые видит сотрудник: менеджер — свои, остальные роли с правом — все."""
    rows = SampleRequest.objects.select_related("client", "owner", "deal")
    return rows if has_action(user, "samples.all") else rows.filter(owner=user)


def open_of(owner_id: int):
    """Открытые заявки сотрудника: образцы ждут выдачи или отзыва клиента."""
    return SampleRequest.objects.filter(
        owner_id=owner_id, status__in=(Status.REQUESTED, Status.ISSUED)
    )


def transfer_open(owner_id: int, to_id: int, only=None) -> list[int]:
    """Передача работы: выдачу и отзыв ведёт новый сотрудник. Номера заявок.
    only — условие, что вернуть: остальное человек вёл сам (D-302)."""
    rows = open_of(owner_id)
    if only is not None:
        rows = rows.filter(only)
    moved = list(rows.select_for_update().values_list("pk", flat=True))
    open_of(owner_id).filter(pk__in=moved).update(owner_id=to_id)
    return moved


def get_request(user, request_id: int, *, lock=False) -> SampleRequest:
    rows = visible(user)
    if lock:
        rows = rows.select_for_update(of=("self",))
    item = rows.filter(pk=request_id).first()
    if item is None:
        raise ApiProblem(404, "not_found")
    return item


def _lines(rows) -> tuple[list[tuple[int, Decimal]], dict]:
    """Строки заявки: товар и количество. Товар — активная главная запись справочника."""
    if not isinstance(rows, list) or not rows:
        raise ApiProblem(422, "sample_lines_required")
    if len(rows) > MAX_LINES:
        raise ApiProblem(422, "sample_too_many_lines")
    clean: dict[int, Decimal] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ApiProblem(422, "bad_request")
        product_id = row.get("product_id")
        try:
            quantity = Decimal(str(row.get("quantity")))
        except InvalidOperation, ValueError:
            raise ApiProblem(422, "sample_quantity") from None
        if not isinstance(product_id, int) or isinstance(product_id, bool):
            raise ApiProblem(422, "bad_product")
        if not quantity.is_finite() or not 0 < quantity <= MAX_QUANTITY:
            raise ApiProblem(422, "sample_quantity")
        clean[product_id] = clean.get(product_id, Decimal(0)) + quantity
    found = catalog.order_products(clean)
    if set(found) != set(clean):
        raise ApiProblem(422, "bad_product")
    return list(clean.items()), found


def create(user, data: dict, *, request=None) -> SampleRequest:
    """Заявка на образцы из сделки воронки «Новый клиент» или «Развитие клиента»."""
    if not has_action(user, "samples.request"):
        raise ApiProblem(403, "forbidden")
    deal_id = data.get("deal_id")
    if not isinstance(deal_id, int) or isinstance(deal_id, bool):
        raise ApiProblem(422, "bad_request")
    lines, products = _lines(data.get("lines"))
    note = note_text(data.get("note"), 500)
    with transaction.atomic():
        deal = deals.sample_deal(user, deal_id)
        item = SampleRequest.objects.create(
            client=deal.client, deal=deal, owner=deal.owner or user, note=note
        )
        SampleLine.objects.bulk_create(
            SampleLine(
                request=item,
                product=products[product_id],
                quantity=quantity,
                unit=products[product_id].unit[:20],
            )  # fmt: skip
            for product_id, quantity in lines
        )
        deals.samples_requested(deal.pk, actor=user, request=request)
    record("samples.requested", actor=user, request=request, obj=item,
           data={"deal": deal.pk, "lines": len(lines)})  # fmt: skip
    return item


def _status(item: SampleRequest, *allowed: str):
    if item.status not in allowed:
        raise ApiProblem(409, "sample_status")


def issue(user, request_id: int, *, request=None) -> SampleRequest:
    """Склад выдал образцы. Сделка идёт в тест, менеджер получает задачу «получить отзыв».

    Право samples.issue проверяет маршрут склада: другого пути к выдаче нет.
    """
    with transaction.atomic():
        item = get_request(user, request_id, lock=True)
        _status(item, Status.REQUESTED)
        item.status, item.issued_at, item.issued_by = Status.ISSUED, timezone.now(), user
        item.save(update_fields=["status", "issued_at", "issued_by"])
        if item.deal_id:
            deals.samples_issued(item.deal_id, actor=user, request=request)
    record("samples.issued", actor=user, request=request, obj=item)
    return item


def answer(user, request_id: int, result: str, note: str = "", *, request=None) -> SampleRequest:
    """Отзыв клиента об образцах. Задача «получить отзыв» закрывается."""
    if not has_action(user, "samples.result"):
        raise ApiProblem(403, "forbidden")
    if result not in SampleRequest.Result.values:
        raise ApiProblem(422, "bad_result")
    note = note_text(note, 1000)
    with transaction.atomic():
        item = get_request(user, request_id, lock=True)
        _status(item, Status.ISSUED)
        item.status, item.result, item.result_note = Status.DONE, result, note
        item.done_at, item.done_by = timezone.now(), user
        item.save(update_fields=["status", "result", "result_note", "done_at", "done_by"])
        if item.deal_id:
            deals.samples_answered(item.deal_id, actor=user)
    # Текст отзыва в журнал не идёт: в нём бывают имена людей.
    record("samples.answered", actor=user, request=request, obj=item, data={"result": result})
    return item


def tech_note(user, request_id: int, note: str, *, request=None) -> SampleRequest:
    """Заметка технолога о тесте: как применять товар, что проверить у клиента."""
    if not has_action(user, "samples.tech"):
        raise ApiProblem(403, "forbidden")
    note = note_text(note, 1000)
    with transaction.atomic():
        item = get_request(user, request_id, lock=True)
        _status(item, Status.REQUESTED, Status.ISSUED, Status.DONE)
        item.tech_note = note
        item.save(update_fields=["tech_note"])
    record("samples.tech_note", actor=user, request=request, obj=item)
    return item


def cancel(user, request_id: int, *, request=None) -> SampleRequest:
    """Менеджер отменяет заявку, пока склад не выдал образцы."""
    if not has_action(user, "samples.request"):
        raise ApiProblem(403, "forbidden")
    with transaction.atomic():
        item = get_request(user, request_id, lock=True)
        _status(item, Status.REQUESTED)
        item.status, item.cancelled_at = Status.CANCELLED, timezone.now()
        item.save(update_fields=["status", "cancelled_at"])
    record("samples.cancelled", actor=user, request=request, obj=item)
    return item


def listing(user, *, view: str = "requested", deal_id: int | None = None,
            client_id: int | None = None, offset: int = 0, limit: int = PAGE):  # fmt: skip
    """Заявки по виду и счётчики видов. С deal_id или client_id — все заявки сделки, клиента."""
    rows = visible(user)
    if deal_id is not None or client_id is not None:
        page = rows
        if deal_id is not None:
            deals.get_deal(user, deal_id)  # сделка видна сотруднику, иначе 404
            page = page.filter(deal_id=deal_id)
        if client_id is not None:
            page = page.filter(client_id=client_id)
        return {"items": list(page.prefetch_related("lines__product")[:PAGE]), "counts": {},
                "total": page.count()}  # fmt: skip
    if view not in VIEWS:
        raise ApiProblem(422, "sample_view")
    counts = {key: rows.filter(status__in=statuses).count() for key, statuses in VIEWS.items()}
    page = rows.filter(status__in=VIEWS[view]).prefetch_related("lines__product")
    page = page.order_by("id" if view in QUEUES else "-id")
    return {"items": list(page[offset : offset + limit]), "counts": counts, "total": counts[view]}


def out(item: SampleRequest) -> dict:
    """Заявка для экрана. Цен нет: заявку видит склад."""
    return {
        "id": item.pk,
        "status": item.status,
        "client": {"id": item.client_id, "name": item.client.name},
        "deal_id": item.deal_id,
        "owner": person_name(item.owner),
        "note": item.note,
        "tech_note": item.tech_note,
        "result": item.result,
        "result_note": item.result_note,
        "created_at": item.created_at,
        "issued_at": item.issued_at,
        "done_at": item.done_at,
        "lines": [
            {
                "product_id": line.product_id,
                "name": line.product.name,
                "quantity": line.quantity,
                "unit": line.unit,
            }  # fmt: skip
            for line in item.lines.all()
        ],
    }
