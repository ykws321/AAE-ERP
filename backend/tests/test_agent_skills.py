"""Скиллы агента в базе (S73, D-137): версии текста, проба на 20 диалогах, свои скиллы агента."""

from pathlib import Path

from apps.agent import prompt, skillset
from apps.agent.models import Launch, Run, Skill, SkillVersion
from apps.audit.models import AuditLog

from .conftest import post_json
from .test_agent_launch import (  # noqa: F401
    AGENT,
    clock,
    gw,
    launch,
    login,
    model,
    say,
    work,
    world,
)

FILES = Path(skillset.__file__).parent / "skills"


def skill_id(code: str) -> int:
    skillset.seed()
    return Skill.objects.get(code=code).pk


def new_version(client, user, code: str, text: str) -> dict:
    login(client, user)
    made = post_json(client, f"{AGENT}/skills/{skill_id(code)}/versions",
                     {"text": text, "note": "Проба нового приветствия"})  # fmt: skip
    assert made.status_code == 200, made.content
    return made.json()["history"][0]


def test_files_become_version_1_and_a_new_version_waits_for_a_probe(client, world):  # noqa: F811
    listed = client.get(f"{AGENT}/skills")
    assert listed.status_code == 401  # без входа список не виден
    login(client, world["head"])
    items = {row["code"]: row for row in client.get(f"{AGENT}/skills").json()["items"]}
    assert set(items) == {path.stem for path in FILES.glob("aae-*.md")}
    assert (items["aae-voice"]["part"], items["aae-voice"]["active"]) == ("cross", 1)
    assert items["aae-price-stock"]["tasks"] == ["price"]
    voice = (FILES / "aae-voice.md").read_text(encoding="utf-8").strip()
    assert voice in prompt.system("")
    # РОП пишет версию 2. Рабочей остаётся версия 1: новая работает только после пробы.
    second = new_version(client, world["head"], "aae-voice", "# Голос компании\nВЕРСИЯ-2")
    assert (second["number"], second["active"], second["probe"]) == (2, False, None)
    assert "ВЕРСИЯ-2" not in prompt.system("") and voice in prompt.system("")
    refused = post_json(client, f"{AGENT}/skills/versions/{second['id']}/activate", {})
    assert refused.status_code == 403  # рабочей версию делает владелец платформы
    login(client, world["boss"])
    early = post_json(client, f"{AGENT}/skills/versions/{second['id']}/activate", {})
    assert (early.status_code, early.json()) == (409, {"error": "probe_not_done"})
    assert AuditLog.objects.filter(action="agent.skill_version").count() == 1
    # Пустой текст и чужая роль: правки нет.
    empty = post_json(client, f"{AGENT}/skills/{skill_id('aae-voice')}/versions", {"text": " "})
    assert (empty.status_code, empty.json()) == (422, {"error": "skill_text_required"})
    login(client, world["m1"])
    blocked = post_json(client, f"{AGENT}/skills/{skill_id('aae-voice')}/versions", {"text": "x"})
    assert blocked.status_code == 403
    assert SkillVersion.objects.filter(skill__code="aae-voice").count() == 2


def test_probe_of_20_dialogs_then_the_owner_makes_it_working(client, world, model, clock):  # noqa: F811
    launch("first_reply", "learn")  # обычный агент учится на рабочей версии
    version = new_version(client, world["head"], "aae-first-reply", "# Первый ответ\nПРОБА-2")
    started = post_json(client, f"{AGENT}/skills/versions/{version['id']}/probe",
                        {"task": "first_reply"})  # fmt: skip
    probe = started.json()["history"][0]["probe"]
    assert (probe["task"], probe["dialogs"], probe["of"], probe["state"]) == (
        "first_reply", 0, 20, "on")  # fmt: skip
    twice = post_json(client, f"{AGENT}/skills/versions/{version['id']}/probe",
                      {"task": "first_reply"})  # fmt: skip
    assert (twice.status_code, twice.json()) == (409, {"error": "probe_running"})
    row = Launch.objects.get(probe_id=version["id"])
    assert (row.function, row.volume, row.circle) == ("learn", 20, "all")
    # Карточку пробы правит только сама проба: 20 диалогов, обучение.
    login(client, world["boss"])
    edited = post_json(client, f"{AGENT}/launches/{row.pk}", {"function": "auto"})
    assert (edited.status_code, edited.json()) == (409, {"error": "probe_launch"})

    say("Здравствуйте, нужна глазурь")
    work(clock)
    # 2 набора скиллов — 2 запроса: проба видит версию 2, обычный агент — версию 1.
    systems = [call["system"] for call in model.calls]
    assert len(systems) == 2 and sum("ПРОБА-2" in text for text in systems) == 1
    shadow = Run.objects.get(launch=row)
    assert (shadow.status, shadow.probe_id) == ("shadow", version["id"])
    assert Run.objects.exclude(launch=row).get().probe_id is None

    for number in range(19):
        clock.step(minutes=1)
        say("Добрый день", jid=f"7701000{number:04d}@s.whatsapp.net")
        work(clock)
    row.refresh_from_db()
    assert (row.state, row.reason) == ("paused", "volume")
    login(client, world["boss"])
    made = post_json(client, f"{AGENT}/skills/versions/{version['id']}/activate", {})
    assert made.status_code == 200, made.content
    assert made.json()["active"] == 2
    row.refresh_from_db()
    assert row.state == "off"  # проба закрыта: версия 2 идёт во все ответы
    assert "ПРОБА-2" in prompt.system("")
    # Прежняя рабочая версия возвращается сразу, без новой пробы.
    first = made.json()["history"][1]
    assert (first["number"], first["was_active"]) == (1, True)
    back = post_json(client, f"{AGENT}/skills/versions/{first['id']}/activate", {})
    assert back.json()["active"] == 1 and "ПРОБА-2" not in prompt.system("")
    assert AuditLog.objects.filter(action="agent.skill_activated").count() == 2
    again = post_json(client, f"{AGENT}/skills/versions/{first['id']}/probe",
                      {"task": "first_reply"})  # fmt: skip
    assert (again.status_code, again.json()) == (409, {"error": "version_active"})


