"""Агент общения: настройка, черновик, жёсткие правила, правка менеджера, запрос к модели."""

import io
import json
import urllib.error
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.agent import llm, prompt, rules, runner, service
from apps.agent.models import Draft, Policy
from apps.audit.models import AuditLog
from apps.channels.models import Channel, Dialog, Member, Message
from apps.clients.models import Client
from apps.vault import service as vault

from .conftest import do_login, post_json

AGENT = "/api/v1/agent"
KEY = "sk-test-key-that-must-stay-secret"
REPLY = "Здравствуйте, Айгуль! Какой объём глазури вам нужен в месяц?"


@pytest.fixture
def world(make_user):
    users = {
        "m1": make_user(email="m1@example.kz", role=Role.MANAGER, first_name="Тимур"),
        "m2": make_user(email="m2@example.kz", role=Role.MANAGER),
        "head": make_user(email="head@example.kz", role=Role.SALES_HEAD),
        "boss": make_user(email="boss@example.kz", role=Role.PLATFORM_OWNER),
    }
    channel = Channel.objects.create(code="wa1", title="Номер Тимура", state="working")
    Member.objects.create(channel=channel, user=users["m1"])
    card = Client.objects.create(name="Пекарня Колос", name_key="пекарня колос", city="Алматы")
    Client.objects.create(name="Чужой Клиент Секрет", name_key="чужой клиент секрет")
    dialog = Dialog.objects.create(channel=channel, chat_id="77011112233@s.whatsapp.net",
                                   title="Айгуль", phone="+77011112233", client=card)  # fmt: skip
    return {**users, "channel": channel, "dialog": dialog}


class FakeModel:
    def __init__(self):
        self.calls = []
        self.answer = json.dumps({"action": "draft", "text": REPLY, "note": "Новый лид"})
        self.error = None

    def __call__(self, system, user, *, model, key, max_tokens=700, effort=""):
        self.calls.append({"system": system, "user": user, "model": model, "key": key})
        if self.error:
            raise llm.LlmError(self.error)
        return llm.Answer(self.answer, 900, 40)


