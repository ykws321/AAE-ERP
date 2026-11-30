# backend: сервер

Python 3.13, Django 5.2, Django Ninja, PostgreSQL.

- `config/` — настройки, адреса, API версии 1 (`/api/v1/`).
- `apps/accounts/` — пользователи, роли, вход, права на разделы.
- `apps/audit/` — журнал действий.
- `tests/` — тесты.

Запуск: `uv sync`, `uv run python manage.py migrate`, `uv run python manage.py runserver`.
Проверка: `uv run ruff check . && uv run pytest`.

Нельзя: импортировать `models.py` чужого модуля. Используй его `service.py`.
