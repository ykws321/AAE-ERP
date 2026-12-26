"""Границы местных суток (config/clock.py): 1 реализация для «сегодня» во всех модулях."""

from datetime import UTC, date, datetime
from typing import get_args

import pytest
from django.utils import timezone
from pydantic import AfterValidator

from config import clock
from config.api import api
from config.errors import ApiProblem

from . import test_channels as chat
from .test_channels import gateway_settings, gw, staff  # noqa: F401


def local(*parts):
    return timezone.make_aware(datetime(*parts))


def test_day_bounds_are_local_midnights(settings):
    settings.TIME_ZONE = "Asia/Almaty"
    late = local(2026, 12, 2, 23, 59)
    assert (clock.day_start(late), clock.day_end(late)) == (local(2026, 12, 2), local(2026, 12, 3))
    # Полночь — уже новые сутки.
    midnight = local(2026, 12, 3)
    assert (clock.day_start(midnight), clock.day_end(midnight)) == (midnight, local(2026, 12, 4))
    # Время в UTC: 20:00 UTC — это 01:00 следующего дня в Алматы (UTC+5).
    evening = datetime(2026, 12, 2, 20, 0, tzinfo=UTC)
    assert (clock.day_start(evening), clock.day_end(evening)) == (midnight, local(2026, 12, 4))


def test_a_day_of_another_age_is_refused():
    """«2026» набирают по цифре: 0002, 0020, 0202 приходят на сервер раньше (T62, круг 111)."""
    for fine in ("2000-01-01", "2026-12-25", "2099-12-31"):
        assert clock.read_day(fine) == date.fromisoformat(fine)
    for bad in ("0001-01-01", "0202-01-05", "1999-12-31", "2100-01-01", "9999-12-31", "20261-01-05",
                "05.12.2026", "", None, 20261225):  # fmt: skip
        with pytest.raises(ApiProblem) as caught:
            clock.read_day(bad)
        assert (caught.value.status, caught.value.code) == (422, "bad_date"), bad


def _days(kind, meta=()) -> list[bool]:
    """Каждая дата внутри типа запроса: проверяет ли её real_day."""
    if kind in (date, datetime):
        return [any(isinstance(one, AfterValidator) and one.func is clock.real_day for one in meta)]
    if hasattr(kind, "model_fields"):
        return [found for field in kind.model_fields.values()
                for found in _days(field.annotation, field.metadata)]  # fmt: skip
    if hasattr(kind, "__metadata__"):
        return _days(kind.__origin__, kind.__metadata__)
    return [found for part in get_args(kind) for found in _days(part)]


def test_every_day_of_a_request_is_checked():
    found = {}
    for prefix, router in api._routers:
        for path, view in router.path_operations.items():
            for operation in view.operations:
                days = [one for model in operation.models for one in _days(model)]
                if days:
                    found[f"{operation.methods[0]} {prefix}{path}"] = all(days)
    assert len(found) >= 9, sorted(found)
    assert [name for name, fine in found.items() if not fine] == []


def test_reports_and_plans_do_not_fall_on_a_half_typed_year(client, staff):  # noqa: F811
    chat.login(client, staff["head"])
    for url in ("/api/v1/reports/sales?day_from=0001-01-01&day_to=0001-01-02",
                "/api/v1/reports/clients?day_from=9999-12-30&day_to=9999-12-31",
                "/api/v1/payments/checks?day=0002-12-12"):  # fmt: skip
        answer = client.get(url)
        assert (answer.status_code, answer.json()) == (422, {"error": "bad_date"}), url
    answer = client.get("/api/v1/plans/0001-01-01")
    assert (answer.status_code, answer.json()) == (422, {"error": "bad_month"})
