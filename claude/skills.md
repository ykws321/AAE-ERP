# Карта скиллов

Скилл — это инструкция для Claude по 1 виду работы. Файл говорит, какой скилл брать.

## Скиллы владельца проекта (уже подключены в Claude)
| Работа | Скилл |
|---|---|
| Любая правка кода, тестов, настроек, документов | `dev-mistake-patterns` |
| Структура проекта, данные, цепочки | `systems-architect-bigtech` |
| Очередь, цели, критерий готовности, статус | `program-director` |
| Новый экран или правка дизайна | `frontend-design` |
| Сервер MCP для агента (срезы 8 и 11) | `mcp-builder` |
| Проект в беспорядке | `project-order-restoration` |

## Скиллы из открытого каталога skills.sh
Поиск: `npx skills find <слово>`. Установка: `npx skills add <имя>`.
Правило: чужой скилл работает с полными правами агента. Прочитай его текст до установки.

| Скилл | Для чего | Статус на 2026-11-30 |
|---|---|---|
| `getsentry/skills@django-access-review` | проверка прав доступа к объектам (IDOR) | прочитан; метод записан в `governance/standards/security.md`; брать перед срезами 4, 5 и 9 |
| `getsentry/skills@django-perf-review` | скорость запросов Django | кандидат; текст не прочитан |
| `supabase/agent-skills@supabase-postgres-best-practices` | правила PostgreSQL | кандидат; текст не прочитан |
| `affaan-m/ecc@django-security` | защита Django | кандидат; автор неизвестен; текст не прочитан |
| `desko77/claude-code-skills-1c@1c-edt-tools` | работа с кодом 1С | кандидат; 2 установки; текст не прочитан |
| `alex1980alex/1c-enterprise_framework@1c-doc-research` | поиск по документации 1С | кандидат; 2 установки; текст не прочитан |

Скиллов для WAHA и для GREEN-API каталог не дал.
