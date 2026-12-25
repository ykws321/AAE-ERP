export type TextPart = { text: string; href: string };

// Адрес сайта, почта и телефон в тексте человека. Телефон с пробелами и скобками — Казахстана,
// России, Кыргызстана и Узбекистана, другой страны — цифрами подряд. Без «+» — «8 701 …», «7701…».
const FOUND = new RegExp(
  [
    String.raw`(?:https?:\/\/|www\.)[^\s<>"«»]+`,
    String.raw`[\w.+-]{1,64}@[\w-]+(?:\.[\w-]+)+`,
    String.raw`\+7(?:[\u00a0 ()-]*\d){10}`,
    String.raw`\+99[68](?:[\u00a0 ()-]*\d){9}`,
    String.raw`\+(?!7|99[68])\d{10,15}`,
    String.raw`[78][\u00a0 (-]*[79]\d\d[\u00a0 )-]*\d{3}[\u00a0 -]*\d\d[\u00a0 -]*\d\d`,
  ].join("|"),
  "gi",
);
// Адрес длиннее — не ссылка: чужое сообщение из 60 000 знаков вешало бы переписку.
const LONGEST = 2000;
// Знак после адреса закрывает фразу, а не адрес: «Каталог: https://aae.kz.»
const TAIL = /[.,;:!?…'’*]$/;
const BEFORE = /(?:[\p{L}\p{N}]|\+\d{1,3}[\u00a0 ()-]*)$/u;
const PAIRS: Record<string, string> = { ")": "(", "]": "[", "}": "{" };

function trimmed(found: string): string {
  let link = found;
  for (;;) {
    const last = link.slice(-1);
    const pair = PAIRS[last];
    // Скобка без пары внутри адреса открыта до него: «(см. https://aae.kz)».
    const extra = pair && link.split(last).length > link.split(pair).length;
    if (!extra && !TAIL.test(link)) return link;
    link = link.slice(0, -1);
  }
}

// Адрес сайта для перехода: «aae.kz» и «https://aae.kz». Только http и https с именем сайта,
// другое — просто текст. Адрес вида «kaspi.kz@чужой.сайт» тоже текст: он ведёт не туда, куда
// обещает начало.
export function siteHref(site: string): string {
  const link = site.trim();
  if (/\s/.test(link)) return "";
  try {
    const url = new URL(/^https?:\/\//i.test(link) ? link : `https://${link}`);
    return url.hostname.includes(".") && !url.username && !url.password ? url.href : "";
  } catch {
    return "";
  }
}

// «8 701 …» — номер без кода страны: 8 меняется на +7.
function phoneHref(phone: string): string {
  const digits = phone.replace(/\D/g, "");
  return `tel:+${phone.startsWith("+") ? digits : `7${digits.slice(1)}`}`;
}

function hrefOf(found: string): string {
  if (/^(?:https?:\/\/|www\.)/i.test(found)) return siteHref(found);
  return found.includes("@") ? `mailto:${found}` : phoneHref(found);
}

// Почта для письма: «нет» и «уточнить» в поле почты — не адрес.
export const mailHref = (email: string): string =>
  /^[\w.+-]+@[\w-]+(?:\.[\w-]+)+$/.test(email.trim()) ? `mailto:${email.trim()}` : "";

// Место на карте. Клиент прислал ссылку на карту — она точнее адреса словами. Улица «Абая, 5» есть
// в каждом городе: слова идут с городом. Формат ссылки — из документации Google Maps.
export function placeHref(city: string, address: string): string {
  if (!address) return "";
  const link = splitLinks(address).find((part) => part.href.startsWith("http"));
  if (link) return link.href;
  const named = address.toLowerCase().includes(city.toLowerCase());
  const place = encodeURIComponent(named ? address : `${city}, ${address}`);
  return `https://www.google.com/maps/search/?api=1&query=${place}`;
}

export const instagramHref = (name: string): string =>
  /^[\w.]{1,30}$/.test(name) ? `https://www.instagram.com/${name}/` : "";

// Текст по частям: адреса, телефоны и слова между ними. Вместе части дают тот же текст.
export function splitLinks(text: string): TextPart[] {
  const parts: TextPart[] = [];
  let from = 0;
  for (const match of text.matchAll(FOUND)) {
    const at = match.index;
    const end = at + match[0].length;
    if (match[0].length > LONGEST) continue;
    const web = /^https?:/i.test(match[0]);
    // «awww.kz» — слово, 12 цифр подряд — БИН, а «+49 8901 …» — номер другой страны.
    if (!web && BEFORE.test(text.slice(Math.max(0, at - 8), at))) continue;
    if (/\d$/.test(match[0]) && !web && /\d/.test(text.charAt(end))) continue;
    const link = web || /^www/i.test(match[0]) ? trimmed(match[0]) : match[0];
    const href = hrefOf(link);
    if (!href) continue;
    if (at > from) parts.push({ text: text.slice(from, at), href: "" });
    parts.push({ text: link, href });
    from = at + link.length;
  }
  if (from < text.length) parts.push({ text: text.slice(from), href: "" });
  return parts;
}

// Бумагу смотрят до печати: PDF и фото открывает вкладка браузера, там же печать и скачивание
// (D-322). Файлы других видов браузер не показывает: их человек скачивает. Имени файла у экрана
// нет — ".pdf": вид решает сервер, незнакомый вид вкладка скачает.
export const opensInTab = (name: string) => /\.(pdf|jpe?g|png|webp)$/i.test(name);
export const fileLook = (href: string, name: string) =>
  opensInTab(name)
    ? { href: `${href}?view=1`, target: "_blank", rel: "noreferrer" }
    : { href, download: true };
