// Служебный файл для установки приложения. Он ничего не кэширует:
// каждый запрос идёт на сервер, и сотрудник всегда видит свежие данные.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", () => {});
