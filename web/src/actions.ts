// Какие действия окна стоят на виду, а какие ждут в меню «Ещё» (T62).
export type Room = "phone" | "narrow" | "wide";
const BESIDE = { narrow: 2, wide: 3 };

export function splitActions<T>(
  items: T[],
  width: Room,
  main: boolean,
): { shown: T[]; hidden: T[] } {
  // Телефон: рядом с главным действием места нет. Главного нет — на виду первое из остальных.
  const room = width === "phone" ? (main ? 0 : 1) : BESIDE[width];
  // Меню ради 1 пункта не нужно: пункт стоит сам.
  if (items.length <= room + 1) return { shown: items, hidden: [] };
  return { shown: items.slice(0, room), hidden: items.slice(room) };
}
