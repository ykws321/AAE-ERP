// Набранное, но не записанное (D-210). Крестик, Esc, «Назад» и клик мимо окна не стирают форму
// молча: окно спрашивает. «Отмена» не спрашивает: человек уже сказал, что запись не нужна.
// Недописанный ответ клиенту ждёт в своём диалоге, пока открыта вкладка.

// Поля, где человек печатает. Поиск, 1 выбор и 1 флажок не в счёт: их повторяют за секунду.
// Пароль не в счёт: браузер подставляет его сам.
const TYPED = ["text", "tel", "email", "number", "date", "url"];
type Field = HTMLInputElement | HTMLTextAreaElement;

function fieldOf(target: EventTarget | null): Field | null {
  if (target instanceof HTMLTextAreaElement) return target;
  return target instanceof HTMLInputElement && TYPED.includes(target.type) ? target : null;
}

// Что стояло в поле, когда человек в него вошёл.
const windows = new Map<Element, Map<Field, string>>();

// Курсор вошёл в поле окна: запоминаем значение до правки.
export function noteField(box: Element | null, target: EventTarget | null): void {
  const field = fieldOf(target);
  if (!box || !field || field.closest("dialog") !== box) return;
  const seen = windows.get(box) ?? new Map<Field, string>();
  if (!seen.has(field)) seen.set(field, field.value);
  windows.set(box, seen);
}

// Список, который собирают нажатиями: замены, образцы, товары прайса (D-351). Полей в нём нет,
// поэтому окно само говорит, что он не записан.
const lists = new Set<Element>();
export function holdWindow(box: Element | null, unsaved: boolean): void {
  if (box) lists[unsaved ? "add" : "delete"](box);
}

// Поле, которого на экране больше нет, не держит окно: его шаг уже сделан.
export function hasTyped(box: Element | null): boolean {
  if (box && lists.has(box)) return true;
  const seen = box ? windows.get(box) : undefined;
  return [...(seen ?? [])].some(([field, was]) => field.isConnected && field.value !== was);
}

// Есть ли набранное хоть в 1 открытом окне: окно вопроса стоит поверх окна заказа.
export const typedNow = (): boolean => lists.size > 0 || [...windows.keys()].some(hasTyped);

export function forgetWindow(box: Element | null): void {
  if (!box) return;
  windows.delete(box);
  lists.delete(box);
}

// Окно записало форму и осталось открытым: теперь она без правок. Зовёт само окно.
// part — форма, которую записала кнопка: набранное в соседней форме окна ещё держит окно.
export function windowSaved(part?: Element | null): void {
  for (const seen of windows.values())
    for (const field of [...seen.keys()]) if (!part || part.contains(field)) seen.delete(field);
  // Курсор остался в поле: следующая правка считается от записанного значения.
  window.setTimeout(() => {
    const field = document.activeElement;
    noteField(field?.closest("dialog") ?? null, field);
  });
}

// Форма без правок: то же, что записано. Кнопка следующего шага записывает правки до шага.
export const same = (now: unknown, saved: unknown): boolean =>
  JSON.stringify(now) === JSON.stringify(saved);

// Форма отдельных полей шлёт только изменённые (D-236): правка соседнего поля другим человеком цела.
export function onlyChanged<Body extends object>(
  now: Body,
  saved: { [Name in keyof Body]?: unknown },
): Partial<Body> {
  const was = saved as Record<string, unknown>;
  const pairs = Object.entries(now).filter(([name, value]) => !same(value, was[name]));
  return Object.fromEntries(pairs) as Partial<Body>;
}

type Draft = { text: string; files: File[] };
const drafts = new Map<number, Draft>();

export const draftText = (dialog: number): string => drafts.get(dialog)?.text ?? "";
export const draftFiles = (dialog: number): File[] => drafts.get(dialog)?.files ?? [];

export function keepDraft(dialog: number, part: Partial<Draft>): void {
  const next = { text: draftText(dialog), files: draftFiles(dialog), ...part };
  if (next.text.trim() || next.files.length > 0) drafts.set(dialog, next);
  else drafts.delete(dialog);
}

// Собранное на странице, а не в окне (прайс, D-345): человек открыл другой раздел и вернулся к нему.
// unsaved — есть что терять: обновление страницы сначала спросит.
const works = new Map<string, { value: unknown; unsaved: boolean }>();
export const keptWork = <T>(name: string): T | undefined => works.get(name)?.value as T | undefined;
export function keepWork(name: string, value: unknown, unsaved: boolean): void {
  works.set(name, { value, unsaved });
}
export const dropWork = (name: string): void => void works.delete(name);

// Выход и чужой экран («Смотреть как»): следующий человек не видит чужой ответ,
// и браузер не держит страницу вопросом.
export function forgetTyped(): void {
  drafts.clear();
  works.clear();
  windows.clear();
  lists.clear();
}

// Набранное в окне, недописанный ответ в диалоге, собранный прайс: обновление страницы их сотрёт.
export const typedAnywhere = (): boolean =>
  drafts.size > 0 || typedNow() || [...works.values()].some((work) => work.unsaved);

// Вкладку закрывают или обновляют: браузер спросит сам, если есть что терять.
export function watchLeaving(): () => void {
  const ask = (event: BeforeUnloadEvent) => {
    if (typedAnywhere()) event.preventDefault();
  };
  window.addEventListener("beforeunload", ask);
  return () => window.removeEventListener("beforeunload", ask);
}