@pytest.fixture
def model(monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr(service.llm, "complete", fake)
    return fake


@pytest.fixture
def ready(world, model):
    """Черновики включены, ключ задан."""
    Policy.objects.update_or_create(pk=1, defaults={"drafts_on": True, "intro": "Айгерим"})
    vault.set_value("ai_key", KEY, actor=world["boss"])
    return world


def say(world, text, *, direction="in", minutes=0, **fields):
    world["n"] = world.get("n", 0) + 1
    fields.setdefault("status", "sent" if direction == "out" else "received")
    return Message.objects.create(
        dialog=world["dialog"], remote_id=f"M-{world['n']}", direction=direction,
        origin="client" if direction == "in" else "phone", text=text,
        sent_at=timezone.now() + timedelta(minutes=minutes), **fields,
    )  # fmt: skip


def login(client, user):
    client.logout()
    do_login(client, email=user.email)


def url(world):
    return f"{AGENT}/dialogs/{world['dialog'].pk}/draft"


# --- Настройка -------------------------------------------------------------------------


def test_drafts_are_off_until_the_platform_owner_turns_them_on(client, world, model):
    say(world, "Здравствуйте, нужна глазурь")
    login(client, world["m1"])
    start = client.get(f"{AGENT}/policy").json()
    assert start == {"drafts_on": False, "intro": "", "model": "claude-sonnet-5-5",
                     "effort": "medium", "daily_limit": 200, "key_set": False, "calls_today": 0,
                     "work_from": "09:00", "work_to": "18:00", "work_days": "12345",
                     "wait_minutes": 3, "prices_on": False, "price_type_id": None,
                     "price_types": [], "foreign_types": [],
                     "bare_types": [],
                     "handoff_text": "Спасибо! Передаю ваш вопрос менеджеру. "
                                     "Он ответит вам в рабочее время."}  # fmt: skip
    off = post_json(client, url(world))
    assert (off.status_code, off.json()) == (409, {"error": "drafts_off"})
    assert post_json(client, f"{AGENT}/policy", {"drafts_on": True}).status_code == 403
    login(client, world["head"])
    assert post_json(client, f"{AGENT}/policy", {"drafts_on": True}).status_code == 403
    assert "console.agent" not in client.get("/api/v1/me").json()["actions"]
    assert not Policy.objects.get().drafts_on

    login(client, world["boss"])
    body = {"drafts_on": True, "intro": "  Айгерим,  помощник ", "daily_limit": 50}
    saved = post_json(client, f"{AGENT}/policy", body).json()
    assert (
        saved["drafts_on"] and saved["intro"] == "Айгерим, помощник" and saved["daily_limit"] == 50
    )
    log = AuditLog.objects.get(action="agent.policy_changed")
    assert set(log.data) == {"drafts_on", "intro", "daily_limit"} and log.actor == world["boss"]
    post_json(client, f"{AGENT}/policy", body)  # те же значения: записи в журнале нет
    assert AuditLog.objects.filter(action="agent.policy_changed").count() == 1
    assert post_json(client, f"{AGENT}/policy", {"model": "claude-haiku-5-5"}).json()["model"] == (
        "claude-haiku-5-5"
    )
    for bad, code in (
        ({"model": "bad model!"}, "bad_model"),
        ({"daily_limit": 0}, "bad_limit"),
        ({"daily_limit": 5001}, "bad_limit"),
        ({"intro": "х" * 201}, "too_long"),
    ):
        answer = post_json(client, f"{AGENT}/policy", bad)
        assert (answer.status_code, answer.json()) == (422, {"error": code})
    assert Policy.objects.get().daily_limit == 50 and model.calls == []


# --- Черновик --------------------------------------------------------------------------


def test_agent_writes_a_draft_from_one_dialog_only(client, ready, model):
    say(ready, "Добрый день", direction="out", minutes=-3)
    say(ready, "Здравствуйте, нужна глазурь", minutes=-2)
    last = say(ready, "", minutes=-1, kind="voice", transcript="Примерно 200 кг в месяц")
    login(client, ready["m1"])
    assert client.get(url(ready)).json() == {"draft": None}
    answer = post_json(client, url(ready))
    assert answer.status_code == 200
    draft = answer.json()["draft"]
    assert (draft["status"], draft["text"], draft["note"]) == ("ready", REPLY, "Новый лид")
    assert draft["message_id"] == last.pk and draft["reason"] == ""
    assert client.get(url(ready)).json()["draft"]["id"] == draft["id"]

    call = model.calls[0]
    assert call["key"] == KEY and call["model"] == "claude-sonnet-5-5"
    whole = call["system"] + call["user"]
    assert KEY not in whole  # ключ идёт в заголовок запроса, а не в текст
    assert "Чужой Клиент Секрет" not in whole  # агент видит только своего клиента
    assert (
        "Не пиши, что ты человек" in call["system"]
        and "Поле «Представление»: Айгерим" in (call["system"])
    )
    assert "Пекарня Колос" in call["user"] and "Алматы" in call["user"]
    lines = call["user"].split("# Переписка")[1]
    assert "Компания: Добрый день" in lines and "Клиент: Здравствуйте, нужна глазурь" in lines
    assert "Клиент: [голосовое] Примерно 200 кг в месяц" in lines
    assert lines.index("Добрый день") < lines.index("нужна глазурь") < lines.index("200 кг")

    saved = Draft.objects.get()
    assert (saved.tokens_in, saved.tokens_out, saved.model) == (900, 40, "claude-sonnet-5-5")
    assert saved.asked_by == ready["m1"]
    log = AuditLog.objects.get(action="agent.draft_made")
    assert log.data == {"draft": saved.pk, "status": "ready", "reason": "", "redo": False}
    assert REPLY not in json.dumps(log.data, ensure_ascii=False)
    assert client.get(f"{AGENT}/policy").json()["calls_today"] == 1


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Это бот?", "asks_bot"),
        ("Вы человек или программа", "asks_bot"),
        ("Бот па?", "asks_bot"),
        ("Дайте, пожалуйста, менеджера", "asks_human"),
        ("Можно без накладной?", "documents"),
        ("Сделаете скидку на 500 кг?", "money"),
        ("Дадите отсрочку?", "money"),
        ("В партии брак, верните деньги", "money"),
        ("Товар пришёл с плесенью", "complaint"),
        ("Хочу пожаловаться на водителя", "complaint"),
        ("Я на вас пожалуюсь", "complaint"),
        ("Мука заплесневела", "complaint"),
        ("Подам в суд", "complaint"),
        ("Половину партии забраковали", "complaint"),
        ("Можно подешевле?", "money"),
        ("Какой у нас долг?", "money"),
        ("Сверьте долги за ноябрь", "money"),
        ("Есть ли у нас задолженность?", "money"),
    ],
)
def test_human_topics_go_to_the_manager_without_the_model(client, world, model, text, reason):
    Policy.objects.update_or_create(pk=1, defaults={"drafts_on": True})  # ключа модели нет
    say(world, text)
    login(client, world["m1"])
    draft = post_json(client, url(world)).json()["draft"]
    assert (draft["status"], draft["reason"], draft["text"]) == ("handoff", reason, "")
    assert model.calls == [] and Draft.objects.get().tokens_out == 0


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Жеңілдік бар ма?", "money"),
        ("Женилдик бар ма", "money"),
        ("Арзан болмай ма", "money"),
        ("Қарызға бересіз бе", "money"),
        ("карызга бересиз бе", "money"),
        ("Ақшаны қайтарыңыз", "money"),
        ("акшаны кайтарыныз", "money"),
        ("Бөліп төлеуге бола ма", "money"),
        ("болип толеуге бола ма", "money"),
        ("Кейін төлесем бола ма", "money"),
        ("Алдын ала төлем керек пе", "money"),
        ("Құжатсыз бола ма", "documents"),
        ("кужатсыз бола ма", "documents"),
        ("накладнойсыз берiнiзшi", "documents"),
        ("Чексіз алайын", "documents"),
        ("Шотсыз бола ма", "documents"),
        ("келисимшартсыз алайык", "documents"),
        ("НДС-сіз қанша", "documents"),
        ("Сіз ботсыз ба?", "asks_bot"),
        ("сиз ботпысыз", "asks_bot"),
        ("Ботпа?", "asks_bot"),
        ("Бұл робот па", "asks_bot"),
        ("Сіз роботсыз ба", "asks_bot"),
        ("Сіз бот емессіз бе", "asks_bot"),
        ("сиз адаммысыз", "asks_bot"),
        ("Тірі адам жауап берсін", "asks_bot"),
        ("Сіз адамсыз ба", "asks_bot"),
        ("Тірі адам бар ма", "asks_bot"),
        ("Менеджермен сөйлескім келеді", "asks_human"),
        ("менеджер керек", "asks_human"),
        ("Менеджер маған керек", "asks_human"),
        ("Менеджерге қосыңыз", "asks_human"),
        ("директорды шакырыныз", "asks_human"),
        ("Адаммен сойлесейин", "asks_human"),
        ("Шағымым бар", "complaint"),
        ("шагымым бар", "complaint"),
        ("Тауарда ақау бар", "complaint"),
        ("Мерзімі өтіп кеткен", "complaint"),
        ("Ұн бұзылған", "complaint"),
        ("Наннын бети когерип кетти", "complaint"),
    ],
)
def test_kazakh_topics_go_to_the_manager_in_any_letters(text, reason):
    """Клиент пишет по-казахски и русскими буквами: «кужатсыз», «женилдик» (T62, круг 108).
    Агент отвечал на такое сам: правило знало слово только с казахскими буквами."""
    assert rules.handoff_reason(text) == reason


