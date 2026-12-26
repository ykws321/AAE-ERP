# site — сайт almatyagroexport.kz

Cloudflare Worker и статические файлы (D-145). 2 макета: «Палитра» и «По задаче» (D-143).

- `schema.json` — поля содержания, подписи для CRM, пределы. Копия: `backend/apps/website/schema.json`.
- `content.json` — заводское содержание. CRM публикует своё содержание в KV.
- `worker/` — страница, предпросмотр, заявки, фото, вход CRM по ключу `SITE_KEY`.
- `build.mjs` — сборка в `dist/`: стили внутрь страниц, шрифты и библиотеки движения.
- `public/_l/` — шаблоны макетов. Тексты стоят в `data-t`, контакты в `data-c`.

Команды: `npm ci`, `npm test`, `npm run dev`, `npm run deploy`.
Выкладка и ключи: `docs/site.md`.
