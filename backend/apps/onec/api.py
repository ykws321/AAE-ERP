"""Маршруты коннектора 1С. Вход по ключу коннектора, а не по сессии человека."""

import base64
from datetime import datetime
from decimal import Decimal
from typing import Literal

from ninja import Router, Schema
from ninja.security import HttpBearer
from pydantic import Field

from apps.accounts.permissions import require_action, require_section
from apps.catalog import service as catalog
from apps.channels import service as channels
from apps.ledger import service as ledger
from apps.orders import service as orders
from apps.payments import service as payments
from config.errors import ApiProblem

from . import service

router = Router(tags=["onec"])
# Раздел «1С» консоли платформы (S63): вход по сессии владельца.
console_router = Router(tags=["console"])
# Обмен стоит: признак для экранов, где решают по данным 1С (T62).
screen_router = Router(tags=["onec"])


class LateOut(Schema):
    since: datetime | None  # None — обмен идёт или 1С ещё не подключали


@screen_router.get("/late", response=LateOut)
@require_section("orders", "products", "prices", "payments", "reports")
def late(request):
    return {"since": service.silent_since()}


class ConnectorAuth(HttpBearer):
    def authenticate(self, request, token):
        return service.check_token(token)


class RecordIn(Schema):
    key: str = Field(min_length=1, max_length=160)
    data: dict


class IngestIn(Schema):
    run: str = Field(min_length=8, max_length=40, pattern=r"^[\w-]+$")
    entity: str
    records: list[RecordIn]


class ReadIn(Schema):
    """Чтение 1С глазами коннектора (S63). Старый коннектор поле не шлёт."""

    mode: Literal["full", "changes", "replay"]
    requests: int = Field(ge=0, le=10_000_000)
    seconds: float = Field(ge=0, le=10_000_000)
    slowest: float = Field(ge=0, le=100_000)
    limit: float = Field(ge=0, le=10_000)
    records: int = Field(ge=0, le=1_000_000_000)


class FinishIn(Schema):
    run: str = Field(min_length=8, max_length=40, pattern=r"^[\w-]+$")
    complete: list[str]
    # Сущность, прочитанная за окно, и первый день окна (S58).
    windows: dict[str, str] = {}
    read: ReadIn | None = None


@router.post("/ingest", auth=ConnectorAuth())
def ingest(request, body: IngestIn):
    """Записи 1С в сырой слой: не больше 500 записей в запросе."""
    return service.ingest(
        token=request.auth,
        run=body.run,
        entity=body.entity,
        records=[item.dict() for item in body.records],
    )


@router.post("/finish", auth=ConnectorAuth())
def finish(request, body: FinishIn):
    """Конец прогона: система строит товары, цены, продажи и закупки из сырого слоя."""
    return service.finish(
        token=request.auth,
        run=body.run,
        complete=body.complete,
        windows=body.windows,
        read=body.read.dict() if body.read else None,
        apply=build,
        request=request,
    )


class ResultIn(Schema):
    """Итог задания записи: ссылка и номер документа 1С или код ошибки."""

    ref: str = Field("", max_length=36, pattern=r"^([0-9a-f-]{36})?$")
    number: str = Field("", max_length=40)
    posted: bool = False
    error: str = Field("", max_length=40)
    text: str = Field("", max_length=2000)
    client: str = Field("", max_length=36, pattern=r"^([0-9a-f-]{36})?$")


@router.get("/tasks", auth=ConnectorAuth())
def tasks(request):
    """Задания записи в 1С (S10). Коннектор берёт их в начале прогона. Последними — накладные,
    которые бухгалтерия сейчас исправляет в 1С (T82)."""
    return {"tasks": service.take_tasks(request.auth) + orders.onec_looks(request.auth.base)}


@router.post("/tasks/{task_id}", auth=ConnectorAuth())
def task_result(request, task_id: int, body: ResultIn):
    task = service.finish_task(request.auth, task_id, ref=body.ref, number=body.number,
                               posted=body.posted, error=body.error, text=body.text,
                               client=body.client)  # fmt: skip
    return {"status": task.status}


class PrintIn(Schema):
    """Печатная форма документа задания: PDF в base64 (S90)."""

    name: str = Field(min_length=1, max_length=255)
    data: str = Field(min_length=1, max_length=28_000_000)


@router.post("/tasks/{task_id}/file", auth=ConnectorAuth())
def task_file(request, task_id: int, body: PrintIn):
    try:
        data = base64.b64decode(body.data, validate=True)
    except ValueError:
        raise ApiProblem(422, "bad_file") from None
    item = orders.onec_file(request.auth, task_id, name=body.name, data=data)
    return {"file": item.pk}


class LookLine(Schema):
    product: str = Field("", max_length=36)
    quantity: Decimal
    price: Decimal