def test_kazakh_question_about_the_price_takes_the_price_skill():
    for text in ("Бағасы қандай", "багасы кандай", "Қанша тұрады", "канша турады", "Сколько стоит"):
        assert runner.asks_price(text), text
    for text in ("Кунжут бар ма", "Сәлеметсіз бе"):
        assert not runner.asks_price(text), text


def test_a_sticker_is_not_a_question_to_the_model(client, world, model):
    Policy.objects.update_or_create(pk=1, defaults={"drafts_on": True})
    say(world, "Стикер")
    login(client, world["m1"])
    draft = post_json(client, url(world)).json()["draft"]
    assert (draft["status"], draft["reason"]) == ("handoff", "no_text")
    assert model.calls == []


def test_ordinary_questions_do_not_trigger_the_rules():
    calm = (
        "Здравствуйте, нужна глазурь 200 кг",
        "Работаете в субботу?",
        "Сколько стоит фундук",
        "Нужна работа с документами: накладная и счёт",
        "Заботливый робототехник",
        # Слово внутри другого слова — не тема: 7 из 8 передач на пробной базе были такими.
        "Пришлите счёт, пожалуйста",
        "Пожалуйста, 5 мешков кунжута",
        "Пожалуй, возьму 2 коробки",
        "Как долго ждать доставку?",
        "Подолгу ждём машину, поторопите водителя",
        "Нужен сосуд для глазури",
        "Мука II сорта есть?",  # римская цифра — не «ии»
        "Сәлеметсіз бе, кунжут бар ма?",
        "Маған 5 қап ұн керек",
        "Жеткізу қанша күн?",
        "Жауап қайтарыңызшы",  # «ответьте», а не «верните»
        "Много работ, перезвоню",
    )
    for text in calm:
        assert rules.handoff_reason(text) == "", text
    for good in (REPLY, "Уточню у менеджера и вернусь к вам сегодня."):
        assert not rules.unsafe(good)
    wrong = (
        "Я не бот, я менеджер Айгерим",
        "С вами говорит человек",
        "Цена 1 500 тг за 1 кг",
        "Это будет 2000 тенге",
        "Можем отправить без накладной",
    )
    for bad in wrong:
        assert rules.unsafe(bad), bad