def test_own_skill_goes_only_to_the_agent_that_has_it(client, world, model, clock, monkeypatch):  # noqa: F811
    monkeypatch.setattr(skillset, "PROBE_DIALOGS", 1)
    login(client, world["head"])
    made = post_json(client, f"{AGENT}/skills",
                     {"title": " Сезон  праздников ", "text": "# Сезон\nСВОЙ-СКИЛЛ"})  # fmt: skip
    own = made.json()
    assert (own["part"], own["title"], own["active"], own["tasks"]) == (
        "own", "Сезон праздников", None, [])  # fmt: skip
    login(client, world["boss"])
    early = post_json(
        client,
        f"{AGENT}/launches",
        {"skill": "first_reply", "function": "draft", "skill_ids": [own["id"]]},
    )
    assert (early.status_code, early.json()) == (422, {"error": "bad_own_skill"})
    # Проба своего скилла на 1 диалоге (в тесте предел 1): ответ в стол со своим скиллом.
    login(client, world["head"])
    version = own["history"][0]["id"]
    post_json(client, f"{AGENT}/skills/versions/{version}/probe", {"task": "first_reply"})
    say("Здравствуйте")
    work(clock)
    assert "СВОЙ-СКИЛЛ" in model.calls[-1]["system"]
    login(client, world["boss"])
    assert post_json(client, f"{AGENT}/skills/versions/{version}/activate", {}).status_code == 200

    saved = post_json(client, f"{AGENT}/launches",
                      {"skill": "first_reply", "function": "learn", "name": "Агент сезона",
                       "skill_ids": [own["id"]]})  # fmt: skip
    assert saved.status_code == 200, saved.content
    body = saved.json()
    assert (body["name"], body["skills"], body["probe"]) == (
        "Агент сезона", [{"id": own["id"], "title": "Сезон праздников"}], None)  # fmt: skip
    plain = launch("first_reply", "learn")
    model.calls.clear()
    clock.step(minutes=5)
    say("Есть ли у вас начинки?", jid="77015550000@s.whatsapp.net")
    work(clock)
    systems = sorted(call["system"] for call in model.calls)
    assert len(systems) == 2 and sum("СВОЙ-СКИЛЛ" in text for text in systems) == 1
    assert Run.objects.filter(launch=plain).count() == 1
    assert AuditLog.objects.filter(action="agent.skill_created").count() == 1


def test_critical_probe_blocks_the_version(client, world, model, clock, monkeypatch):  # noqa: F811
    monkeypatch.setattr(skillset, "PROBE_DIALOGS", 1)
    working = launch("first_reply", "auto")
    version = new_version(client, world["head"], "aae-first-reply", "# Первый ответ\nПРОБА-3")
    post_json(client, f"{AGENT}/skills/versions/{version['id']}/probe", {"task": "first_reply"})
    say("Здравствуйте, нужна глазурь")
    work(clock)
    probed = Run.objects.get(probe_id=version["id"])
    answer = post_json(client, f"{AGENT}/runs/{probed.pk}/review", {"review": "critical"})
    assert answer.status_code == 200, answer.content
    assert answer.json()["probe"] == {"title": "Первый ответ", "number": 2}
    # Ошибка пробы — ошибка новой версии: рабочий запуск «сам» не встаёт на паузу.
    working.refresh_from_db()
    assert working.state == "on"
    login(client, world["boss"])
    board = client.get(f"{AGENT}/launches").json()["readiness"]
    first = next(row for row in board if row["skill"] == "first_reply")
    assert (first["shadow"], first["critical_last50"]) == (0, 0)  # проба не в готовности
    refused = post_json(client, f"{AGENT}/skills/versions/{version['id']}/activate", {})
    assert (refused.status_code, refused.json()) == (409, {"error": "probe_critical"})
