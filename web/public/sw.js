// Служебный файл для установки приложения. Данные он не кэширует: каждый запрос идёт на сервер,
// и сотрудник всегда видит свежее.
// Ещё он показывает «Новое сообщение», когда CRM закрыта (T67): сигнал сервера пуст, имени и
// текста клиента в нём нет. И отвечает, когда CRM не открылась (T62): адрес работает только в сети
// офиса, и без неё человек видел ошибку браузера. Слова и цвета лежат здесь: ни один файл CRM в
// этот миг не придёт.
const WAIT_MS = 12000;

const PAGE = `<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>CRM не отвечает</title>
<style>
:root { color-scheme: light dark; --bg: #f4f6f3; --surface: #ffffff; --ink: #1a201a; --ink-2: #59625a; --action: #4a6648; --action-ink: #ffffff; }
@media (prefers-color-scheme: dark) {
  :root { --bg: #161718; --surface: #1d1e20; --ink: #e9eaeb; --ink-2: #a5a7ab; --action: #9cbf98; --action-ink: #101310; }
}
* { box-sizing: border-box; }
body { display: grid; min-height: 100vh; min-height: 100dvh; place-items: center; margin: 0; padding: 16px; font: 16px/1.5 system-ui, sans-serif; color: var(--ink); background: var(--bg); }
main { width: 100%; max-width: 420px; padding: 24px; background: var(--surface); border-radius: 16px; }
h1 { margin: 0 0 8px; font-size: 20px; line-height: 1.3; }
p { margin: 0 0 12px; }
small { display: block; margin-top: 12px; font-size: 14px; color: var(--ink-2); }
button { width: 100%; min-height: 48px; font: inherit; font-weight: 600; color: var(--action-ink); background: var(--action); border: 1px solid transparent; border-radius: 12px; cursor: pointer; }
button:focus-visible { outline: 2px solid var(--action); outline-offset: 2px; }
</style>
</head>
<body>
<main>
<h1>CRM не отвечает</h1>
<p>CRM открывается только в сети офиса. Проверьте, что устройство подключено к Wi-Fi офиса.</p>
<p>Wi-Fi в порядке — значит, ПК, на котором стоит CRM, выключен, спит или обновляется.</p>
<button type="button">Повторить</button>
<small>Страница проверяет связь сама и откроет CRM, когда та ответит.</small>
</main>
<script nonce="again">
const again = () => location.reload();
document.querySelector("button").addEventListener("click", again);
addEventListener("online", again);
setTimeout(again, 15000);
</script>
</body>
</html>`;

const closed = () =>
  new Response(PAGE, {
    status: 503,
    headers: {
      "Content-Type": "text/html; charset=utf-8",
      "Content-Security-Policy":
        "default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-again'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    },
  });

// Вне офиса адрес не отказывает, а молчит: без предела человек минуту смотрел бы на белый экран.
async function open(request) {
  let timer;
  const late = new Promise((done) => {
    timer = setTimeout(() => done(closed()), WAIT_MS);
  });
  try {
    return await Promise.race([fetch(request), late]);
  } catch {
    return closed();
  } finally {
    clearTimeout(timer);
  }
}

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (event) => {
  // Только сама страница CRM. Данные, файлы и консоль сервера идут мимо.
  const { mode, url } = event.request;
  if (mode === "navigate" && new URL(url).pathname === "/") event.respondWith(open(event.request));
});

self.addEventListener("push", (event) => {
  event.waitUntil(
    self.registration.showNotification("Новое сообщение", {
      body: "Клиент ждёт ответа в CRM",
      icon: "/icon-192.png",
      tag: "chat", // второе уведомление встаёт на место первого
      renotify: true,
    }),
  );
});

// Нажали на уведомление: открытая CRM выходит вперёд и показывает «Сообщения», закрытая —
// открывается на них.
async function toChat() {
  const pages = await self.clients.matchAll({ type: "window" });
  const page = pages.find((item) => item.focused) ?? pages[0];
  if (!page) return self.clients.openWindow("/#/chat");
  page.postMessage({ open: "chat" });
  return page.focus();
}
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil(toChat());
});