def test_message_without_text_and_model_decisions(client, ready, model):
    say(ready, "", kind="image")
    login(client, ready["m1"])
    draft = post_json(client, url(ready)).json()["draft"]
    assert (draft["status"], draft["reason"]) == ("handoff", "no_text") and model.calls == []

    say(ready, "Какие у вас условия доставки в Бишкек?", minutes=1)
    model.answer = json.dumps({"action": "handoff", "text": "", "note": "Нужны условия доставки"})
    draft = post_json(client, url(ready)).json()["draft"]
    assert (draft["status"], draft["reason"], draft["note"]) == (
        "handoff", "model", "Нужны условия доставки",
    )  # fmt: skip
    # Модель решила передать диалог: её текст клиенту система не берёт.
    model.answer = json.dumps({"action": "handoff", "text": "Уточню и вернусь", "note": ""})
    draft = post_json(client, url(ready)).json()["draft"]
    assert (draft["status"], draft["reason"], draft["text"]) == ("handoff", "model", "")
    for unsafe in ("Цена 1 500 тг за 1 кг.", "Я не бот, с вами говорит человек."):
        model.answer = json.dumps({"action": "draft", "text": unsafe})
        draft = post_json(client, url(ready)).json()["draft"]
        assert (draft["status"], draft["reason"], draft["text"]) == ("handoff", "unsafe", "")
    model.answer = json.dumps({"action": "draft", "text": "  "})
    assert post_json(client, url(ready)).json()["draft"]["reason"] == "model"
    # Модель ответила не объектом JSON: текст идёт как черновик.
    model.answer = "Здравствуйте! Уточню у менеджера."
    draft = post_json(client, url(ready)).json()["draft"]
    assert (draft["status"], draft["text"]) == ("ready", "Здравствуйте! Уточню у менеджера.")
    model.answer = 'Вот ответ: {"action": "draft", "text": "Добрый день!"} конец'
    assert post_json(client, url(ready)).json()["draft"]["text"] == "Добрый день!"
    assert Draft.objects.filter(status__in=["ready", "handoff"]).count() == 1  # старые убраны


def test_agent_asks_for_a_transcript_of_a_voice_message(
    client, ready, model, monkeypatch, settings, tmp_path
):
    settings.MEDIA_ROOT = tmp_path
    (tmp_path / "voice.m4a").write_bytes(b"voice")
    voice = say(ready, "", kind="voice", media_path="voice.m4a", media_mime="audio/mp4")
    login(client, ready["m1"])
    # Службы расшифровки нет: диалог идёт человеку.
    draft = post_json(client, url(ready)).json()["draft"]
    assert (draft["status"], draft["reason"]) == ("handoff", "no_text") and model.calls == []
    heard = ("Нужен фундук 50 кг", 4.0, "own")
    monkeypatch.setattr(service.channels.transcribe, "to_text", lambda data, patient=False: heard)
    draft = post_json(client, url(ready)).json()["draft"]
    assert draft["status"] == "ready"
    assert "Клиент: [голосовое] Нужен фундук 50 кг" in model.calls[0]["user"]
    voice.refresh_from_db()
    assert voice.transcript == "Нужен фундук 50 кг"


