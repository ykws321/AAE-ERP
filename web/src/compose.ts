// Окно сообщений (S29): эмодзи, вставка в текст и файлы к отправке.
import { moneyIn } from "./prices";
import { t } from "./strings";

// Эмодзи панели: частые в переписке с клиентами. Это данные, а не текст экрана.
export const EMOJI = [
  "😀",
  "😊",
  "🙂",
  "😉",
  "😂",
  "🤝",
  "👍",
  "👌",
  "🙏",
  "👏",
  "❤️",
  "🔥",
  "✅",
  "❗",
  "❓",
  "😮",
  "😢",
  "🤔",
  "🙌",
  "💪",
  "📦",
  "🚚",
  "🏭",
  "🧾",
  "📄",
  "📷",
  "📞",
  "⏰",
  "📍",
  "💬",
  "🌾",
  "🍞",
  "🥐",
  "🍰",
  "🍫",
  "🧈",
  "🥛",
  "🍯",
  "🎉",
  "🌸",
];

// Реакции на сообщение: как в WhatsApp.
export const REACTIONS = ["👍", "❤️", "😂", "😮", "😢", "🙏"];

// Вставка в текст на место выделения. caret — место курсора после вставки.
export function insertAt(
  text: string,
  start: number,
  end: number,
  piece: string,
): { text: string; caret: number } {
  const from = Math.max(0, Math.min(start, text.length));
  const to = Math.max(from, Math.min(end, text.length));
  return { text: text.slice(0, from) + piece + text.slice(to), caret: from + piece.length };
}

// Файлов в 1 отправке не больше 10: так же, как в WhatsApp на телефоне.
export const MAX_FILES = 10;

// Вид файла для значка: фото, видео, аудио или документ.
export function fileGroup(file: {
  name: string;
  type: string;
}): "image" | "video" | "audio" | "doc" {
  const type = file.type.toLowerCase();
  if (type.startsWith("image/")) return "image";
  if (type.startsWith("video/")) return "video";
  if (type.startsWith("audio/")) return "audio";
  const name = file.name.toLowerCase();
  if (/\.(jpe?g|png|webp)$/.test(name)) return "image";
  if (/\.mp4$/.test(name)) return "video";
  if (/\.(mp3|ogg|m4a)$/.test(name)) return "audio";
  return "doc";
}

// Новые файлы к уже выбранным: без повтора того же файла и не больше MAX_FILES.
// dropped — сколько файлов не вошло.
export function addFiles<T extends { name: string; size: number; lastModified: number }>(
  current: T[],
  picked: T[],
): { files: T[]; dropped: number } {
  const key = (file: T) => `${file.name}|${file.size}|${file.lastModified}`;
  const seen = new Set(current.map(key));
  const files = [...current];
  let dropped = 0;
  for (const file of picked) {
    if (seen.has(key(file))) continue;
    seen.add(key(file));
    if (files.length >= MAX_FILES) dropped += 1;
    else files.push(file);
  }
  return { files, dropped };
}

// Выбор файла в «+»: что принимает каждый пункт.
export const PICKS = {
  doc: ".pdf,.doc,.docx,.xls,.xlsx,.csv,.txt",
  media: ".jpg,.jpeg,.png,.webp,.mp4",
  audio: ".mp3,.ogg,.m4a",
} as const;

// Файл из буфера или с рабочего стола (T62) минует выбор в «+»: вид проверяем сами.
const KINDS = Object.values(PICKS).join(",").split(",");
export const canAttach = (name: string) =>
  KINDS.some((ending) => name.toLowerCase().endsWith(ending));
// Почему файлы не взяты. Фото iPhone (HEIC) — фото: о нём говорим отдельно (T62, круг 112).
export const attachFault = (names: string[]) =>
  names.some((name) => /\.hei[cf]$/i.test(name)) ? "photo_heic" : "attachment_type";

// Строка прайса для сообщения: товар, цена выбранного типа и единица.
// Нет цены этого типа — только название: цену вне прайса подтверждает человек (limits.md, п. 6).
export function priceLine(
  product: {
    name: string;
    unit: string;
    prices: { type: string; value: string; currency: string; with_vat?: boolean }[];
  },
  type: string,
): string {
  const price = product.prices.find((row) => row.type === type);
  if (!price) return product.name;
  const money = moneyIn(price.value, price.currency);
  const line = t.chat.priceLine(product.name, money, product.unit);
  return price.with_vat === false ? t.chat.priceBare(line) : line;
}

// Строки прайса встают на место курсора отдельным абзацем.
export function insertBlock(
  text: string,
  start: number,
  end: number,
  block: string,
): { text: string; caret: number } {
  const from = Math.max(0, Math.min(start, text.length));
  const before = from > 0 && text[from - 1] !== "\n" ? "\n" : "";
  const to = Math.max(from, Math.min(end, text.length));
  const after = to < text.length && text[to] !== "\n" ? "\n" : "";
  return insertAt(text, from, to, before + block + after);
}

// Предел текста сообщения из системы. Instagram принимает не больше 1000 знаков (S71, D-123).
export const MAX_TEXT = 4000;
export const INSTAGRAM_MAX_TEXT = 1000;

// Счётчик знаков у поля ответа: виден с 80 % предела. Набор не обрывается: за пределом
// счётчик красный, над полем строка «Лишних: N», «Отправить» неактивна (владелец, 4 декабря 2026).
export function textLimit(length: number, max: number): { show: boolean; over: number } {
  return { show: length >= Math.ceil(max * 0.8), over: Math.max(0, length - max) };
}
