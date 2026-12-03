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
| Проверка защиты кода (W04) | `claude-security` |
| Проект в беспорядке | `project-order-restoration` |

## Скиллы из открытого каталога skills.sh
Поиск: `npx skills find <слово>`. Установка: `npx skills add <имя>`.
Правило: чужой скилл работает с полными правами агента. Прочитай его текст до установки.
Установка в проект (папки `.claude/skills/` и `.agents/` вне git):
`npx -y skills add nutlope/hallmark --skill hallmark -y`
`npx -y skills add usestrix/strix --skill web-app-penetration-testing --skill penetration-testing-with-strix -y`
`npx -y skills add emilkowalski/skills -y`; `npx -y skills add greensock/gsap-skills -y`; `npx -y skills add kylezantos/design-motion-principles -y`

| Скилл | Для чего | Статус на 2026-11-30 |
|---|---|---|
| `getsentry/skills@django-access-review` | проверка прав доступа к объектам (IDOR) | прочитан; метод записан в `governance/standards/security.md`; брать перед срезами 4, 5 и 9 |
| `nutlope/hallmark@hallmark` | качество экрана: «пол», проверка `sloplint` | прочитан; правила перенесены в `governance/standards/design.md`; 2026-12-03 ставится в проект для сайта (W02) |
| `leonxlnx/taste-skill@design-taste-frontend` | вкус в дизайне сайтов | прочитан; для сайтов; взяты правила движения и запреты |
| `podo/design-agent-skills@awesome-design-skills` | каталог стилей (стекло, бенто и другие) | описание прочитано; не установлен |
| `microsoft/playwright-cli@playwright-cli` | проверка экрана в браузере | описание прочитано; в проекте проверка идёт через Playwright |
| `usestrix/strix@penetration-testing-with-strix` | проверка защиты атакой | прочитан 2026-12-03; нужен Docker и ключ модели или облако Strix; запуск: T13, W04 |
| `usestrix/strix@web-app-penetration-testing` | атака на живой сайт по адресу | прочитан 2026-12-03; только свои адреса; запуск: W04 |
| `emilkowalski/skills` (5 скиллов: `find-animation-opportunities`, `review-animations`, `improve-animations`, `animation-vocabulary`, `animation-performance`) | где нужно движение, где нет; проверка анимаций | прочитан `find-animation-opportunities` 2026-12-03; стоит в проекте; брать для сайта (W02) |
| `greensock/gsap-skills` (`gsap-core`, `gsap-scrolltrigger`, `gsap-timeline`, `gsap-performance`) | официальные скиллы GSAP: движение по прокрутке, цепочки | описания прочитаны 2026-12-03; стоит в проекте; GSAP бесплатный |
| `kylezantos/design-motion-principles` | рецепты движения и список плохих приёмов | прочитаны рецепты 2026-12-03; стоит в проекте |
| `vercel-labs/agent-skills@web-design-guidelines` | проверка страницы по правилам веб-интерфейса | описание прочитано 2026-12-03; стоит в проекте; правила лежат внутри скилла, из сети не качать |
| `unicodeveloper/shannon@shannon` | атака на веб-приложение по коду | описание прочитано; AGPL, нужен Docker и ключ Anthropic; не установлен |
| `panniantong/agent-reach@agent-reach` | чтение соцсетей и сайтов | описание прочитано; для CRM не нужен; не установлен |
| `getsentry/skills@django-perf-review` | скорость запросов Django | кандидат; текст не прочитан |
| `supabase/agent-skills@supabase-postgres-best-practices` | правила PostgreSQL | кандидат; текст не прочитан |
| `affaan-m/ecc@django-security` | защита Django | кандидат; автор неизвестен; текст не прочитан |
| `desko77/claude-code-skills-1c@1c-edt-tools` | работа с кодом 1С | кандидат; 2 установки; текст не прочитан |
| `alex1980alex/1c-enterprise_framework@1c-doc-research` | поиск по документации 1С | кандидат; 2 установки; текст не прочитан |

Скиллов для WAHA и для GREEN-API каталог не дал.
