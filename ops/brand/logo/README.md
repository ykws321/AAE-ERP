# Логотип «aae» (W07)

Полный логотип в векторе: обрезанный верх знака дорисован. Источник — `source.png` (логотип от владельца, 04.12.2026).

- `out/` — готовые файлы: SVG (логотип, знак, знак для значка с полями), PNG 16–1024 px, `favicon.ico`.
- `tools/` — сборка: `build_mark.py` (контуры листа и руки) → `build_logo.py` (бирка, текст Montserrat) → `make_assets.py` (SVG) → `render.py` (PNG через Playwright). Запуск из корня репозитория.
- Цвета: зелёный `#508f00`, лист `#c4dc74`, белый.

Статус: ждёт одобрения владельца. После «логотип ок»: знак в CRM вместо текста «AAE», значки и `manifest.webmanifest` (с maskable), сайт (`site/public/media`), замена `ops/make_icons.py` (D-122), `docs/brand.md`.
Шрифт Montserrat: пакет `@fontsource/montserrat` в `web/node_modules` (в зависимостях его нет: `npm i --no-save @fontsource/montserrat`).
