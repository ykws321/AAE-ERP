"""Состояние резервных копий в консоли платформы (T03, D-068)."""

import json
import shutil
from collections import namedtuple
from datetime import date, timedelta
from pathlib import Path

import pytest
from django.core.management import call_command
from django.db import connection
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.backups import service
from apps.campaigns.models import AutoMessage, Campaign, Chain, ChainRun, Recipient
from apps.channels.models import Channel, Dialog, Message
from apps.clients.models import Client
from apps.deals.models import Deal
from apps.jobs import service as jobs
from apps.jobs.models import Job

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


# ---------- Первый запуск после восстановления (D-361) ----------


def sequence(table):
    with connection.cursor() as cursor:
        cursor.execute("SELECT last_value FROM pg_sequences WHERE sequencename = %s", [table])
        return cursor.fetchone()[0]


@pytest.fixture
def mark(tmp_path, settings):
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.MEDIA_ROOT.mkdir()
    return settings.MEDIA_ROOT / ".restored"


@pytest.fixture
def dialog(db):
    channel = Channel.objects.create(code="sales", title="Продажи", mode="send", state="working")
    return Dialog.objects.create(channel=channel, chat_id="77000000001@s.whatsapp.net",
                                 client=Client.objects.create(name="Асель"))  # fmt: skip


def test_an_ordinary_start_changes_nothing(db, mark):
    AutoMessage.objects.create(kind="order_packed", text="Собран", enabled=True)
    assert service.after_restore() is None
    assert AutoMessage.objects.get().enabled is True
    assert not AuditLog.objects.filter(action="backups.restored").exists()


def test_restored_base_writes_to_no_one_by_itself(mark, dialog):
    """База вернулась во вчера: рассылка, автосообщение и очередь ушли бы клиентам второй раз."""
    now = timezone.now()
    campaign = Campaign.objects.create(name="Скидка", segment="active", text="Скидка",
                                       channel=dialog.channel, status="running")  # fmt: skip
    told, waits = (
        Recipient.objects.create(campaign=campaign, client=Client.objects.create(name=name),
                                 dialog_id=dialog.pk, state=state, due_at=now)
        for name, state in (("Аян", "sent"), ("Берик", "pending"))
    )  # fmt: skip
    AutoMessage.objects.create(kind="order_packed", text="Собран", enabled=True, enabled_at=now)
    queued, going, done = (
        dialog.messages.create(
            direction="out", kind="text", text="Да", status=state, sent_at=now, remote_id=state
        )
        for state in ("queued", "pending", "sent")
    )
    send = jobs.enqueue("channels.send", {"message": queued.pk}, key=f"send:{queued.pk}")
    answer = jobs.enqueue("agent.answer", {"dialog": dialog.pk}, key="answer")
    other = jobs.enqueue("channels.transcribe", {"message": 1}, key="voice")
    before = sequence("orders_order_id_seq") or 0
    jobs.beat(now - timedelta(days=1))  # отметка в копии
    mark.write_text("2026-12-26_0230\n", encoding="utf-8")

    call_command("after_restore")

    campaign.refresh_from_db()
    assert (campaign.status, campaign.finished_at is not None) == ("stopped", True)
    states = [Recipient.objects.get(pk=row.pk).state for row in (told, waits)]
    assert states == ["sent", "skipped"]
    assert AutoMessage.objects.get().enabled is False
    rows = [Message.objects.get(pk=row.pk) for row in (queued, going, done)]
    assert [row.status for row in rows] == ["unsure", "unsure", "sent"]
    assert [row.fail_code for row in rows] == ["send_unsure", "send_unsure", ""]
    assert [Job.objects.get(pk=job.pk).state for job in (send, answer, other)] == [
        "cancelled", "cancelled", "queued",
    ]  # fmt: skip
    # Время от копии до восстановления — не простой CRM (T102).
    jobs.beat(now)
    assert jobs.overview(now)["stood"] == []
    # Номер потерянного заказа уже у клиента и в 1С: новый заказ его не берёт.
    assert sequence("orders_order_id_seq") == before + 1000
    row = AuditLog.objects.get(action="backups.restored")
    assert row.data == {"copy": "2026-12-26_0230", "campaigns": 1, "autos": 1, "chains": 0,
                        "messages": 2}  # fmt: skip
    # Метка ушла: следующий запуск — обычный.
    assert not mark.exists()
    assert service.after_restore() is None
    assert AuditLog.objects.filter(action="backups.restored").count() == 1


def test_restored_chain_skips_only_the_steps_that_were_due(mark, dialog):
    now = timezone.now()
    steps = [{"day": day, "if": "always", "do": "task", "to": "owner", "text": f"Шаг {day}"}
             for day in (0, 3, 9)]  # fmt: skip
    chain = Chain.objects.create(name="Возврат", trigger="return", steps=steps, enabled=True,
                                 enabled_at=now)  # fmt: skip
    runs = []
    for step, days in ((1, 4), (1, 1), (2, 10)):
        client = Client.objects.create(name=f"Клиент {days}")
        deal = Deal.objects.create(client=client, funnel="return", stage_at=now)
        began = now - timedelta(days=days)
        runs.append(ChainRun.objects.create(chain=chain, client=client, deal=deal, step=step,
                                            started_at=began))  # fmt: skip
    mark.write_text("2026-12-26_0230", encoding="utf-8")
    assert service.after_restore()["chains"] == 1
    for run in runs:
        run.refresh_from_db()
    assert [(run.step, run.state) for run in runs] == [(2, "running"), (1, "running"), (3, "done")]
    assert [item["reason"] for item in runs[0].log] == ["restored"]
    assert runs[1].log == []
    chain.refresh_from_db()
    assert chain.enabled is False


def test_the_server_holds_mailings_before_it_starts():
    """Служба заданий ждёт здоровый сервер: остановка до gunicorn успевает раньше неё."""
    root = Path(__file__).resolve().parents[2]
    start = (root / "backend" / "Dockerfile").read_text(encoding="utf-8").split("CMD ")[1]
    order = [start.index(word) for word in ("migrate", "after_restore", "gunicorn")]
    assert order == sorted(order)
    script = (root / "ops" / "backups.sh").read_text(encoding="utf-8")
    assert f'mark="$MEDIA_DIR/{service.RESTORED}"' in script
