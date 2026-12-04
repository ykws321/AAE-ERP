"""Связь CRM с сайтом (D-145): CRM ходит на сайт, сайт в CRM не ходит.

Ключ сайта лежит в хранилище ключей (site_key). Тот же ключ стоит в секрете SITE_KEY сайта.
Ключ идёт только в заголовок Authorization. В журнал и в ответ API ключ не идёт.
"""

import json
import urllib.error
import urllib.request

from apps.vault import service as vault

TIMEOUT = 20
MAX_ANSWER = 2_000_000
# Своя подпись запроса: защита Cloudflare не пускает подпись Python-urllib (ошибка 1010, W02).
USER_AGENT = "AAE-CRM/1.0 (+https://almatyagroexport.kz)"


class SiteError(Exception):
    """Обмен с сайтом не прошёл. code идёт в ответ API и в состояние раздела."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def call(base: str, method: str, path: str, *, body=None, data: bytes | None = None,
         content_type: str = "application/json") -> dict:  # fmt: skip
    """Запрос к маршруту /api/crm/* сайта. Ответ — словарь JSON сайта."""
    if not base:
        raise SiteError("site_url_missing")
    key = vault.get("site_key")
    if not key:
        raise SiteError("site_key_missing")
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode()
    request = urllib.request.Request(base.rstrip("/") + path, data=data, method=method)
    request.add_header("Authorization", f"Bearer {key}")
    request.add_header("User-Agent", USER_AGENT)
    request.add_header("Accept", "application/json")
    if data is not None:
        request.add_header("Content-Type", content_type)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:  # noqa: S310
            raw = answer.read(MAX_ANSWER)
    except urllib.error.HTTPError as problem:
        raise SiteError(_code(problem.code)) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise SiteError("site_unreachable") from None
    try:
        found = json.loads(raw or b"{}")
    except ValueError:
        raise SiteError("site_bad_answer") from None
    if not isinstance(found, dict):
        raise SiteError("site_bad_answer")
    return found


def _code(status: int) -> str:
    if status == 401:
        return "site_key_wrong"
    if status == 403:
        return "site_blocked"
    if status == 503:
        return "site_key_not_set"
    if status == 413:
        return "site_too_large"
    if status == 404:
        return "site_not_found"
    return "site_refused"
