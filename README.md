# AlmatyAgroExport CRM

Своя CRM для ТОО «AlmatyAgroExport»: клиенты, заказы, общение в WhatsApp, агент ИИ, отчёты.
Позже система вырастет в ERP. 1С:Бухгалтерия 8.3 остаётся главной книгой учёта.

## Что работает сейчас
Срез 1 из 12: вход по ролям, права на разделы, журнал действий, 3 среды, каркас экрана для телефона и компьютера.
Точное состояние: `NOW.md`.

## Как устроен репозиторий
| Папка | Что лежит |
|---|---|
| `backend/` | сервер: Python, Django, API |
| `web/` | веб-приложение: React, PWA |
| `connector-1c/` | связь с 1С: проба COM |
| `ops/` | запуск, Caddy, проверки |
| `governance/` | решения и стандарты |
| `registry/` | очередь задач и риски |
| `docs/` | запуск и обслуживание |
| `claude/` | уроки проекта и карта скиллов |
| `data/` | данные, вне git |

## С чего начать
1. Правила работы: `AGENTS.md`.
2. Запуск на своём компьютере: `docs/runbook.md`.
3. Очередь задач: `registry/queue.csv`.
4. Почему такой стек: `governance/adr/0001-stack.md`.

## Проверки
```
cd backend && uv run ruff check . && uv run ruff format --check . && uv run pytest
cd web && npm run lint && npm test && npm run build
python ops/check_order.py
python -m unittest discover -s ops/tests
```
