"""Состояние резервных копий в консоли платформы (T03, D-068)."""

import json
import shutil
from collections import namedtuple
from datetime import date, timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.backups import service

from .conftest import do_login

URL = "/api/v1/console/backup"


@pytest.fixture
def root(tmp_path, settings):
    settings.BACKUP_DIR = str(tmp_path)
    return tmp_path


GB = 1024**3


def room(monkeypatch, free):
    """Диск с таким свободным местом. Число — литералом: настоящий диск меняется сам."""
    usage = namedtuple("usage", "total used free")(100 * GB, 100 * GB - free, free)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: usage)


def copy(root, name, *, done=True):
    folder = root / name
    folder.mkdir()
    if done:
        (folder / "done").write_text("2026-12-01T02:30:00+05:00", encoding="utf-8")
    return folder


def status(root, **values):
    (root / "status.json").write_text(json.dumps(values), encoding="utf-8")


def stamp(moment):
    return timezone.localtime(moment).isoformat(timespec="seconds")


def test_off_without_a_folder(settings, tmp_path):
    settings.BACKUP_DIR = ""
    assert service.overview()["state"] == "off"
    settings.BACKUP_DIR = str(tmp_path / "no-such-folder")
    assert service.overview()["state"] == "off"


def test_none_before_the_first_copy(root):
    view = service.overview()
    assert (view["state"], view["copies"], view["last_ok_at"]) == ("none", 0, None)
    assert view["oldest_on"] is None
    copy(root, "2026-13-45_0230")  # такого дня нет: консоль открывается и без него
    assert (service.overview()["copies"], service.overview()["oldest_on"]) == (1, None)


def test_ok_counts_only_complete_copies(root, monkeypatch):
    room(monkeypatch, 50 * GB)
    now = timezone.now().replace(microsecond=0)
    for name in ("2026-11-29_0230", "2026-11-30_0230"):
        copy(root, name)
    copy(root, "2026-12-01_0230", done=False)  # без метки done: копия не полная
    copy(root, ".partial-2026-12-01_0231")
    copy(root, "копия-руками")
    status(
        root,
        ok=True,
        finished_at=stamp(now),
        name="2026-11-30_0230",
        error="",
        size=2048,
        last_ok_name="2026-11-30_0230",
        last_ok_at=stamp(now),
        keep=14,
    )
    assert service.copies(root) == ["2026-11-30_0230", "2026-11-29_0230"]
    assert service.overview(now) == {
        "state": "ok",
        "finished_at": now,
        "error": "",
        "last_ok_at": now,
        "last_ok_name": "2026-11-30_0230",
        "size": 2048,
        "copies": 2,
        "oldest_on": date(2026, 11, 29),
        "keep": 14,
        "disk": {"free": 50 * GB, "total": 100 * GB, "low": False},
    }


def test_troubles_name_a_full_disk_and_a_missing_copy(root, settings, monkeypatch):
    """D-246: диск кончается без звука, а консоль открывают редко."""
    now = timezone.now().replace(microsecond=0)
    status(root, ok=True, finished_at=stamp(now), last_ok_at=stamp(now), last_ok_name="")
    room(monkeypatch, 20 * GB)
    assert service.troubles(now) == []
    room(monkeypatch, 20 * GB - 1)
    assert service.troubles(now) == [{"kind": "disk", "free": 20 * GB - 1, "at": None}]
    later = now + timedelta(hours=27)
    assert [row["kind"] for row in service.troubles(later)] == ["disk", "backup"]
    room(monkeypatch, 50 * GB)
    assert service.troubles(later) == [{"kind": "backup", "free": None, "at": now}]
    status(root, ok=False, finished_at=stamp(now), error="crm_dump", last_ok_at=stamp(now))
    assert [row["kind"] for row in service.troubles(now)] == ["backup"]

    def silent(path):
        raise OSError("диск не отвечает")

    monkeypatch.setattr(shutil, "disk_usage", silent)
    assert service.overview(now)["disk"] is None
    settings.BACKUP_DIR = ""  # копии не настроены: в «Моём дне» пусто, говорит консоль
    assert service.troubles(now) == []


def test_stale_after_26_hours(root):
    made = timezone.now().replace(microsecond=0)
    status(root, ok=True, finished_at=stamp(made), last_ok_at=stamp(made), last_ok_name="")
    assert service.overview(made + service.STALE)["state"] == "ok"
    assert service.overview(made + service.STALE + timedelta(seconds=1))["state"] == "stale"
    status(root, ok=True)  # нет времени последней копии
    assert service.overview(made)["state"] == "stale"


def test_failed_copy_keeps_the_last_good_one(root):
    now = timezone.now().replace(microsecond=0)
    good = now - timedelta(days=1)
    status(
        root,
        ok=False,
        finished_at=stamp(now),
        error="crm_dump",
        last_ok_name="2026-11-30_0230",
        last_ok_at=stamp(good),
    )
    view = service.overview(now)
    assert (view["state"], view["error"]) == ("failed", "crm_dump")
    assert (view["last_ok_name"], view["last_ok_at"]) == ("2026-11-30_0230", good)


@pytest.mark.parametrize(
    "text",
    ["{не json", "[1, 2]", ""],
)
def test_unreadable_status(root, text):
    (root / "status.json").write_text(text, encoding="utf-8")
    view = service.overview()
    assert (view["state"], view["error"]) == ("failed", "status_unreadable")


def test_strange_values_do_not_reach_the_screen(root):
    status(
        root,
        ok="true",  # строка, не true: копия не считается целой
        error="<b>Ошибка</b>",
        size=-5,
        keep=True,
        last_ok_name="../../etc",
        last_ok_at="2026-12-01T02:30:00",  # время без пояса не читается
    )
    view = service.overview()
    assert (view["state"], view["error"]) == ("failed", "unknown")
    status(root, ok=False, error=["crm_dump"])
    assert service.overview()["error"] == "unknown"
    assert (view["size"], view["keep"], view["last_ok_name"], view["last_ok_at"]) == (
        0,
        0,
        "",
        None,
    )


@pytest.mark.django_db
def test_route_only_for_the_console(client, make_user, root):
    status(root, ok=True, last_ok_at=stamp(timezone.now()), last_ok_name="2026-12-01_0230")
    make_user(email="boss@example.kz", role=Role.PLATFORM_OWNER)
    make_user(email="dir@example.kz", role=Role.DIRECTOR)
    do_login(client, email="dir@example.kz")
    answer = client.get(URL)
    assert answer.status_code == 403
    client.logout()
    do_login(client, email="boss@example.kz")
    answer = client.get(URL)
    assert answer.status_code == 200
    assert answer.json()["state"] == "ok"
    assert answer.json()["last_ok_name"] == "2026-12-01_0230"
    assert set(answer.json()["disk"]) == {"free", "total", "low"}
