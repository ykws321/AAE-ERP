"""Общий вход API: знаки, которые база не хранит, в теле и в адресе запроса (T62, круг 61)."""

import json

from apps.accounts.models import Role
from apps.clients.models import Client

from .conftest import do_login

URL = "/api/v1/clients"


def test_signs_the_database_refuses_do_not_break_a_request(client, make_user):
    """Половина эмодзи и нулевой байт из чужого текста давали «Система не отвечает»."""
    make_user("m@example.kz", Role.MANAGER)
    do_login(client, "m@example.kz")
    body = {"name": "Проба\0 вход", "note": "Просил прайс \ud83d"}
    answer = client.post(URL, json.dumps(body), content_type="application/json")
    assert answer.status_code in (200, 201), answer.content
    card = Client.objects.get()
    assert (card.name, card.note) == ("Проба вход", "Просил прайс ?")
    found = client.get(URL, {"q": "Проба\0 вход"})
    assert [row["id"] for row in found.json()["items"]] == [card.pk]


def test_broken_json_is_still_a_bad_request(client, make_user):
    make_user("m@example.kz", Role.MANAGER)
    do_login(client, "m@example.kz")
    answer = client.post(URL, b'{"name": ', content_type="application/json")
    assert answer.status_code == 400
