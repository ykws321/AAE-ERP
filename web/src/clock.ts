// Сейчас — по часам сервера CRM, а не устройства (T62, круг 133). Часы на складском ПК и телефоне
// ставят руками: ушли на сутки — «Проверка оплат» открывала пустой завтрашний день, а срок задачи
// уезжал. Сервер пишет своё время в заголовок Date каждого ответа.
let ahead = 0;

// Разница меньше полминуты — время ответа в пути и округление заголовка до секунды.
const SAME_MS = 30_000;
// Ответ шёл долго: когда сервер поставил время, не угадать.
const LONG_MS = 10_000;

export function learnClock(date: string | null | undefined, sent: number, got = Date.now()): void {
  const server = Date.parse(date ?? "");
  // Часы перевели, пока ответ был в пути: got раньше sent.
  if (Number.isNaN(server) || got < sent || got - sent > LONG_MS) return;
  const gap = server - (sent + got) / 2;
  ahead = Math.abs(gap) < SAME_MS ? 0 : gap;
}

export const now = (): Date => new Date(Date.now() + ahead);
