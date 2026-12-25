"""Одна запись — 1 раз (T62, круг 109, D-334).

Связь оборвалась, и ответ не дошёл: заказ, счёт или сообщение клиенту уже записаны, а человек
нажимает ещё раз. Экран шлёт повтор с прежним ключом (web/src/api.ts), сервер его не выполняет."""

import re
from datetime import timedelta

from django.db import connection
from django.http import HttpResponse, JsonResponse
from django.utils import timezone

from .models import OnceKey

KEY = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
# Экран помнит ключ 10 минут (UNSURE_MS). Сутки — запас: таблица не растёт без предела.
KEEP = timedelta(days=1)
# Ответ этих разделов хранится, и повтор выглядит как обычный успех: окно закрывается, заказ
# открывается. В других разделах ответ бывает ключом, кодом или паролем: их не храним.
ANSWERS = tuple(f"/api/v1/{name}" for name in (
    "campaigns", "chat/dialogs", "chat/messages", "claims", "clients", "deals", "demand",
    "orders", "payments", "plans", "products", "prospects", "samples",
))  # fmt: skip
ANSWER_MAX = 64_000


def _key(request) -> str:
    """Ключ записи. В просмотре чужого экрана (S96) записи закрыты: ключ не нужен."""
    login = getattr(request, "login_session", None)
    if request.method != "POST" or login is None or login.view is not None:
        return ""
    key = request.headers.get("X-Once", "")
    return key if request.user.is_authenticated and KEY.fullmatch(key) else ""


def _answer(request, response) -> str:
    """Ответ, который можно отдать на повтор. Пусто — повтор узнает, что запись уже есть."""
    if not request.path.startswith(ANSWERS) or response.status_code != 200 or response.streaming:
        return ""
    if response.headers.get("Content-Type", "").split(";")[0] != "application/json":
        return ""
    return response.content.decode() if len(response.content) <= ANSWER_MAX else ""


def _lock(name: str) -> bool:
    """Замок «запись идёт». Его держит соединение с базой: сервер остановили посреди записи —
    база сняла замок сама, и то же нажатие проходит заново."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", [name])
        return cursor.fetchone()[0]


def _unlock(name: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", [name])


class OnceGuard:
    """После SessionGuard: ключ принадлежит тому, кто вошёл."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        key = _key(request)
        if not key:
            return self.get_response(request)
        name = f"once:{request.user.pk}:{key}"
        if not _lock(name):
            return JsonResponse({"error": "still_running"}, status=409)
        try:
            return self._write(request, key)
        finally:
            _unlock(name)

    def _write(self, request, key):
        row = OnceKey.objects.filter(user=request.user, key=key).first()
        if row:
            if row.answer:
                return HttpResponse(row.answer, content_type="application/json; charset=utf-8")
            return JsonResponse({"error": "already_done"}, status=409)
        user = request.user
        response = self.get_response(request)
        # Отказ и сбой ничего не записали: то же нажатие можно повторить.
        if response.status_code < 400:
            OnceKey.objects.create(user=user, key=key, answer=_answer(request, response))
        return response


def forget_old() -> None:
    OnceKey.objects.filter(at__lt=timezone.now() - KEEP).delete()
