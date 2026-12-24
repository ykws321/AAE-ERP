export type TextPart = { text: string; href: string };

const LINK = /(?:https?:\/\/|www\.)[^\s<>"«»]+/gi;
// Знак после адреса закрывает фразу, а не адрес: «Каталог: https://aae.kz.»
const TAIL = /[.,;:!?…'’*]$/;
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

// Адрес для перехода. Только http и https с именем сайта: другое — просто текст. Адрес вида
// «kaspi.kz@чужой.сайт» тоже текст: он ведёт не туда, куда обещает начало.
function hrefOf(link: string): string {
  try {
    const url = new URL(/^www\./i.test(link) ? `https://${link}` : link);
    return url.hostname.includes(".") && !url.username && !url.password ? url.href : "";
  } catch {
    return "";
  }
}

// Текст по частям: адреса сайтов и слова между ними. Вместе части дают тот же текст.
export function splitLinks(text: string): TextPart[] {
  const parts: TextPart[] = [];
  let from = 0;
  for (const match of text.matchAll(LINK)) {
    const at = match.index;
    // «awww.kz» — слово, а не адрес.
    if (/^www/i.test(match[0]) && /[\p{L}\p{N}]/u.test(text.charAt(at - 1))) continue;
    const link = trimmed(match[0]);
    const href = hrefOf(link);
    if (!href) continue;
    if (at > from) parts.push({ text: text.slice(from, at), href: "" });
    parts.push({ text: link, href });
    from = at + link.length;
  }
  if (from < text.length) parts.push({ text: text.slice(from), href: "" });
  return parts;
}
