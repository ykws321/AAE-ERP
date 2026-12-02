"""Маршруты коннектора 1С. Вход по ключу коннектора, а не по сессии человека."""

from ninja import Router, Schema
from ninja.security import HttpBearer
from pydantic import Field

from apps.catalog import service as catalog
from apps.ledger import service as ledger

from . import service

router = Router(tags=["onec"])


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


class FinishIn(Schema):
    run: str = Field(min_length=8, max_length=40, pattern=r"^[\w-]+$")
    complete: list[str]
    # Сущность, прочитанная за окно, и первый день окна (S58).
    windows: dict[str, str] = {}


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
        apply=build,
        request=request,
    )


def build(payloads) -> dict:
    """Таблицы из сырого слоя: сначала каталог (товары нужны строкам), потом продажи 1С."""
    return {**catalog.rebuild(payloads), **ledger.rebuild(payloads)}
