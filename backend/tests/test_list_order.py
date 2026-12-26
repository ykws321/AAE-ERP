"""Порядок строк (T62, круг 143): у списка он однозначный и понятный человеку."""

import ast
import re
from datetime import timedelta
from pathlib import Path

import pytest
from django.utils import timezone

from apps.accounts import service as accounts
from apps.accounts.models import Role
from apps.channels import service as channels
from apps.channels.models import Channel, Dialog, Message
from apps.clients.models import Client
from apps.deals import service as deals
from apps.deals.models import Deal

APPS = Path(__file__).resolve().parents[1] / "apps"
# Ключ в конце сортировки, который у 2 строк не совпадает.
SINGLE = re.compile(r"^'-?(\w+__)?(id|pk|\w+_id)'$")
# Почта сотрудника и номер версии внутри скилла — тоже единственные.
KNOWN = {"'email'", "'user__email'", "'-number'"}
# Первые строки по давности для служб: 2 задания с 1 микросекундой человеку безразличны.
FINE = {("jobs/service.py", "'-finished_at'")}


def _orders(node):
    """order_by, от которого взят срез: rows.order_by(…)[:5], rows.order_by(…).values()[:5]."""
    while True:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "order_by":
                return node
            node = node.func.value
        elif isinstance(node, ast.Attribute):
            node = node.value
        else:
            return None


def test_a_cut_list_has_one_order():
    """Срез списка без единственного ключа теряет и повторяет строки: у равных порядок случайный."""
    seen, loose = 0, []
    for path in APPS.rglob("*.py"):
        if "migrations" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice)):
                continue
            found = _orders(node.value)
            if found is None or not found.args or isinstance(found.args[-1], ast.Starred):
                continue
            seen += 1
            last, name = ast.unparse(found.args[-1]), path.relative_to(APPS).as_posix()
            if not SINGLE.match(last) and last not in KNOWN and (name, last) not in FINE:
                loose.append(f"{name}:{node.lineno} {last}")
    assert seen >= 25, seen
    assert not loose, loose


@pytest.mark.django_db
def test_deals_of_one_moment_keep_their_places(make_user):
    """Сделки, созданные загрузкой в 1 момент, не меняются местами после правки одной из них."""
    head = make_user(role=Role.SALES_HEAD)
    owner = make_user(email="m@example.test", role=Role.MANAGER)
    moment = timezone.now() - timedelta(days=2)
    made = []
    for number in range(6):
        buyer = Client.objects.create(name=f"Кафе {number}", name_key=f"кафе {number}")
        made.append(Deal.objects.create(client=buyer, owner=owner, funnel="new_client",
                                        stage="new", stage_at=moment))  # fmt: skip
    Deal.objects.update(due_at=moment)
    ids = [deal.pk for deal in made]
    for touched in (made[0], made[3]):
        # База переписывает изменённую строку в конец таблицы: без номера она уходила и в списке.
        Deal.objects.filter(pk=touched.pk).update(title="Правка")
        day = deals.my_day(head, scope="all")
        assert [deal.pk for deal in day["leads"]] == ids
        assert [deal.pk for deal in day["idle"]] == ids
        stage = next(row for row in deals.board(head, "new_client", scope="all")["stages"]
                     if row["code"] == "new")  # fmt: skip
        assert [deal.pk for deal in stage["deals"]] == ids


@pytest.mark.django_db
def test_people_in_access_stand_by_name(make_user):
    """«Доступы»: первым на экране имя, поэтому порядок по имени. Отключённые — в конце."""
    for email, first, last, works in [
        ("a@example.test", "Яна", "", True),
        ("c@example.test", "", "", True),
        ("d@example.test", "Әсем", "", True),
        ("z@example.test", "Асель", "Б", True),
        ("y@example.test", "Асель", "А", True),
        ("b@example.test", "Борис", "", False),
    ]:
        person = make_user(email=email, role=Role.MANAGER)
        person.first_name, person.last_name, person.is_active = first, last, works
        person.save()
    listed = [(user.first_name, user.last_name) for user in accounts.list_users()]
    assert listed == [
        ("Асель", "А"),
        ("Асель", "Б"),
        ("Әсем", ""),
        ("Яна", ""),
        ("", ""),
        ("Борис", ""),
    ]


@pytest.mark.django_db
def test_every_old_message_opens_once(make_user):
    """Переписка с телефона приходит позже: у старого сообщения номер больше. Лента стоит
    по времени, и «Показать старые» доходит до первого сообщения, каждое — 1 раз."""
    head = make_user(role=Role.SALES_HEAD)
    channel = Channel.objects.create(code="wa1", title="Номер", state="working")
    dialog = Dialog.objects.create(channel=channel, chat_id="1@s.whatsapp.net", title="Кафе")
    now = timezone.now()
    # Место во времени: сначала новые 60, потом старые 70. У каждых 3 сообщений время одно.
    places = [*range(70, 130), *range(70)]
    for place in places:
        Message.objects.create(dialog=dialog, remote_id=f"M-{place}", direction="in",
                               origin="client", text=str(place), status="received",
                               sent_at=now + timedelta(minutes=place // 3))  # fmt: skip
    seen, before = [], None
    for _ in range(10):
        _, page = channels.messages(head, dialog.pk, before=before)
        if not page:
            break
        seen = [message.pk for message in page] + seen
        before = page[0].pk
    in_time = list(dialog.messages.order_by("sent_at", "id").values_list("pk", flat=True))
    assert len(in_time) == 130
    assert seen == in_time
