// Место в CRM стоит в адресе страницы: «#/clients/risk» (D-201). «Назад» браузера и жест телефона
// закрывают верхнее окно, затем возвращают прошлое место. Обновление страницы место не теряет.
import { useEffect, useLayoutEffect, useRef, useState } from "react";

export type Place = { section: string; view: string };

export function readPlace(hash: string): Place | null {
  const found = /^#\/([a-z_]+)(?:\/([a-z0-9_]+))?$/.exec(hash);
  return found ? { section: found[1], view: found[2] ?? "" } : null;
}

export function placeHash({ section, view }: Place): string {
  return view ? `#/${section}/${view}` : `#/${section}`;
}

// Запись истории: номер по порядку. layer — запись открытого окна, адрес у неё прежний.
// home — номер места под окнами: по нему находят, что человек там видел.
type Mark = { at?: number; layer?: boolean; home?: number } | null;
// close отвечает false, если окно уже закрыто и ждёт снятия с экрана: шаг «Назад» ему не нужен.
type Close = () => boolean | void;
type Layer = { at: number; close: Close };

const mark = () => window.history.state as Mark;
let at = mark()?.at ?? 0;
let home = mark()?.home ?? at;
// Место, которое сейчас на экране.
let shown = "";
const layers: Layer[] = [];

// Что человек видел на месте: отборы, раскрытые страницы списка, прокрутка (D-252). «Назад»
// возвращает его к той же строке, а не к началу списка. Хранит только эта вкладка: слова поиска —
// это имена и телефоны, в адрес и в память браузера они не попадают.
type Seen = { top: number; values: Map<string, unknown> };
const seen = new Map<number, Seen>();
const live = new Map<string, unknown>();

// Человек уходит с места. Зовут до смены экрана: после неё прокрутки уже нет.
export function leavePlace(top: number): void {
  seen.set(home, { top, values: new Map(live) });
}

// Сессия закончилась: войти может другой человек. Прошлые слова поиска ему не видны.
export function forgetSeen(): void {
  seen.clear();
}

export const seenTop = (): number => seen.get(home)?.top ?? 0;

export function seenValue<T>(name: string, first: T): T {
  const values = seen.get(home)?.values;
  return values?.has(name) ? (values.get(name) as T) : first;
}

// Значение на экране: leavePlace запишет его. Имя одно на всю CRM: «clients.text».
export function useSeen(name: string, value: unknown): void {
  useLayoutEffect(() => {
    live.set(name, value);
    return () => {
      live.delete(name);
    };
  }, [name, value]);
}

// useState для отбора: после «Назад» он такой, каким его оставили.
export function useKept<T>(name: string, first: T) {
  const pair = useState<T>(() => seenValue(name, first));
  useSeen(name, pair[0]);
  return pair;
}

const WAIT_MS = 5000;
const HANDS = ["wheel", "touchstart", "pointerdown", "keydown"];

// Прокрутка прошлого места. Список приходит позже каркаса: ждём, пока он дорастёт.
// Человек взялся за экран сам — не мешаем.
export function scrollBack(boxes: (Element | null)[], top: number): () => void {
  const set = () => {
    for (const box of boxes) if (box) box.scrollTop = top;
    return boxes.some((box) => box && box.scrollTop >= top - 1);
  };
  let frame = 0;
  const until = Date.now() + WAIT_MS;
  const stop = () => {
    cancelAnimationFrame(frame);
    for (const kind of HANDS) window.removeEventListener(kind, stop);
  };
  const step = () => {
    if (set() || Date.now() > until) stop();
    else frame = requestAnimationFrame(step);
  };
  for (const kind of HANDS) window.addEventListener(kind, stop, { passive: true });
  step();
  return stop;
}

// Окно закрыли крестиком, а его запись осталась последней. Её займёт следующее место или окно:
// 20 открытых и закрытых окон — это 1 запись, и «Назад» не нажимают 20 раз.
const spare = () => Boolean(mark()?.layer) && !layers.some((layer) => layer.at === at);

// Записи впереди стёрты, их номера займут другие места.
function forgetAhead() {
  for (const key of seen.keys()) if (key >= at) seen.delete(key);
}

// CRM открыли по адресу раздела: у первой записи номера ещё нет, «Назад» приняла бы её за новую.
function numberFirst() {
  if (!mark()) window.history.replaceState({ at, layer: false, home }, "");
}

function enter(hash: string, layer: boolean) {
  numberFirst();
  const free = spare();
  if (!free) at += 1;
  if (!layer) home = at;
  forgetAhead();
  const state = { at, layer, home };
  if (free) window.history.replaceState(state, "", hash);
  else window.history.pushState(state, "", hash);
}

// Окно открыто: «Назад» закроет его, а не уйдёт из раздела. Ответ — окно закрыто иначе.
export function openLayer(close: Close): () => void {
  enter(window.location.hash, true);
  const layer = { at, close };
  layers.push(layer);
  return () => {
    const index = layers.indexOf(layer);
    if (index >= 0) layers.splice(index, 1);
  };
}

// Новое место на экране. moved — человек перешёл сам: «Назад» вернёт прошлое место.
// Иначе экран лишь уточнил представление: запись та же, адрес точнее.
export function writePlace(place: Place, moved: boolean): void {
  const hash = placeHash(place);
  shown = hash;
  if (hash === window.location.hash) return;
  if (moved) enter(hash, false);
  else window.history.replaceState({ at, layer: Boolean(mark()?.layer), home }, "", hash);
}

// Выход: следующий человек за этим компьютером начинает со своего первого раздела.
export function forgetPlace(): void {
  shown = "";
  home = at;
  forgetSeen();
  window.history.replaceState({ at }, "", window.location.pathname + window.location.search);
}

// go показывает место и отвечает, изменился ли экран. leave — человек ещё на прошлом месте.
export function watchBack(
  go: (place: Place | null) => boolean,
  leave: () => void = () => undefined,
): () => void {
  numberFirst();
  const step = () => {
    leave();
    // Адрес набрали руками или открыли закладку: браузер сделал запись без номера. Это новое место.
    const typed = !mark();
    if (typed) {
      home = at + 1;
      window.history.replaceState({ at: home, layer: false, home }, "");
    }
    const to = mark()?.at ?? 0;
    home = mark()?.home ?? to;
    const back = to < at;
    const near = to === at - 1;
    at = to;
    let acted = false;
    if (typed) forgetAhead();
    const over = layers.filter((layer) => typed || layer.at > to).sort((a, b) => b.at - a.at);
    for (const layer of over) {
      layers.splice(layers.indexOf(layer), 1);
      if (layer.close() !== false) acted = true;
    }
    // Шаг назад закрыл окно: экран под ним остаётся, даже если он успел сменить представление.
    if (acted && near) {
      if (shown && shown !== window.location.hash) window.history.replaceState(mark(), "", shown);
      return;
    }
    if (go(readPlace(window.location.hash))) acted = true;
    // Запись закрытого окна: на экране ничего не изменилось, шаг человека идёт дальше.
    if (back && !acted) window.history.back();
  };
  window.addEventListener("popstate", step);
  return () => window.removeEventListener("popstate", step);
}

// Окно, меню или диалог поверх места: «Назад» закрывает его, пока on.
// stayed растёт, когда окно отказалось закрыться: следующий «Назад» снова придёт к нему.
export function useLayer(on: boolean, close: Close, stayed = 0): void {
  const latest = useRef(close);
  useLayoutEffect(() => {
    latest.current = close;
  });
  useEffect(() => (on ? openLayer(() => latest.current()) : undefined), [on, stayed]);
}