def test_manager_asks_the_agent_to_redo_the_draft(client, ready, model):
    say(ready, "Здравствуйте, нужна глазурь")
    login(client, ready["m1"])
    first = post_json(client, url(ready)).json()["draft"]
    model.answer = json.dumps({"action": "draft", "text": "Добрый день! Какой объём?"})
    again = post_json(client, url(ready), {"instruction": "  Короче,  без имени "}).json()["draft"]
    assert again["id"] != first["id"] and again["text"] == "Добрый день! Какой объём?"
    assert again["instruction"] == "Короче, без имени"
    call = model.calls[1]["user"]
    assert (
        "# Правка менеджера\nКороче, без имени" in call and f"# Прошлый черновик\n{REPLY}" in call
    )
    assert "# Правка менеджера" not in model.calls[0]["user"]
    assert Draft.objects.get(pk=first["id"]).status == "dropped"
    assert AuditLog.objects.filter(action="agent.draft_made").latest("id").data["redo"] is True
    long = post_json(client, url(ready), {"instruction": "х" * 3001})
    assert (long.status_code, long.json()) == (422, {"error": "too_long"})

    assert post_json(client, url(ready) + "/drop").json() == {"draft": None}
    assert client.get(url(ready)).json() == {"draft": None}
    assert Draft.objects.filter(status="dropped").count() == 2
    assert AuditLog.objects.filter(action="agent.draft_dropped").count() == 1
    post_json(client, url(ready) + "/drop")
    assert AuditLog.objects.filter(action="agent.draft_dropped").count() == 1


def test_refusals_key_limit_model_errors_and_foreign_dialogs(client, ready, model):
    login(client, ready["m1"])
    nothing = post_json(client, url(ready))
    assert (nothing.status_code, nothing.json()) == (409, {"error": "nothing_to_answer"})
    # Клиент позвонил: звонок — не сообщение, агент на него не отвечает.
    say(ready, "", kind="call", call_state="missed", minutes=-1)
    nothing = post_json(client, url(ready))
    assert (nothing.status_code, nothing.json()) == (409, {"error": "nothing_to_answer"})
    assert Draft.objects.count() == 0
    say(ready, "Здравствуйте, нужна глазурь")
    login(client, ready["m2"])  # чужой номер
    assert post_json(client, url(ready)).status_code == 404
    assert client.get(url(ready)).status_code == 404
    assert post_json(client, url(ready) + "/drop").status_code == 404
    login(client, ready["m1"])

    for kind, code in (("auth", "ai_key_rejected"), ("busy", "ai_busy"), ("down", "ai_down"),
                       ("bad", "ai_down")):  # fmt: skip
        model.error = kind
        answer = post_json(client, url(ready))
        assert (answer.status_code, answer.json()) == (502, {"error": code})
    assert not Draft.objects.exists()
    model.error = None

    Policy.objects.update(daily_limit=1)
    assert post_json(client, url(ready)).status_code == 200
    full = post_json(client, url(ready))
    assert (full.status_code, full.json()) == (429, {"error": "agent_limit"})
    Draft.objects.update(tokens_out=0)  # передача без модели в лимит не входит
    assert post_json(client, url(ready)).status_code == 200
    Policy.objects.update(daily_limit=200)

    vault.clear("ai_key", actor=ready["boss"])
    missing = post_json(client, url(ready))
    assert (missing.status_code, missing.json()) == (409, {"error": "ai_key_missing"})
    Dialog.objects.update(is_personal=True)
    personal = post_json(client, url(ready))
    assert (personal.status_code, personal.json()) == (409, {"error": "personal_dialog"})


def test_draft_closes_when_the_employee_answers(client, ready, model):
    say(ready, "Здравствуйте, нужна глазурь", minutes=-5)
    login(client, ready["m1"])
    first = post_json(client, url(ready)).json()["draft"]
    # Клиент дописал сообщение: это не ответ компании, черновик остаётся.
    say(ready, "И фундук тоже", minutes=-4.5)
    assert client.get(url(ready)).json()["draft"]["id"] == first["id"]
    assert Draft.objects.get(pk=first["id"]).status == "ready"
    # Ответ стоит в очереди номера или не ушёл: клиент его не получил, черновик остаётся.
    waiting = say(ready, "Здравствуйте! Какой объём нужен?", direction="out", minutes=-4,
                  status="queued")  # fmt: skip
    for status in ("queued", "pending", "failed", "unsure"):
        Message.objects.filter(pk=waiting.pk).update(status=status)
        assert client.get(url(ready)).json()["draft"]["id"] == first["id"], status
    Message.objects.filter(pk=waiting.pk).update(status="delivered")
    assert client.get(url(ready)).json() == {"draft": None}
    used = Draft.objects.get(pk=first["id"])
    assert (used.status, used.final_text, used.edited) == (
        "used", "Здравствуйте! Какой объём нужен?", True,
    )  # fmt: skip
    again = post_json(client, url(ready))  # последнее сообщение — ответ компании
    assert again.json() == {"error": "nothing_to_answer"}

    say(ready, "200 кг", minutes=-3)
    second = post_json(client, url(ready)).json()["draft"]
    say(ready, f"  {REPLY} ", direction="out", minutes=-2)
    client.get(url(ready))
    same = Draft.objects.get(pk=second["id"])
    assert same.status == "used" and same.edited is False

    # Личный диалог: система стирает сообщения, а вместе с ними черновики.
    say(ready, "Спасибо", minutes=-1)
    post_json(client, url(ready))
    post_json(client, f"/api/v1/chat/dialogs/{ready['dialog'].pk}/personal", {"personal": True})
    assert not Draft.objects.exists() and not Message.objects.exists()


