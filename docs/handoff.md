# Передача работы другому аккаунту Claude (04.12.2026)

Владелец переходит на другой аккаунт Claude. Здесь всё, что было привязано к прежнему аккаунту, и где это теперь лежит. Очередь задач — `registry/queue.csv`, состояние — `NOW.md`.

## 1. Работа в репозитории
| Что | Где | Что сделать |
|---|---|---|
| Тёмная тема A и выбор темы (S90, D-153), порядок сводки Telegram (T29), план и реестр (D-152, D-154, S82–S88, W07, T30) | ветка `plan-1204c`, PR #123 | Дождаться зелёного CI, слить. PR #118 и #120 закрыты: их правки вошли сюда |
| Логотип «aae» в векторе (W07) | ветка `w07-logo`, черновик PR #122 | Ждёт «логотип ок» владельца. До слияния — ruff для `ops/brand/logo/tools` |
| ПК офиса | `C:\Startups\AlmatyAgroExport`, сейчас 5663950 | После слияния — `ops\windows\update.ps1` (T30) |

## 2. Что привязано к аккаунту Claude
1. **Подключение GitHub (T31).** Новый аккаунт подключает GitHub (Settings → Connectors) с доступом к `ykws321/AAE-ERP`.
2. **Связь с ПК (T31).** Приложение Claude для компьютера входит в новый аккаунт. Папка `C:\Startups\AlmatyAgroExport` подключается заново (меню «+» → «Add folder»). Без неё Claude не обновит ПК.
3. **Проект Claude «AlmatyAgroExport» (T32).** В нём инструкции проекта и 2 файла: `claude/crm-project-brief.md`, `claude/agent-skills-v0.1.md`. Инструкции дублируют `AGENTS.md`. Владелец переносит проект или делится им с новым аккаунтом.
4. **Память Claude** прежнего аккаунта не переходит. Правила и решения лежат в репозитории: `AGENTS.md`, `governance/`, `claude/lessons.md`.
5. **Плановые задачи Claude** прежнего аккаунта — только Bloomday Studio (3 задачи), для CRM их нет. Описание лежит на ПК: `C:\Startups\bloomday studio\strategy\scheduled-tasks.md`.
6. **Документы и страницы Claude** прежнего аккаунта по CRM. Страницы и макеты скопированы в `docs/claude-artifacts/`. 3 документа выгружает владелец (T33):
   - «Проект CRM-системы AlmatyAgroExport», документ, 18 вкладок: https://claude.ai/artifact/NH8ptuBgqk4nEdME7Yk8La
   - «AAE CRM — карта дизайна», дизайн-система (устарела, T34): https://claude.ai/artifact/KmsTjc41fTjF9FfZFqpeE3
   - «Правила агента продаж: откуда они и что в них», документ: https://claude.ai/artifact/M2sHi4hNPRGBcbUpnAJfR3
   - «Методы связи WhatsApp и Instagram», страница: https://claude.ai/artifact/E6vwJrzkAfLZmQNwAKzM9o
   - «Сайт AlmatyAgroExport: 5 вариантов дизайна», макеты: https://claude.ai/artifact/1A12xiNc1YsriAg4e5PY1c
   - «Палитра AlmatyAgroExport», макет сайта: https://claude.ai/artifact/DEkgNbuQ5BZGXNXYpZWjbg
   - «По задаче AlmatyAgroExport», макет сайта: https://claude.ai/artifact/MUPr4KfMtgeT2UUShj6wFD
   - «План роста Almaty Agro Export», страница: https://claude.ai/artifact/UnXRneNak22Hfq7VUgYRSK
   - «Almaty Agro Export — Instagram, позиционирование и контент-план», документ: https://claude.ai/artifact/NM4MSEEKZEL4KYiucJjNPi
7. **Ключи и токены CRM** хранятся в базе CRM на ПК («Ключи и токены»). От аккаунта Claude они не зависят.

## 3. Что не доделано
- S82 доступ из дома: решение D-152, работа не начата.
- S83 вход по коду и сессии: строка в очереди, работа не начата.
- S79 живой сбор: решение D-154, работа не начата.
- S86 Meta: владелец входит в Meta Business во встроенном браузере, Claude настраивает. Прежняя ошибка — нет роли Instagram Tester и прав `pages_messaging`, `business_management` в инструкции, часть 49.
- Вопросы владельцу: `NOW.md`, раздел «Вопрос владельцу».
- Все открытые задачи — строки `registry/queue.csv`: активные S71, S79, S82, S83, T20, T27, W02; передача T30–T35; бэклог S84–S88, W07 и прежние строки.
