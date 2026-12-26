// Действия с сообщением (S29): что разрешено с этим сообщением сейчас.
// Сервер проверяет то же самое. Экран только прячет пункты, которые сервер не примет.
import { t } from "./strings";
import type { ChatMessage } from "./types";

// Правая половина «Сообщений» без открытого диалога. Пустой список уже объяснил, почему он пуст:
// звать «выберите диалог» не из чего. Пока список грузится, подсказки тоже нет.
export const chooseHint = (dialogs: unknown[] | null): string =>
  dialogs?.length ? t.chat.choose : "";

// Почему список диалогов пуст. Поиск без ответа не значит, что диалогов нет вовсе (T62).
export function whyEmpty(kind: string, searched: boolean): { title: string; hint?: string } {
  if (searched) return { title: t.chat.nothingFound };
  if (kind === "waiting") return { title: t.roleDay.dialogsNone };
  if (kind === "stuck") return { title: t.chat.allSent };
  if (kind) return { title: t.chat.nothingFound };
  return { title: t.chat.noDialogs, hint: t.chat.noDialogsHint };
}

// Номеров нет: кто может подключить — подключает, остальным номер даёт РОП.
export const noNumbersText = (canConnect: boolean): { title: string; hint: string } =>
  canConnect
    ? { title: t.chat.noNumbers, hint: t.chat.noNumbersHint }
    : { title: t.chat.noNumbersForYou, hint: t.chat.noNumbersForYouHint };

// Сроки как в WhatsApp: правка текста 15 минут, удаление у всех 2 дня.
export const EDIT_MS = 15 * 60 * 1000;
export const DELETE_MS = 2 * 24 * 60 * 60 * 1000;
export const MAX_FORWARD_DIALOGS = 5;
export const MAX_FORWARD_MESSAGES = 20;

const SENT = new Set(["sent", "delivered", "read"]);
const MEDIA = new Set(["image", "video", "voice", "audio", "file"]);

// Сообщение уже в WhatsApp: у него есть номер в канале. Звонок — не сообщение.
export function inWhatsApp(message: ChatMessage): boolean {
  if (message.kind === "call") return false;
  return message.direction === "in" || SENT.has(message.status);
}

function age(message: ChatMessage, now: number): number {
  return now - new Date(message.sent_at).getTime();
}

export function canReply(message: ChatMessage): boolean {
  return inWhatsApp(message);
}

export function canEdit(message: ChatMessage, now: number): boolean {
  return (
    message.direction === "out" &&
    message.kind === "text" &&
    !message.deleted &&
    inWhatsApp(message) &&
    age(message, now) <= EDIT_MS
  );
}

export function canDeleteForAll(message: ChatMessage, now: number): boolean {
  return (
    message.direction === "out" &&
    !message.deleted &&
    inWhatsApp(message) &&
    age(message, now) <= DELETE_MS
  );
}

export function canForward(message: ChatMessage): boolean {
  if (message.kind === "call" || message.deleted) return false;
  if (MEDIA.has(message.kind)) return Boolean(message.media);
  // Шлюз шлёт 1 контакт с телефоном: несколько контактов переслать нельзя.
  if (message.kind === "contact") {
    return message.contacts.length === 1 && Boolean(message.contacts[0].phone);
  }
  return Boolean(message.text);
}

// Текст для копирования и для заметки: текст, подпись, расшифровка или контакты строками.
export function plainText(message: ChatMessage): string {
  const text = (message.text || message.transcript || "").trim();
  if (text || message.kind !== "contact") return text;
  return message.contacts
    .map((card) => [card.name, card.phone].filter(Boolean).join(" "))
    .join("\n");
}

// Несколько выбранных сообщений копируются строками по времени, как в WhatsApp.
export function joinTexts(messages: ChatMessage[]): string {
  return [...messages]
    .sort((a, b) => a.sent_at.localeCompare(b.sent_at) || a.id - b.id)
    .map(plainText)
    .filter(Boolean)
    .join("\n");
}

// Что остаётся над свежей страницей ленты. Сервер шлёт последние 50 сообщений: с каждым новым
// самое старое из них уходило с экрана, и под раскрытыми «старыми» появлялась дыра (T62, круг 143).
// Общих сообщений нет — между страницами был пропуск (компьютер спал): лента начинается заново.
export function heldAbove(shown: ChatMessage[], fresh: ChatMessage[]): ChatMessage[] {
  const joint = shown.findIndex((item) => fresh.some((now) => now.id === item.id));
  return joint < 0 ? [] : shown.slice(0, joint);
}
export const meets = (shown: ChatMessage[], fresh: ChatMessage[]): boolean =>
  shown.some((item) => fresh.some((now) => now.id === item.id));

// Выбор сообщения: повторное нажатие снимает выбор. Звонок выбрать нельзя.
export function toggleId(ids: number[], id: number): number[] {
  return ids.includes(id) ? ids.filter((item) => item !== id) : [...ids, id];
}

// Меню открывается вверх, если внизу экрана мало места.
export function opensUp(bottom: number, viewport: number, menu = 360): boolean {
  return viewport - bottom < menu && bottom > menu;
}

// Копия текста в буфер. По адресу http браузер не даёт clipboard: запасной путь через поле.
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const box = document.createElement("textarea");
    box.value = text;
    box.setAttribute("readonly", "");
    box.style.position = "fixed";
    box.style.opacity = "0";
    document.body.append(box);
    box.select();
    const done = document.execCommand("copy");
    box.remove();
    return done;
  }
}
