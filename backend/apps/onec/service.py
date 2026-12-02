"""Связь с 1С: приём записей от коннектора в сырой слой.

Коннектор читает 1С и шлёт записи сюда. 1С остаётся главной книгой учёта:
этот модуль в 1С не пишет.
"""

import hashlib
import json
import secrets
from collections.abc import Iterator
from datetime import date, timedelta

from django.db import connection, transaction
from django.db.models import F
from django.utils import timezone

from apps.audit.service import record
from config.errors import ApiProblem

from .models import ConnectorToken, RawRecord, SyncRun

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
}
# Поле даты сущности, которую коннектор читает за окно: запись за окном не пропала.
WINDOW_FIELDS = {
    "Document_РеализацияТоваровУслуг": "Date",
    "AccumulationRegister_РеализацияТМЗ": "Period",
    "Document_ВозвратТоваровОтПокупателя": "Date",
    "Document_ПоступлениеТоваровУслуг": "Date",
}


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def issue_token(name: str) -> str:
    """Создаёт ключ коннектора и отдаёт его 1 раз. База хранит только хеш."""
    plain = secrets.token_urlsafe(32)
    ConnectorToken.objects.create(name=name, token_hash=_hash(plain))
    return plain


def check_token(plain: str) -> ConnectorToken | None:
    token = ConnectorToken.objects.filter(token_hash=_hash(plain), is_active=True).first()
    if token is not None:
        token.last_seen_at = timezone.now()
        token.save(update_fields=["last_seen_at"])
    return token


def ingest(*, token: ConnectorToken, run: str, entity: str, records: list[dict]) -> dict:
    """Кладёт записи в сырой слой. Повтор того же запроса ничего не меняет."""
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
            for row in RawRecord.objects.select_for_update().filter(entity=entity, key__in=keys)
        }
        fresh, changed, seen = [], [], []
        for item in records:
            digest = _hash(json.dumps(item["data"], sort_keys=True, ensure_ascii=False))
            row = known.get(item["key"])
            if row is None:
                row = RawRecord(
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
    except (TypeError, ValueError):
        raise ApiProblem(422, "bad_window") from None


def finish(*, token: ConnectorToken, run: str, complete: list[str], apply, windows=None,
           request=None) -> dict:  # fmt: skip
    """Закрывает прогон: помечает пропавшие записи и строит таблицы системы.

    complete — сущности, которые коннектор прочитал целиком. Только для них запись,
    которой нет в прогоне, считается пропавшей. windows — сущности, прочитанные за окно:
    пропавшей считается только запись с датой внутри окна (S58). apply — функция модуля,
    который строит свои таблицы из сырого слоя. Она получает функцию чтения payloads.
    """
    windows = windows or {}
    if any(entity not in ENTITIES for entity in complete):
        raise ApiProblem(422, "unknown_entity")
    if any(entity not in WINDOW_FIELDS for entity in windows):
        raise ApiProblem(422, "unknown_entity")
    days = {entity: _window_day(value) for entity, value in windows.items()}
    with transaction.atomic():
        _lock_build()
        sync, _ = SyncRun.objects.select_for_update().get_or_create(
            run=run, defaults={"token": token}
        )
        gone = (
            RawRecord.objects.filter(entity__in=complete, gone=False)
            .exclude(seen_run=run)
            .update(gone=True)
        )
        for entity, day in days.items():
            # Дата 1С — строка «ГГГГ-ММ-ДДTчч:мм:сс»: строки этого вида сравниваются как даты.
            field = f"payload__{WINDOW_FIELDS[entity]}__gte"
            gone += (
                RawRecord.objects.filter(entity=entity, gone=False, **{field: day})
                .exclude(seen_run=run)
                .update(gone=True)
            )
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


def payloads(entity: str) -> Iterator[dict]:
    """Живые записи сущности из сырого слоя. Модули читают 1С только этой функцией."""
    rows = RawRecord.objects.filter(entity=entity, gone=False).order_by("key")
    return (row.payload for row in rows.iterator(chunk_size=1000))


# Обмен с 1С (S47): чтение старше суток — «давно»; прогон без конца дольше часа — «прервался».
EXCHANGE_LATE_HOURS = 24
EXCHANGE_BROKEN_HOURS = 1
EXCHANGE_STATES = ("ok", "late", "broken", "never")


def exchange_state(now=None) -> dict:
    """Состояние чтения 1С для бухгалтера: ok, late, broken или never и время последнего прогона."""
    now = now or timezone.now()
    last = SyncRun.objects.order_by("-started_at", "-id").first()
    if last is None:
        return {"state": "never", "at": None}
    if last.finished_at is None:
        if last.started_at < now - timedelta(hours=EXCHANGE_BROKEN_HOURS):
            return {"state": "broken", "at": last.started_at}
        # Прогон идёт: состояние — по последнему законченному прогону.
        last = SyncRun.objects.exclude(finished_at=None).order_by("-finished_at", "-id").first()
        if last is None:
            return {"state": "never", "at": None}
    late = last.finished_at < now - timedelta(hours=EXCHANGE_LATE_HOURS)
    return {"state": "late" if late else "ok", "at": last.finished_at}
