"""Чужая служба ответила не так (T62, круг 62; D-232): связь оборвалась посреди ответа, в тексте
стоит знак, который база не хранит. Сервер здесь настоящий: подмена urlopen такой обрыв не
показывала."""

import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from apps.agent import llm
from apps.channels import elevenlabs, gateway, instagram, transcribe
from apps.telegram import bot
from apps.vault import service as vault
from apps.website import worker
from config import net

APPS = Path(__file__).parents[1] / "apps"
LINK = {"page_id": "1", "token": "t"}


@pytest.fixture
def outside(settings, db):
    """Служба на 127.0.0.1. reply: (статус, тело, оборвать ли ответ)."""

    class Service(BaseHTTPRequestHandler):
        reply = (200, b"{}", False)

        def _answer(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            status, body, cut = self.reply
            self.protocol_version = "HTTP/1.1"
            self.send_response(status)
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b"%x\r\n%s\r\n" % (len(body), body))
            if not cut:
                self.wfile.write(b"0\r\n\r\n")
            self.close_connection = True

        do_GET = do_POST = _answer

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Service)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    settings.GATEWAY_URL, settings.GATEWAY_KEY = url, "k"
    settings.META_URL = settings.AI_URL = settings.TELEGRAM_URL = url
    settings.ELEVENLABS_URL = settings.TRANSCRIBER_URL = url
    settings.TRANSCRIBER_KEY = "k"
    vault.set_value("site_key", "site-key-0123456789abcdef", actor=None)

    def stop():
        server.shutdown()
        server.server_close()
        thread.join()

    Service.url, Service.stop = url, staticmethod(stop)
    yield Service
    if thread.is_alive():
        stop()


# Каждая служба: запрос, её ошибка и код ошибки при обрыве.
CALLS = {
    "whatsapp": (lambda url: gateway.send_text("wa1", "1@s.whatsapp.net", "Да"),
                 gateway.GatewayError, None),
    "instagram": (lambda url: instagram.send_text(LINK, "2", "Да"),
                  instagram.InstagramError, "ig_down"),
    "сайт": (lambda url: worker.call(url, "GET", "/api/crm/leads"),
             worker.SiteError, "site_unreachable"),
    "модель": (lambda url: llm.complete("s", "u", model="m", key="k"), llm.LlmError, "ai_down"),
    "elevenlabs": (lambda url: elevenlabs.to_text(b"x", "k", timeout=5),
                   elevenlabs.Refused, "down"),
    "своя расшифровка": (lambda url: transcribe._own(b"x", patient=False, limit=5),
                         transcribe.TranscribeError, "down"),
    "telegram": (lambda url: bot.call("t", "getMe"), bot.BotError, "down"),
}  # fmt: skip


def code_of(problem):
    return getattr(problem, "code", None) or getattr(problem, "kind", None)


@pytest.mark.parametrize("name", CALLS)
def test_answer_cut_in_the_middle_is_a_lost_link(outside, name):
    """Обрыв посреди ответа — IncompleteRead, а это не OSError: он ронял задание."""
    call, error, code = CALLS[name]
    outside.reply = (200, b'{"ok": true, "text": "\xd0\xb4', True)
    with pytest.raises(error) as problem:
        call(outside.url)
    assert code_of(problem.value) == code


@pytest.mark.parametrize("name", CALLS)
def test_closed_service_is_a_lost_link(outside, name):
    """Служба не слушает порт: тот же код, что при обрыве."""
    call, error, code = CALLS[name]
    outside.stop()
    with pytest.raises(error) as problem:
        call(outside.url)
    assert code_of(problem.value) == code


def test_instagram_file_cut_in_the_middle(outside, monkeypatch):
    monkeypatch.setattr(instagram, "meta_file", lambda url: True)
    outside.reply = (200, b"half of a photo", True)
    with pytest.raises(instagram.InstagramError, match="ig_file"):
        instagram.download(outside.url)
    outside.reply = (200, b"whole photo", False)
    assert instagram.download(outside.url)[0] == b"whole photo"


@pytest.mark.parametrize("name", ["whatsapp", "instagram", "своя расшифровка"])
def test_refusal_cut_in_the_middle_is_still_a_refusal(outside, name):
    """Текст отказа читается отдельно: обрыв в нём не должен спрятать сам отказ."""
    call, error, _ = CALLS[name]
    outside.reply = (503, b'{"error": {"co', True)
    with pytest.raises(error):
        call(outside.url)


@pytest.mark.parametrize("body", [b"<html>", b'"x"', b"[1]", b'{"error": "text"}'])
def test_instagram_answer_of_another_kind(outside, body):
    for status in (200, 500):
        outside.reply = (status, body, False)
        with pytest.raises(instagram.InstagramError):
            instagram.send_text(LINK, "2", "Да")


@pytest.mark.parametrize("body", [b'{"key": {"id"', b"<html>"])
def test_accepted_whatsapp_message_is_not_sent_twice(outside, body, monkeypatch):
    """Шлюз ответил 200, но ответ не прочитать: сообщение могло уйти. Повтора нет."""
    outside.reply = (200, body, False)
    with pytest.raises(gateway.GatewayError) as problem:
        gateway.send_text("wa1", "1@s.whatsapp.net", "Да")
    assert problem.value.unsure is True


def test_too_big_answer_to_a_sent_message_is_unsure(outside):
    outside.reply = (200, b'{"x": "' + b"a" * 100 + b'"}', False)
    with pytest.raises(gateway.GatewayError) as problem:
        gateway._call("POST", "/message/sendText/wa1", {}, limit=50)
    assert problem.value.unsure is True


def test_signs_the_base_does_not_keep_are_removed(outside):
    outside.reply = (200, rb'{"leads": [{"comment": "\u0000\u0434\u0430 \ud83d"}]}', False)
    answer = worker.call(outside.url, "GET", "/api/crm/leads")
    assert answer == {"leads": [{"comment": "да ?"}]}


def test_dictionary_inside_the_words_of_the_model():
    assert net.embedded('Готово:\n{"say": "\\u0000да"}\nВсё.') == {"say": "да"}
    for text in ("", None, "нет словаря", "{не JSON}", "[1, 2]"):
        assert net.embedded(text) is None


def test_every_outside_answer_goes_through_one_rule():
    """Новый модуль со своим json.loads или без обрыва связи вернул бы обе ошибки."""
    own = {"backups/service.py", "website/content.py"}  # свои файлы на диске, а не чужой ответ
    files = [path for path in APPS.rglob("*.py") if "migrations" not in path.parts]
    callers = 0
    for path in files:
        text, name = path.read_text(encoding="utf-8"), path.relative_to(APPS).as_posix()
        assert name in own or "json.loads(" not in text, name
        if re.search(r"urlopen\(|_FILES\.open\(", text):
            callers += 1
            assert "net.LOST" in text, name
            assert not re.search(r"except [^:\n]*URLError, TimeoutError", text), name
    assert len(files) > 100 and callers == len(CALLS)
