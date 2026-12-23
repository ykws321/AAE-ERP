// Имя собеседника и строка под ним (T62, В2): 1 факт написан 1 раз. Клиент без имени в карточке
// и собеседник без имени в WhatsApp оба называются номером, и номер стоял в шапке 3 раза.
import { formatPhone } from "./format";

export type Named = {
  title: string;
  phone: string;
  address: string;
  channel: string;
  client: string;
};

const digits = (text: string) => text.replace(/\D/g, "");
// Номер целиком: «Склад 24» и «ТОО 2020» номером не считаются.
const isPhone = (text: string) => /^[+\d\s()-]+$/.test(text) && digits(text).length >= 10;
const key = (text: string) =>
  isPhone(text) ? digits(text).slice(-10) : text.trim().toLowerCase().replace(/\s+/g, " ");
// Имя из одних точек или значков никого не называет: показан номер.
const named = (text: string) => /[\p{L}\p{N}]/u.test(text);
// Короткое название в кавычках не рвётся: «Сладкий дом» стоит на 1 строке целиком (T62).
const QUOTED = /«[^«»]{1,14}»|"[^"]{1,14}"/g;
const tied = (text: string) => text.replace(/\s+/g, "\u00a0");
const whole = (text: string) => text.replace(QUOTED, tied);
// Имя для показа: клиент без имени назван номером. Номер читается с пробелами и не рвётся:
// «Новая сделка: +7 700 111 22 / 33» читали как 2 числа (T62, круг 45).
export const nameText = (text: string) =>
  isPhone(text) ? tied(formatPhone(`+${digits(text)}`)) : whole(text);

// Карточка клиента рядом с перепиской: клиент без имени назван так же, как собеседник в шапке.
// Иначе номер стоит в шапке, в заголовке карточки и в «Телефонах» — 3 раза (T62, В2).
export const cardName = (client: string, called = "") =>
  isPhone(client) && called ? called : nameText(client);

export function dialogName(dialog: Named): string {
  const contact = formatPhone(dialog.phone) || dialog.address;
  return (
    (named(dialog.title) && nameText(dialog.title)) || contact || dialog.title || dialog.channel
  );
}

// Факты без повтора имени и друг друга. Пустые не показываются.
export function freshFacts(name: string, facts: string[]): string[] {
  const seen = new Set([key(name)]);
  return facts.filter((fact) => {
    if (!fact || seen.has(key(fact))) return false;
    seen.add(key(fact));
    return true;
  });
}

// Вторая строка шапки диалога: номер или адрес, затем остальное.
export function dialogFacts(dialog: Named, facts: string[]): string[] {
  const contact = formatPhone(dialog.phone) || dialog.address;
  return freshFacts(dialogName(dialog), [contact, ...facts]).map(nameText);
}
