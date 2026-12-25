"""Связь с 1С: приём записей от коннектора в сырой слой.

Коннектор читает 1С и шлёт записи сюда. 1С остаётся главной книгой учёта:
модуль пишет в 1С только накладные по заданиям (S10, D-121): документ создаёт коннектор.
"""

import hashlib
import json
import re
import secrets
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from statistics import median

from django.db import IntegrityError, connection, transaction
from django.db.models import Exists, F, Max, OuterRef, Q
from django.utils import timezone

from apps.audit.service import named, record
from apps.catalog import service as catalog
from apps.clients import service as clients
from apps.ledger import service as ledger
from config import files
from config.bases import Base
from config.errors import ApiProblem
from config.text import record_number

from .models import ActTask, ConnectorToken, RawRecord, SyncRun, WriteTask

# Чем журнал действий называет записи модуля (D-238).
named(ConnectorToken, "name", seen="console")

MAX_RECORDS = 500  # столько записей принимает 1 запрос
BUILD_LOCK = 7303  # номер замка базы на время сборки таблиц из сырого слоя
# Сущности 1С, которые система принимает. Новая сущность = новая строка и решение.
ENTITIES = {
    "Catalog_КлассификаторЕдиницИзмерения",
    "Catalog_Валюты",
    "Catalog_ТипыЦенНоменклатуры",
    "Catalog_Номенклатура",
    "InformationRegister_ЦеныНоменклатуры",
    # Продажи, возвраты и закупки (S58, D-103).
    "Catalog_Контрагенты",
    "Document_РеализацияТоваровУслуг",
    "AccumulationRegister_РеализацияТМЗ",
    "Document_ВозвратТоваровОтПокупателя",
    "Document_ПоступлениеТоваровУслуг",
    # Склады и остатки товаров (S03, D-112): срез регистра «Типовой» по счетам 1310, 1320, 1330.
    "Catalog_Склады",
    "AccountingRegister_Типовой_Остатки",
    # Долг покупателей (T71, D-316): срез того же регистра по счетам 1210 и 3510.
    "AccountingRegister_Типовой_Долги",
    # Оплаты покупателей (T10, D-167): банк, касса, платёжная карта.
    "Document_ПлатежноеПоручениеВходящее",
    "Document_ПриходныйКассовыйОрдер",
    "Document_ОплатаОтПокупателяПлатежнойКартой",
}
# Сущности, которые у работающей компании не пустеют разом (D-245). 1С отвечает «0 записей» без
# ошибки, когда у её пользователя забрали право чтения или адрес ведёт в пустую базу.
NEVER_EMPTY = ("Catalog_Номенклатура", "AccountingRegister_Типовой_Остатки")
EMPTY_FROM = 20  # меньше записей было — ноль может быть правдой
# Поле даты сущности, которую коннектор читает за окно: запись за окном не пропала.
WINDOW_FIELDS = {
    "Document_РеализацияТоваровУслуг": "Date",
    "AccumulationRegister_РеализацияТМЗ": "Period",
    "Document_ВозвратТоваровОтПокупателя": "Date",
    "Document_ПоступлениеТоваровУслуг": "Date",
    "Document_ПлатежноеПоручениеВходящее": "Date",
    "Document_ПриходныйКассовыйОрдер": "Date",
    "Document_ОплатаОтПокупателяПлатежнойКартой": "Date",
}


def _base_runs() -> dict:
    """Прогоны каждой подключённой базы 1С. Прогон без ключа считается прогоном официальной."""
    bases = set(ConnectorToken.objects.filter(is_active=True).values_list("base", flat=True))
    found = {base: SyncRun.objects.filter(token__base=base) for base in sorted({*bases, Base.MAIN})}
    found[Base.MAIN] = SyncRun.objects.filter(Q(token__base=Base.MAIN) | Q(token=None))
    return found


def last_read_at():
    """Время, на которое CRM знает 1С: конец последнего прогона (S35). Прогонов нет — None.

    2 базы — та, которую читали раньше: остаток стоял бы временем другой базы (T62)."""
    ends = [
        runs.exclude(finished_at=None).aggregate(last=Max("finished_at"))["last"]
        for runs in _base_runs().values()
    ]
    return min((at for at in ends if at is not None), default=None)


def silent_since(now=None):
    """Обмен с 1С стоит (D-187): время, после которого CRM 1С не знает. Идёт или ещё не
    подключали — None. Экраны говорят об этом, а правила по дням без покупки и оплаты ждут."""
    return last_read_at() if exchange_state(now)["state"] in ("late", "broken") else None


def known_day() -> date:
    """День, по который CRM знает продажи 1С: сегодня, а если обмен стоит — день его остановки."""
    since = silent_since()
    return timezone.localdate(since) if since else timezone.localdate()


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def issue_token(name: str, base: str = Base.MAIN) -> str:
    """Создаёт ключ коннектора базы 1С и отдаёт его 1 раз. База хранит только хеш."""
    if base not in Base.values:
        raise ApiProblem(422, "bad_base")
    plain = secrets.token_urlsafe(32)
    ConnectorToken.objects.create(name=name, token_hash=_hash(plain), base=base)
    return plain


def check_token(plain: str) -> ConnectorToken | None:
    token = ConnectorToken.objects.filter(token_hash=_hash(plain), is_active=True).first()
    if token is not None:
        token.last_seen_at = timezone.now()
        token.save(update_fields=["last_seen_at"])
    return token


