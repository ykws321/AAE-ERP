"""Bot API Telegram: getMe, getUpdates, sendMessage. Модуль знает только HTTP.

Токен бота приходит аргументом из хранилища ключей. Токен стоит в адресе запроса:
адрес не попадает ни в журнал, ни в текст ошибки.
"""

import json
import urllib.error
import urllib.request

from django.conf import settings

TIMEOUT = 20


class BotError(Exception):
    """Telegram не выполнил запрос. kind: auth (токен не принят), blocked (чат закрыт для бота),
    down (сеть или служба), bad (ответ не по формату)."""

    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind


def call(token: str, method: str, params: dict | None = None):
    request = urllib.request.Request(
        f"{settings.TELEGRAM_URL}/bot{token}/{method}",
        method="POST",
        data=json.dumps(params or {}).encode(),
        headers={"content-type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310
            data = json.loads(response.read(1024 * 1024))
    except urllib.error.HTTPError as problem:
        kinds = {401: "auth", 404: "auth", 403: "blocked", 400: "blocked"}
        raise BotError(kinds.get(problem.code, "down")) from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise BotError("down") from None
    if not isinstance(data, dict) or not data.get("ok"):
        raise BotError("bad")
    return data.get("result")
