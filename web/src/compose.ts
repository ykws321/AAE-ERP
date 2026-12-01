// Окно сообщений (S29): эмодзи, вставка в текст и файлы к отправке.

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