def ingest(*, token: ConnectorToken, run: str, entity: str, records: list[dict]) -> dict:
    """Кладёт записи в сырой слой базы ключа. Повтор того же запроса ничего не меняет."""
    if entity not in ENTITIES:
        raise ApiProblem(422, "unknown_entity")
    if len(records) > MAX_RECORDS:
        raise ApiProblem(413, "too_many_records")
    counts = {"created": 0, "updated": 0, "unchanged": 0}
    with transaction.atomic():
        SyncRun.objects.get_or_create(run=run, defaults={"token": token})
        keys = [item["key"] for item in records]
        known = {
            row.key: row
            for row in RawRecord.objects.select_for_update().filter(
                base=token.base, entity=entity, key__in=keys
            )
        }
        fresh, changed, seen = [], [], []
        for item in records:
            digest = _hash(json.dumps(item["data"], sort_keys=True, ensure_ascii=False))
            row = known.get(item["key"])
            if row is None:
                row = RawRecord(
                    base=token.base,
                    entity=entity,
                    key=item["key"],
                    payload=item["data"],
                    content_hash=digest,
                    seen_run=run,
                )
                known[item["key"]] = row  # ключ повторился в запросе: берём первую запись
                fresh.append(row)
                counts["created"] += 1
            elif row.pk is None:
                continue
            elif row.content_hash != digest or row.gone:
                row.payload, row.content_hash, row.seen_run, row.gone = (
                    item["data"],
                    digest,
                    run,
                    False,
                )
                changed.append(row)
                counts["updated"] += 1
            else:
                seen.append(row.pk)
                counts["unchanged"] += 1
        RawRecord.objects.bulk_create(fresh)
        RawRecord.objects.bulk_update(
            changed, ["payload", "content_hash", "seen_run", "gone", "fetched_at"]
        )
        RawRecord.objects.filter(pk__in=seen).update(seen_run=run)
        if fresh or changed:
            SyncRun.objects.filter(run=run).update(changes=F("changes") + len(fresh) + len(changed))
    return counts


def _window_day(value: str) -> str:
    """День начала окна: «ГГГГ-ММ-ДД». Иначе bad_window."""
    try:
        return date.fromisoformat(value).isoformat()
    except TypeError, ValueError:
        raise ApiProblem(422, "bad_window") from None


def _refuse_empty(token: ConnectorToken, run: str, complete: list[str]) -> None:
    """Прогон не принёс ни 1 товара или ни 1 строки остатка, хотя их было много: CRM оставляет
    прежние, иначе весь каталог исчезает, а каждый товар становится «нет в наличии» (D-245)."""
    for entity in NEVER_EMPTY:
        if entity not in complete:
            continue
        rows = RawRecord.objects.filter(base=token.base, entity=entity, gone=False)
        if rows.filter(seen_run=run).exists() or rows.count() < EMPTY_FROM:
            continue
        sync, _ = SyncRun.objects.get_or_create(run=run, defaults={"token": token})
        sync.stats = {"refused": entity}
        sync.save(update_fields=["stats"])
        raise ApiProblem(409, "onec_empty")


def finish(*, token: ConnectorToken, run: str, complete: list[str], apply, windows=None,
           read=None, request=None) -> dict:  # fmt: skip
    """Закрывает прогон: помечает пропавшие записи и строит таблицы системы.

    complete — сущности, которые коннектор прочитал целиком. Только для них запись,
    которой нет в прогоне, считается пропавшей. windows — сущности, прочитанные за окно:
    пропавшей считается только запись с датой внутри окна (S58). apply — функция модуля,
    который строит свои таблицы из сырого слоя. Она получает функцию чтения payloads.
    read — чтение глазами коннектора (S63): режим, запросы к 1С, время, самый долгий ответ.
    """
    windows = windows or {}
    if any(entity not in ENTITIES for entity in complete):
        raise ApiProblem(422, "unknown_entity")
    if any(entity not in WINDOW_FIELDS for entity in windows):
        raise ApiProblem(422, "unknown_entity")
    days = {entity: _window_day(value) for entity, value in windows.items()}
    _refuse_empty(token, run, complete)
    with transaction.atomic():
        _lock_build()
        sync, _ = SyncRun.objects.select_for_update().get_or_create(
            run=run, defaults={"token": token}
        )
        # Пропажа — только в базе ключа: прогон второй базы не видит записей официальной.
        mine = RawRecord.objects.filter(base=token.base, gone=False)
        gone = mine.filter(entity__in=complete).exclude(seen_run=run).update(gone=True)
        for entity, day in days.items():
            # Дата 1С — строка «ГГГГ-ММ-ДДTчч:мм:сс»: строки этого вида сравниваются как даты.
            field = f"payload__{WINDOW_FIELDS[entity]}__gte"
            window = mine.filter(entity=entity, **{field: day})
            gone += window.exclude(seen_run=run).update(gone=True)
        stats = {"gone": gone, "raw": RawRecord.objects.filter(gone=False).count()}
        # Прогон ничего не изменил и таблицы не отстают: сборка не нужна (T15, чтение каждые
        # 15 минут). Иначе сборка, и все прогоны до неё считаются собранными.
        behind = SyncRun.objects.filter(changes__gt=F("built_changes")).exists()
        if gone == 0 and not behind:
            stats["skipped"] = True
        else:
            stats.update(apply(payloads))
            SyncRun.objects.filter(changes__gt=F("built_changes")).update(
                built_changes=F("changes")
            )
        if read:
            stats["read"] = read
        sync.stats = stats
        sync.finished_at = timezone.now()
        # Только эти поля: счётчики изменений меняет запрос выше и ingest.
        sync.save(update_fields=["stats", "finished_at"])
    record("onec.sync_finished", request=request, obj=sync, data={"connector": token.name, **stats})
    return stats