# --- Запрос к модели -------------------------------------------------------------------


class FakeHttp:
    def __init__(self, answer):
        self.answer, self.requests = answer, []

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        if isinstance(self.answer, int):
            raise urllib.error.HTTPError(request.full_url, self.answer, "x", {}, io.BytesIO(b"{}"))
        if isinstance(self.answer, Exception):
            raise self.answer
        return io.BytesIO(json.dumps(self.answer).encode())


def test_model_request_and_its_errors(monkeypatch, settings):
    good = {"content": [{"type": "text", "text": " Привет "}, {"type": "tool_use"}],
            "usage": {"input_tokens": 12, "output_tokens": 6}}  # fmt: skip
    http = FakeHttp(good)
    monkeypatch.setattr(llm.urllib.request, "urlopen", http)
    answer = llm.complete("правила", "вопрос", model="claude-sonnet-5-5", key=KEY)
    assert (answer.text, answer.tokens_in, answer.tokens_out) == ("Привет", 12, 6)
    request = http.requests[0]
    assert request.full_url == "https://api.anthropic.com/v1/messages" == settings.AI_URL
    headers = {name.lower(): value for name, value in request.header_items()}
    assert headers["x-api-key"] == KEY and headers["anthropic-version"] == "2023-06-01"
    body = json.loads(request.data)
    # Размышление модели идёт в max_tokens: к длине ответа система прибавляет запас.
    assert body == {"model": "claude-sonnet-5-5", "max_tokens": 700 + llm.THINKING_ROOM,
                    "system": "правила",
                    "messages": [{"role": "user", "content": "вопрос"}]}  # fmt: skip
    # Уровень усилия идёт в output_config; неизвестное значение не уходит.
    llm.complete("s", "u", model="m", key=KEY, effort="low")
    assert json.loads(http.requests[-1].data)["output_config"] == {"effort": "low"}
    llm.complete("s", "u", model="m", key=KEY, effort="adaptive")
    assert "output_config" not in json.loads(http.requests[-1].data)
    assert KEY not in request.data.decode()
    cases = (
        (401, "auth"),
        (403, "auth"),
        (429, "busy"),
        (529, "busy"),
        (500, "down"),
        (400, "bad"),
        (urllib.error.URLError("x"), "down"),
        ({"content": []}, "bad"),
        (["x"], "bad"),
        # Ответ оборвался на пределе: обрезанный JSON дальше не идёт.
        (
            {"content": [{"type": "text", "text": '{"action": "dr'}], "stop_reason": "max_tokens"},
            "cut",
        ),
    )
    for reply, kind in cases:
        http.answer = reply
        with pytest.raises(llm.LlmError) as problem:
            llm.complete("s", "u", model="m", key=KEY)
        assert problem.value.kind == kind, reply


def test_prompt_marks_attachments_and_empty_messages(world):
    rows = [say(world, "", kind="image"), say(world, "Прайс", kind="file", minutes=1),
            say(world, "", minutes=2), say(world, "", kind="call", minutes=3)]  # fmt: skip
    text = prompt.user(dialog=world["dialog"], messages=rows, deal_facts={"stage": "new"},
                       instruction="", previous="")  # fmt: skip
    assert "Клиент: [фото]\n" in text and "Клиент: [файл] Прайс" in text
    assert text.count("Клиент: [звонок]\n") == 1
    assert "Клиент: [сообщение без текста]" in text and '"stage": "new"' in text
    assert "# Правка менеджера" not in text and "# Прошлый черновик" not in text
    assert "Поле «Представление»: пусто" in prompt.system("")
