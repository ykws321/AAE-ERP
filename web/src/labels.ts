import { t } from "./strings";

// Метка номера (S68): класс точки и подпись. Метку даёт сервер по номеру, а не по месту в списке:
// менеджер видит не все номера, а цвет номера у всех один. 0 и всё вне 1–4 — «Другие».
export function labelClass(label: number): string {
  return Number.isInteger(label) && label >= 1 && label <= 4 ? `cat-${label}` : "cat-other";
}

// Подсказка точки: имя номера или «Другие номера» для 5-го и дальше.
export function labelTitle(label: number, title: string): string {
  return labelClass(label) === "cat-other" ? t.chat.labelOther : title;
}

// Метка номера диалога: ищет номер в списке номеров человека. Номера нет — «Другие».
export function dialogLabel(channels: { id: number; label: number }[], channelId: number): number {
  return channels.find((item) => item.id === channelId)?.label ?? 0;
}