class LookIn(Schema):
    """Накладная глазами коннектора (T82): её удалили или вот её строки."""

    gone: bool
    lines: list[LookLine] = Field([], max_length=1000)


@router.post("/tasks/{task_id}/look", auth=ConnectorAuth())
def task_look(request, task_id: int, body: LookIn):
    lines = [line.dict() for line in body.lines]
    fixed = orders.onec_looked(request.auth, task_id, gone=body.gone, lines=lines)
    return {"fixed": fixed}


class ActIn(Schema):
    """Итог акта сверки (A-031): PDF формы 1С в base64 или код ошибки."""

    number: str = Field("", max_length=40)
    name: str = Field("", max_length=255)
    data: str = Field("", max_length=28_000_000)
    error: str = Field("", max_length=40)
    text: str = Field("", max_length=2000)


@router.post("/acts/{act_id}", auth=ConnectorAuth())
def act_result(request, act_id: int, body: ActIn):
    try:
        data = base64.b64decode(body.data, validate=True) if body.data else b""
    except ValueError:
        raise ApiProblem(422, "bad_file") from None
    name = body.name
    if data:
        name, _mime = channels.check_upload(name or "Акт сверки.pdf", data)
    act = service.finish_act(request.auth, act_id, number=body.number, name=name, data=data,
                             error=body.error, text=body.text)  # fmt: skip
    return {"status": act.status}


def build(payloads) -> dict:
    """Таблицы из сырого слоя: сначала каталог (товары нужны строкам), потом продажи 1С.
    Проверка оплат (T32) собирается заданием после этого."""
    stats = {**catalog.rebuild(payloads), **ledger.rebuild(payloads)}
    payments.soon()
    return stats


class LoadOut(Schema):
    runs: int
    measured: int
    requests: int
    read_seconds: float
    slowest: float | None


class RunOut(Schema):
    run: str
    connector: str
    started_at: datetime
    finished_at: datetime | None
    state: str
    mode: str
    requests: int | None
    read_seconds: float | None
    slowest: float | None
    records: int | None
    changes: int
    gone: int
    built: bool


class TokenOut(Schema):
    id: int
    name: str
    base: str
    is_active: bool
    created_at: datetime
    last_seen_at: datetime | None


class WarehouseOut(Schema):
    id: int
    name: str
    base: str
    docs: str
    lines: int


class WarehouseIn(Schema):
    docs: Literal["", "with", "without", "both"]


class PriceUseOut(Schema):
    id: int
    name: str
    use: str
    prices: int


class PriceUseIn(Schema):
    use: Literal["sale", "cost"]


class OverviewOut(Schema):
    state: str
    at: datetime | None
    interval_minutes: int | None
    slow_limit: float | None
    day: LoadOut
    week: LoadOut
    runs: list[RunOut]
    tokens: list[TokenOut]
    warehouses: list[WarehouseOut]
    price_types: list[PriceUseOut]


class TokenIn(Schema):
    name: str = Field(min_length=1, max_length=80)
    # База 1С коннектора (D-169): main — официальная, second — вторая.
    base: Literal["main", "second"] = "main"


class IssuedOut(Schema):
    name: str
    key: str


@console_router.get("/onec", response=OverviewOut)
@require_section("console")
def overview(request):
    """Обмен с 1С для владельца: состояние, прогоны, нагрузка, ключи без их значений."""
    return service.overview()


@console_router.post("/onec/tokens", response=IssuedOut)
@require_section("console")
@require_action("console.onec")
def issue(request, body: TokenIn):
    """Новый ключ коннектора. Ответ несёт ключ 1 раз: база хранит только хеш."""
    return {
        "name": body.name.strip(),
        "key": service.issue_for_console(name=body.name, base=body.base, request=request),
    }


@console_router.post("/onec/tokens/{token_id}/off")
@require_section("console")
@require_action("console.onec")
def switch_off(request, token_id: int):
    service.switch_off(token_id=token_id, request=request)
    return service.overview()


@console_router.post("/onec/warehouses/{warehouse_id}", response=OverviewOut)
@require_section("console")
@require_action("console.onec")
def warehouse_docs(request, warehouse_id: int, body: WarehouseIn):
    """Режим документов склада 1С: заказ берёт остаток только складов своего режима (S35)."""
    service.set_warehouse_docs(warehouse_id=warehouse_id, docs=body.docs, request=request)
    return service.overview()


@console_router.post("/onec/price-types/{price_type_id}", response=OverviewOut)
@require_section("console")
@require_action("console.onec")
def price_use(request, price_type_id: int, body: PriceUseIn):
    """Назначение типа цен 1С: закупочный не уходит клиенту и виден только с правом (D-336)."""
    service.set_price_use(price_type_id=price_type_id, use=body.use, request=request)
    return service.overview()
