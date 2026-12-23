"""Большое тело запроса — только от того, кто вошёл (T62, D-241).

Django читает форму ещё до проверки входа: ищет в ней ключ CSRF. Без этого правила человек
без пароля слал бы 24 больших файла по капле и занял бы все места сервера."""

from django.contrib.auth import SESSION_KEY
from django.http import JsonResponse

# request_buffers в ops/Caddyfile: тело меньше Caddy берёт целиком сам и места не занимает.
BIG = 2_000_000
# Коннектор 1С входит не сессией, а ключом: его проверяют до чтения тела.
CONNECTOR = "/api/v1/onec/"


class BigBodyGuard:
    """После SessionMiddleware и до CsrfViewMiddleware."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        size = request.META.get("CONTENT_LENGTH") or ""
        if (
            size.isdigit()
            and int(size) > BIG
            and not request.path.startswith(CONNECTOR)
            and SESSION_KEY not in request.session
        ):
            return JsonResponse({"error": "unauthorized"}, status=401)
        return self.get_response(request)
