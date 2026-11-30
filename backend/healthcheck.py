"""Проверка здоровья контейнера backend. Docker запускает этот файл раз в 10 секунд.

Код выхода 0: сервер отвечает и видит базу данных. Код выхода 1: нет.
"""

import os
import sys
import urllib.error
import urllib.request

URL = "http://127.0.0.1:8000/api/v1/health"


def main() -> int:
    # Django отвечает только на имена из ALLOWED_HOSTS. Берём первое имя из списка.
    host = os.environ.get("ALLOWED_HOSTS", "localhost").split(",")[0].strip() or "localhost"
    request = urllib.request.Request(URL, headers={"Host": host, "X-Forwarded-Proto": "https"})
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            return 0 if response.status == 200 else 1
    except (urllib.error.URLError, OSError):
        return 1


if __name__ == "__main__":
    sys.exit(main())