def rebuild_tables(apply) -> dict | None:
    """Строит таблицы системы из сырого слоя заново. 1С функция не читает.

    Запуск: при старте сервера. После обновления версии новый код строит таблицы
    из старых записей. Пустой сырой слой: функция ничего не меняет и отдаёт None.
    """
    with transaction.atomic():
        _lock_build()
        if not RawRecord.objects.filter(gone=False).exists():
            return None
        stats = apply(payloads)
    record("onec.tables_rebuilt", data=stats)
    return stats


def _lock_build():
    """Замок: 2 сборки таблиц не идут в 1 время."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [BUILD_LOCK])


def payloads(entity: str, base: str = Base.MAIN) -> Iterator[dict]:
    """Живые записи сущности базы 1С из сырого слоя. Модули читают 1С только этой функцией."""
    rows = RawRecord.objects.filter(base=base, entity=entity, gone=False).order_by("key")
    return (row.payload for row in rows.iterator(chunk_size=1000))


# Обмен с 1С (S47; D-187): задание изменений идёт каждые 5 минут. Законченного прогона базы
# нет дольше 15 минут (3 пропуска) — «стоит»; прогон без конца дольше часа — «прервался».
EXCHANGE_LATE_MINUTES = 15
EXCHANGE_BROKEN_HOURS = 1
EXCHANGE_STATES = ("ok", "late", "broken", "never")
_WORST = {"ok": 0, "late": 1, "broken": 2}


def _base_state(runs, now) -> dict | None:
    """Состояние 1 базы по её прогонам. Нет законченных прогонов — None."""
    last = runs.order_by("-started_at", "-id").first()
    if last is None:
        return None
    if last.finished_at is None and last.started_at < now - timedelta(hours=EXCHANGE_BROKEN_HOURS):
        return {"state": "broken", "at": last.started_at}
    # Прогон идёт: состояние — по последнему законченному прогону.
    done = runs.exclude(finished_at=None).order_by("-finished_at", "-id").first()
    if done is None:
        return None
    late = done.finished_at < now - timedelta(minutes=EXCHANGE_LATE_MINUTES)
    return {"state": "late" if late else "ok", "at": done.finished_at}


def exchange_state(now=None) -> dict:
    """Состояние чтения 1С: ok, late, broken или never, время и база (D-187).

    Каждая база с действующим ключом считается отдельно: стоит вторая база — «стоит», хотя
    официальная читается. Отдаёт худшую базу."""
    now = now or timezone.now()
    found = []
    for base, runs in _base_runs().items():
        state = _base_state(runs, now)
        if state is not None:
            found.append({**state, "base": base})
    if not found:
        return {"state": "never", "at": None, "base": None}
    # Худшее состояние; при равных — база, которая молчит дольше.
    return max(found, key=lambda row: (_WORST[row["state"]], -row["at"].timestamp()))


# Раздел «1С» консоли (S63): последние прогоны, ключи коннектора, нагрузка на 1С.
OVERVIEW_RUNS = 20


def _read(run: SyncRun) -> dict:
    return run.stats.get("read") or {}


def _run_row(run: SyncRun, now) -> dict:
    read = _read(run)
    if run.finished_at is not None:
        state = "done"
    elif run.stats.get("refused"):
        state = "refused"
    elif run.started_at < now - timedelta(hours=EXCHANGE_BROKEN_HOURS):
        state = "broken"
    else:
        state = "running"
    return {
        "run": run.run,
        "connector": run.token.name if run.token else "",
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "state": state,
        "mode": read.get("mode", ""),
        "requests": read.get("requests"),
        "read_seconds": read.get("seconds"),
        "slowest": read.get("slowest"),
        "records": read.get("records"),
        "changes": run.changes,
        "gone": run.stats.get("gone", 0),
        "built": bool(run.finished_at) and not run.stats.get("skipped", False),
    }


def _load(runs: list[SyncRun]) -> dict:
    """Нагрузка на 1С за срок: прогоны, запросы, время чтения, самый долгий ответ."""
    reads = [_read(run) for run in runs if _read(run)]
    return {
        "runs": len(runs),
        "measured": len(reads),
        "requests": sum(read.get("requests", 0) for read in reads),
        "read_seconds": round(sum(read.get("seconds", 0) for read in reads), 1),
        "slowest": max((read.get("slowest", 0) for read in reads), default=None),
    }


def overview(now=None) -> dict:
    """Состояние обмена для владельца: без данных 1С и без ключей, только числа и время."""
    now = now or timezone.now()
    recent = list(
        SyncRun.objects.select_related("token").order_by("-started_at", "-id")[:OVERVIEW_RUNS]
    )
    starts = [run.started_at for run in recent if run.finished_at is not None]
    gaps = [
        (newer - older).total_seconds() / 60
        for newer, older in zip(starts, starts[1:], strict=False)
    ]
    finished = SyncRun.objects.exclude(finished_at=None)
    day = list(finished.filter(started_at__gte=now - timedelta(days=1)))
    week = list(finished.filter(started_at__gte=now - timedelta(days=7)))
    limits = [_read(run).get("limit") for run in recent if _read(run).get("limit")]
    return {
        **exchange_state(now),
        "interval_minutes": round(median(gaps)) if gaps else None,
        "slow_limit": limits[0] if limits else None,
        "day": _load(day),
        "week": _load(week),
        "runs": [_run_row(run, now) for run in recent],
        "tokens": [
            {
                "id": token.id,
                "name": token.name,
                "base": token.base,
                "is_active": token.is_active,
                "created_at": token.created_at,
                "last_seen_at": token.last_seen_at,
            }
            for token in ConnectorToken.objects.order_by("-is_active", "name")
        ],
        # Склады 1С и их режим документов (S35, D-113).
        "warehouses": catalog.warehouses(),
        # Типы цен 1С и их назначение (D-336).
        "price_types": catalog.price_uses(),
    }


def set_warehouse_docs(*, warehouse_id: int, docs: str, request) -> None:
    """Режим документов склада 1С. Журнал пишет склад и новый режим."""
    row = catalog.set_warehouse_docs(warehouse_id, docs)
    record("onec.warehouse_docs", request=request, obj=row,
           data={"name": row.name, "docs": row.docs})  # fmt: skip


def set_price_use(*, price_type_id: int, use: str, request) -> None:
    """Назначение типа цен 1С. Журнал пишет тип и новое назначение."""
    row = catalog.set_price_use(price_type_id, use)
    record("onec.price_use", request=request, obj=row,
           data={"name": row.name, "price_use": row.use})  # fmt: skip


def issue_for_console(*, name: str, base: str = Base.MAIN, request) -> str:
    """Ключ коннектора базы 1С из консоли. Журнал пишет имя и базу, а не ключ; ключ владелец
    видит 1 раз."""
    name = name.strip()
    if not name:
        raise ApiProblem(422, "connector_name_required")
    if ConnectorToken.objects.filter(name=name).exists():
        raise ApiProblem(409, "connector_name_taken")
    plain = issue_token(name, base)
    token = ConnectorToken.objects.get(name=name)
    record("onec.token_issued", request=request, obj=token, data={"name": name, "base": base})
    return plain


def switch_off(*, token_id: int, request) -> None:
    """Отключает ключ коннектора: следующий запрос с ним получает 401."""
    token = ConnectorToken.objects.filter(id=token_id).first()
    if token is None:
        raise ApiProblem(404, "not_found")
    if token.is_active:
        token.is_active = False
        token.save(update_fields=["is_active"])
        record("onec.token_off", request=request, obj=token, data={"name": token.name})


# ---------- Запись в 1С (S10, D-121) ----------
# Коннектор взял задание и пропал: через RETAKE_MINUTES задание выдаётся снова. Повтор не даёт
# второго документа: коннектор сначала ищет документ задания в 1С по метке в комментарии.
RETAKE_MINUTES = 15
# Печатная форма созданного документа (S90): коннектор просит её столько часов после создания.
PRINT_HOURS = 24
WRITE_ERRORS = {
    "client_not_in_onec",
    "product_not_in_onec",
    "no_sample",
    "no_contract",
    "closed_period",
    "onec_refused",
    "no_bank_account",
    "bill_not_published",
}


def sale_task(order_id: int, base: str = Base.MAIN) -> WriteTask | None:
    """Последнее задание накладной заказа в базе 1С base (T43)."""
    return WriteTask.sales.filter(order_id=order_id, base=base).first()


def bill_task(order_id: int, base: str) -> WriteTask | None:
    """Последнее задание счёта на оплату заказа в базе 1С base (T88)."""
    return WriteTask.bills.filter(order_id=order_id, base=base).first()


def bill_client(file_id: int) -> str:
    """Покупатель 1С, на которого CRM выписала счёт из файла. Файл положил человек — пусто."""
    task = WriteTask.bills.filter(file_id=file_id).first()
    return task.payload.get("client", "") if task else ""


def sale_view(task: WriteTask | None) -> dict | None:
    if task is None:
        return None
    return {
        "base": task.base,
        "status": task.status,
        "number": task.onec_number,
        "posted": task.posted,
        "error": task.error,
        "error_text": task.error_text,
        "created_at": task.created_at,
        "done_at": task.done_at,
    }


def queue_sale(*, order_id: int, payload: dict, user, request=None, base: str = Base.MAIN,
               print_form: bool = True) -> WriteTask:  # fmt: skip
    """Задание: создать в базе 1С base непроведённую реализацию по заказу. 1 документ на заказ
    в базе. print_form — форма документа ложится в заказ (своя база заказа, T43)."""
    with transaction.atomic():
        last = WriteTask.sales.select_for_update().filter(order_id=order_id, base=base).first()
        if last is not None and last.status in (WriteTask.Status.QUEUED, WriteTask.Status.TAKEN):
            raise ApiProblem(409, "onec_sale_pending")
        if last is not None and last.status == WriteTask.Status.DONE:
            if not is_deleted(last):
                raise ApiProblem(409, "onec_sale_exists")
            # Бухгалтерия удалила документ в 1С: место занимает новый (D-304).
            last.status, last.error = WriteTask.Status.FAILED, "onec_deleted"
            last.save(update_fields=["status", "error"])
        try:
            with transaction.atomic():
                task = WriteTask.sales.create(order_id=order_id, base=base, payload=payload,
                                              print_form=print_form, created_by=user)  # fmt: skip
        except IntegrityError as problem:  # второе нажатие в ту же секунду
            raise ApiProblem(409, "onec_sale_pending") from problem
    record("onec.sale_queued", actor=user, request=request, obj=task,
           data={"order": order_id, "base": base,
                 "lines": len(payload.get("lines", []))})  # fmt: skip
    return task


def queue_bill(*, order_id: int, payload: dict, user, request=None, base: str) -> WriteTask:
    """Задание: создать в базе 1С base счёт на оплату по заказу (T88). Форма ложится в заказ.

    Прежние счета остаются в 1С: проводок у них нет. Ждать обмена может только 1 счёт заказа."""
    try:
        with transaction.atomic():
            task = WriteTask.bills.create(doc=WriteTask.Doc.BILL, order_id=order_id, base=base,
                                          payload=payload, created_by=user)  # fmt: skip
    except IntegrityError as problem:
        raise ApiProblem(409, "onec_bill_pending") from problem
    record("onec.bill_queued", actor=user, request=request, obj=task,
           data={"order": order_id, "base": base,
                 "lines": len(payload.get("lines", []))})  # fmt: skip
    return task


SALE_ENTITY = "Document_РеализацияТоваровУслуг"


def change_lines(order_id: int, base: str, lines: Callable[[], list[dict]]) -> None:
    """Новый состав в документах заказа, которые коннектор ещё не взял: накладная и счёт. Покупатель
    и остальное задание прежние."""
    with transaction.atomic():
        queued = WriteTask.objects.select_for_update().filter(
            order_id=order_id, base=base, status=WriteTask.Status.QUEUED
        )
        tasks = list(queued)
        fresh = lines() if tasks else []
        for task in tasks:
            task.payload = {**task.payload, "lines": fresh}
            task.save(update_fields=["payload"])


def papers_in_work(order_id: int) -> bool:
    """Накладная или счёт заказа ждут коннектора или уже у него."""
    busy = [WriteTask.Status.QUEUED, WriteTask.Status.TAKEN]
    return WriteTask.objects.filter(order_id=order_id, status__in=busy).exists()


def stop_print(order_id: int) -> None:
    """Состав заказа сменился: форму прежнего документа в заказ не кладём (D-304). Новую форму
    накладной CRM попросит, когда бухгалтерия исправит документ (T82), счёт создадут новый (T88)."""
    busy = (WriteTask.Status.TAKEN, WriteTask.Status.DONE)
    rows = WriteTask.objects.filter(order_id=order_id, status__in=busy)
    rows.update(reprint_at=None)
    rows.filter(file_id=None).update(print_form=False)


def look_task(task_id: int, token: ConnectorToken) -> WriteTask:
    """Созданный документ, на который коннектор посмотрел в 1С (T82). Внутри транзакции."""
    task = WriteTask.sales.select_for_update().filter(pk=task_id).first()
    if task is None:
        raise ApiProblem(404, "not_found")
    _same_base(token, task)
    if task.status != WriteTask.Status.DONE:
        raise ApiProblem(409, "task_not_done")
    return task


def sale_deleted(task: WriteTask) -> None:
    """Документа в 1С больше нет. Сырой слой узнаёт это сразу; снимут пометку — обмен вернёт."""
    key = {"base": task.base, "entity": SALE_ENTITY, "key": task.onec_ref}
    if not RawRecord.objects.filter(**key).update(gone=True):
        RawRecord.objects.create(**key, payload={"Ref_Key": task.onec_ref, "DeletionMark": True},
                                 gone=True)  # fmt: skip


def sale_fixed(task: WriteTask, lines: list[dict], *, print_form: bool) -> None:
    """Документ в 1С исправлен под нынешний состав заказа (T82). print_form — нужна новая форма."""
    task.payload = {**task.payload, "lines": lines}
    task.reprint_at = timezone.now() if print_form else None
    task.save(update_fields=["payload", "reprint_at"])


# Задание сняла сама CRM или бухгалтерия в 1С. Это не отказ 1С: нажимать кнопку никто не зовёт.
DROPPED = ("order_cancelled", "order_changed", "onec_deleted")


def drop_sales(order_id: int, why: str) -> int:
    """Накладная и счёт, которые 1С ещё не создала, не нужны: заказ отменён или снова черновик.
    Число снятых заданий."""
    waits = WriteTask.objects.filter(order_id=order_id, status=WriteTask.Status.QUEUED)
    return waits.update(status=WriteTask.Status.FAILED, error=why, done_at=timezone.now())


def is_deleted(task: WriteTask) -> bool:
    """Документ задания удалили или пометили на удаление в 1С. Знаем после обмена."""
    row = RawRecord.objects.filter(base=task.base, entity=SALE_ENTITY, key=task.onec_ref).first()
    return row is not None and (row.gone or bool(row.payload.get("DeletionMark")))


def alive_sales(order_ids) -> dict[int, list[WriteTask]]:
    """Накладные заказов, которые CRM создала и в 1С не удалили: заказ → задания обеих баз.

    Документ, которого обмен ещё не принёс, считается живым."""
    tasks = list(WriteTask.sales.filter(status=WriteTask.Status.DONE,
                                        order_id__in=list(order_ids)))  # fmt: skip
    seen = RawRecord.objects.filter(entity=SALE_ENTITY, key__in=[row.onec_ref for row in tasks])
    dead = {(row.base, row.key) for row in seen if row.gone or row.payload.get("DeletionMark")}
    found: dict[int, list[WriteTask]] = {}
    for task in tasks:
        if (task.base, task.onec_ref) not in dead:
            found.setdefault(task.order_id, []).append(task)
    return found


def take_tasks(token: ConnectorToken) -> list[dict]:
    """Задания для коннектора: новые и взятые давно, но без ответа.

    Коннектор берёт накладные, счета и печать только базы своего ключа (T43, D-171): с документами —
    обе базы, без документов — вторая. Акты сверки — только официальная база (D-165)."""
    edge = timezone.now() - timedelta(minutes=RETAKE_MINUTES)
    mine = WriteTask.objects.filter(base=token.base)
    with transaction.atomic():
        open_ = Q(status=WriteTask.Status.QUEUED) | Q(
            status=WriteTask.Status.TAKEN, taken_at__lt=edge
        )
        rows = list(mine.select_for_update().filter(open_).order_by("id")[:20])
        now = timezone.now()
        for task in rows:
            task.status, task.taken_at = WriteTask.Status.TAKEN, now
            task.save(update_fields=["status", "taken_at"])
    tasks = [{"id": task.pk, "kind": task.doc, **task.payload} for task in rows]
    # Печать (S90): созданный документ без файла в заказе. Сбой печати даёт повтор сам.
    since = timezone.now() - timedelta(hours=PRINT_HOURS)
    first = Q(file_id__isnull=True, print_form=True, done_at__gte=since)
    unprinted = mine.filter(first | Q(reprint_at__gte=since), status=WriteTask.Status.DONE)
    unprinted = unprinted.order_by("id")[:20]
    tasks += [{"id": task.pk, "kind": "print", "doc": task.doc, "ref": task.onec_ref,
               "number": task.onec_number} for task in unprinted]  # fmt: skip
    return tasks + (_take_acts() if token.base == Base.MAIN else [])


def busy_orders() -> list[int]:
    """Заказы, чей документ 1С создаёт сейчас: файл придёт сам. Обмен стоит дольше
    EXCHANGE_LATE_MINUTES — заказа здесь нет: документ положит человек."""
    edge = timezone.now() - timedelta(minutes=EXCHANGE_LATE_MINUTES)
    alive = (WriteTask.Status.QUEUED, WriteTask.Status.TAKEN)
    rows = WriteTask.objects.filter(status__in=alive, created_at__gte=edge)
    return list(rows.values_list("order_id", flat=True).distinct())


def refused_sales() -> list[int]:
    """Заказы, по которым 1С отказала и нового задания нет: накладной не будет, пока человек не
    исправит причину и не нажмёт кнопку ещё раз."""
    alive = WriteTask.sales.filter(order_id=OuterRef("order_id"), base=OuterRef("base")).exclude(
        status=WriteTask.Status.FAILED
    )
    rows = WriteTask.sales.filter(~Exists(alive), status=WriteTask.Status.FAILED)
    rows = rows.exclude(error__in=DROPPED)
    return list(rows.order_by("order_id").values_list("order_id", flat=True).distinct())


def refused_bills() -> list[int]:
    """Заказы, в чьём последнем счёте 1С отказала: счёта не будет, пока его не попросят снова."""
    later = WriteTask.bills.filter(order_id=OuterRef("order_id"), pk__gt=OuterRef("pk"))
    rows = WriteTask.bills.filter(~Exists(later), status=WriteTask.Status.FAILED)
    return list(rows.exclude(error__in=DROPPED).values_list("order_id", flat=True))


def done_sales(order_ids) -> dict[int, WriteTask]:
    """Созданные коннектором документы официальной базы по заказам: заказ → задание со ссылкой
    1С. Сверка CRM и 1С (A-033) сверяет заказы с документами с официальной базой."""
    rows = WriteTask.sales.filter(status=WriteTask.Status.DONE, base=Base.MAIN,
                                  order_id__in=list(order_ids))  # fmt: skip
    return {task.order_id: task for task in rows}


def numbered(text: str, doc: str = WriteTask.Doc.SALE) -> dict[int, str]:
    """Заказы, чей документ 1С имеет такой номер: заказ → номер накладной или счёта. Номер
    называют и целиком — «00000004770», и коротко — «4770» (T62, круг 100)."""
    raw = re.sub(r"^\D*№\s*", "", text)
    if not raw:
        return {}
    same = Q(onec_number__iexact=raw)
    number = record_number(text)
    if number:
        same |= Q(onec_number__regex=rf"^\D*0*{int(number)}$")
    rows = WriteTask.objects.filter(same, doc=doc, status=WriteTask.Status.DONE).order_by("id")
    return dict(rows.values_list("order_id", "onec_number"))


def sale_orders(refs) -> dict[str, int]:
    """Заказы по документам 1С, которые создал коннектор (T10): ссылка 1С → заказ. Ссылка
    второй базы — с меткой базы (ledger.qualified): ссылки 2 баз не связаны (T43)."""
    wanted = {ref for ref in refs if ref}
    raw = {ledger.split_ref(ref)[1] for ref in wanted}
    rows = WriteTask.sales.filter(status=WriteTask.Status.DONE, onec_ref__in=raw)
    found = ((ledger.qualified(base, ref), order) for base, ref, order in
             rows.values_list("base", "onec_ref", "order_id"))  # fmt: skip
    return {ref: order for ref, order in found if ref in wanted}


def draft_files() -> dict[int, str]:
    """Файлы заказа с формой документа коннектора, который товар не списал: файл → ссылка 1С с
    меткой базы. Это черновик (S90) и документ, который в 1С удалили (D-304). Такой файл не снимает
    резерв, пока документ не проведён."""
    dead = RawRecord.objects.filter(
        Q(gone=True) | Q(payload__DeletionMark=True),
        base=OuterRef("base"), entity=SALE_ENTITY, key=OuterRef("onec_ref"),
    )  # fmt: skip
    made = Q(status=WriteTask.Status.DONE) & (Q(posted=False) | Exists(dead))
    rows = WriteTask.sales.filter(made | Q(error="onec_deleted"), file_id__isnull=False)
    fields = rows.values_list("file_id", "old_files", "base", "onec_ref")
    return {pk: ledger.qualified(base, ref) for file_id, old, base, ref in fields
            for pk in (file_id, *old)}  # fmt: skip


def print_order(task_id: int) -> int | None:
    """Заказ задания печати. Заказ блокируют раньше задания: в том же порядке, что и правка."""
    return WriteTask.objects.filter(pk=task_id).values_list("order_id", flat=True).first()


def print_task(task_id: int, token: ConnectorToken) -> WriteTask:
    """Задание, документ которого печатается в заказ (S90): только созданный документ.

    Вызывать внутри транзакции: строка задания блокируется до записи файла."""
    task = WriteTask.objects.select_for_update().filter(pk=task_id).first()
    if task is None:
        raise ApiProblem(404, "not_found")
    _same_base(token, task)
    if task.status != WriteTask.Status.DONE:
        raise ApiProblem(409, "task_not_done")
    # Пока коннектор печатал, состав заказа сменился: форма — на прежний (D-304).
    if task.file_id is None and not task.print_form and task.reprint_at is None:
        raise ApiProblem(409, "print_cancelled")
    return task


def set_print_file(task: WriteTask, file_id: int) -> None:
    if task.file_id:
        task.old_files = [*task.old_files, task.file_id]
    task.file_id, task.reprint_at = file_id, None
    task.save(update_fields=["file_id", "old_files", "reprint_at"])


def finish_task(token: ConnectorToken, task_id: int, *, ref: str = "", number: str = "",
                posted: bool = False, error: str = "", text: str = "",
                client: str = "") -> WriteTask:  # fmt: skip
    """Ответ коннектора: документ создан (ссылка, номер, проведён ли) или ошибка с кодом.

    Документ создан, а провести 1С не дала: text — причина, документ проводит бухгалтерия.
    client — контрагент, найденный по БИН или созданный (S92): клиент CRM получает ссылку,
    только если задание шло без неё."""
    if bool(ref) == bool(error):
        raise ApiProblem(422, "bad_result")
    if error and error not in WRITE_ERRORS:
        raise ApiProblem(422, "unknown_error")
    with transaction.atomic():
        task = WriteTask.objects.select_for_update().filter(pk=task_id).first()
        if task is None:
            raise ApiProblem(404, "not_found")
        _same_base(token, task)
        if task.status == WriteTask.Status.DONE and task.onec_ref == ref:
            return task  # повтор того же ответа
        if task.status != WriteTask.Status.TAKEN:
            raise ApiProblem(409, "task_not_taken")
        task.done_at = timezone.now()
        if ref:
            task.status, task.onec_ref, task.onec_number = WriteTask.Status.DONE, ref, number
            task.posted, task.error, task.error_text = posted, "", text[:500]
        else:
            task.status, task.error, task.error_text = WriteTask.Status.FAILED, error, text[:500]
        task.save()
        new = (task.payload or {}).get("client_new") or {}
        # Ссылка клиента CRM — контрагент официальной базы. Контрагент второй базы клиент
        # получает по БИН после обмена (ledger), а не из ответа коннектора (T43).
        linked = (bool(ref and client and new.get("id")) and task.base == Base.MAIN
                  and clients.set_onec_ref(new["id"], client))  # fmt: skip
    action = (
        ("onec.bill_done" if ref else "onec.bill_failed")
        if task.doc == WriteTask.Doc.BILL
        else ("onec.sale_done" if ref else "onec.sale_failed")
    )
    record(action, obj=task,
           data={"order": task.order_id, "token": token.name, "error": error,
                 "client_linked": linked})  # fmt: skip
    return task


def _main_only(token: ConnectorToken) -> None:
    """Ответ по акту сверки принимает только коннектор официальной базы: акты идут в неё."""
    if token.base != Base.MAIN:
        raise ApiProblem(403, "wrong_base")


def _same_base(token: ConnectorToken, task: WriteTask) -> None:
    """Ответ и печать по заданию принимает только коннектор базы задания (T43)."""
    if token.base != task.base:
        raise ApiProblem(403, "wrong_base")


# Акт сверки (A-031, D-165): период не длиннее 2 лет; код ошибки коннектора — из списка.
ACT_YEARS = 2
ACT_ERRORS = {"client_not_in_onec", "no_organization", "closed_period", "onec_refused"}


def _years_before(day: date, years: int) -> date:
    """Тот же день раньше на years лет. 29 февраля в обычный год — 28-е."""
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return day.replace(year=day.year - years, day=28)


def request_act(client_id: int, client_ref: str, start: date, end: date, *, user,
                request=None) -> ActTask:  # fmt: skip
    """Задание «акт сверки» для коннектора. Акт уже в работе — отдаёт его, второго нет."""
    today = timezone.localdate()
    if not client_ref:
        raise ApiProblem(422, "client_not_in_onec")
    if start > end or end > today or start < _years_before(end, ACT_YEARS):
        raise ApiProblem(422, "bad_period")
    alive = [ActTask.Status.QUEUED, ActTask.Status.TAKEN]
    try:
        with transaction.atomic():
            act = ActTask.objects.create(client_id=client_id, client_ref=client_ref, start=start,
                                         end=end, created_by=user)  # fmt: skip
    except IntegrityError:
        return ActTask.objects.get(client_id=client_id, status__in=alive)
    record("onec.act_queued", actor=user, request=request, obj=act,
           data={"client": client_id, "start": start.isoformat(),
                 "end": end.isoformat()})  # fmt: skip
    return act


def join_clients(source_id: int, target_id: int) -> None:
    """Слияние карточек: акт в работе есть у обеих, а в работе может быть 1. Акт убранной карточки
    закрыт с причиной: тот, кто его просил, увидит её на экране дня и запросит акт заново."""
    alive = ActTask.objects.filter(status__in=[ActTask.Status.QUEUED, ActTask.Status.TAKEN])
    if alive.filter(client_id=target_id).exists():
        alive.filter(client_id=source_id).update(
            status=ActTask.Status.FAILED, error="cards_merged", done_at=timezone.now()
        )


ACTS_SHOWN = 5


def acts_of(client_id: int, limit: int = ACTS_SHOWN) -> list[ActTask]:
    """Последние акты сверки клиента: новые первыми."""
    return list(ActTask.objects.filter(client_id=client_id).order_by("-id")[:limit])


ACT_NEWS_DAYS = 14


def act_news(user) -> list[ActTask]:
    """Ответы 1С по актам, которые просил этот человек и ещё не видел: экран дня (T62).

    Акт приходит через 5–15 минут: карточка клиента уже закрыта, а клиент акта ждёт."""
    since = timezone.now() - timedelta(days=ACT_NEWS_DAYS)
    return list(_answered_acts(user).filter(done_at__gte=since).order_by("done_at", "id")[:10])


def see_acts(user, client_id: int) -> None:
    """Человек открыл карточку клиента: ответы 1С по его актам он видит."""
    _answered_acts(user).filter(client_id=client_id).update(seen_at=timezone.now())


def _answered_acts(user):
    ready = (ActTask.Status.DONE, ActTask.Status.FAILED)
    return ActTask.objects.filter(created_by=user, seen_at=None, status__in=ready)


def _take_acts() -> list[dict]:
    """Акты для коннектора: новые и взятые давно, но без ответа (как задания записи)."""
    edge = timezone.now() - timedelta(minutes=RETAKE_MINUTES)
    with transaction.atomic():
        open_ = Q(status=ActTask.Status.QUEUED) | Q(status=ActTask.Status.TAKEN, taken_at__lt=edge)
        rows = list(ActTask.objects.select_for_update().filter(open_).order_by("id")[:20])
        now = timezone.now()
        for act in rows:
            act.status, act.taken_at = ActTask.Status.TAKEN, now
            act.save(update_fields=["status", "taken_at"])
    return [{"id": act.pk, "kind": "act", "client": act.client_ref, "start": act.start.isoformat(),
             "end": act.end.isoformat()} for act in rows]  # fmt: skip


def finish_act(token: ConnectorToken, act_id: int, *, number: str = "", name: str = "",
               data: bytes = b"", error: str = "", text: str = "") -> ActTask:  # fmt: skip
    """Ответ коннектора по акту: PDF формы 1С или код ошибки. Повтор готового акта — без записи."""
    if bool(data) == bool(error):
        raise ApiProblem(422, "bad_result")
    if error and error not in ACT_ERRORS:
        raise ApiProblem(422, "unknown_error")
    if data and not data.startswith(b"%PDF-"):
        raise ApiProblem(422, "attachment_type")
    _main_only(token)
    path = files.save("acts", name, data) if data else ""
    try:
        with transaction.atomic():
            act = ActTask.objects.select_for_update().filter(pk=act_id).first()
            if act is None:
                raise ApiProblem(404, "not_found")
            if act.status == ActTask.Status.DONE:
                if path:
                    files.remove(path)
                return act  # повтор того же ответа
            if act.status != ActTask.Status.TAKEN:
                raise ApiProblem(409, "task_not_taken")
            act.done_at = timezone.now()
            if data:
                act.status, act.onec_number, act.name, act.path = (ActTask.Status.DONE, number,
                                                                    name, path)  # fmt: skip
                act.size, act.digest = len(data), hashlib.sha256(data).hexdigest()
            else:
                act.status, act.error, act.error_text = ActTask.Status.FAILED, error, text[:500]
            act.save()
    except Exception:
        if path:
            files.remove(path)
        raise
    record("onec.act_done" if data else "onec.act_failed", obj=act,
           data={"client": act.client_id, "token": token.name, "error": error,
                 "size": len(data)})  # fmt: skip
    return act


def act_file(client_id: int, act_id: int) -> tuple[str, str]:
    """Файл готового акта клиента: путь и имя. Чужой клиент или акт без файла — 404."""
    act = ActTask.objects.filter(pk=act_id, client_id=client_id, status=ActTask.Status.DONE).first()
    if act is None or not act.path:
        raise ApiProblem(404, "not_found")
    return act.path, act.name
