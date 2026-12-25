// Место в CRM стоит в адресе страницы: «#/clients/risk» (D-201). «Назад» браузера и жест телефона
// закрывают верхнее окно, затем возвращают прошлое место. Обновление страницы место не теряет.
// Открытая запись стоит в адресе номером: «#/orders/list/order-325» (T73, D-315). Имени и телефона
// клиента в нём нет.
import { useEffect, useLayoutEffect, useRef, useState } from "react";

// Записи, у которых есть адрес, и раздел, в котором ссылка их открывает.
const HOMES = { order: "orders", client: "clients", deal: "clients", claim: "claims" } as const;
export type Card = { kind: keyof typeof HOMES; id: number };
export type Place = { section: string; view: string; card?: Card };

const CARD = Object.keys(HOMES).join("|");
const PLACE = new RegExp(`^#/([a-z_]+)(?:/([a-z0-9_]+))?(?:/(${CARD})-([1-9][0-9]{0,8}))?$`);

export function readPlace(hash: string): Place | null {
  const found = PLACE.exec(hash);
  if (!found) return null;
  const place: Place = { section: found[1], view: found[2] ?? "" };
  if (found[3]) place.card = { kind: found[3] as Card["kind"], id: Number(found[4]) };
  return place;
}

const sameCard = (one?: Card, two?: Card) =>
  one !== undefined && one.kind === two?.kind && one.id === two.id;

export function placeHash({ section, view, card }: Place): string {
  return [`#/${section}`, view, card && `${card.kind}-${card.id}`].filter(Boolean).join("/");
}

// Ссылка для коллеги: раздел записи, а не тот, из которого её открыли.
export function cardLink(card: Card): string {
  const { origin, pathname } = window.location;
  return `${origin}${pathname}${placeHash({ section: HOMES[card.kind], view: "", card })}`;
}

// Запись истории: номер по порядку. layer — запись открытого окна, адрес у неё прежний.
// home — номер места под окнами: по нему находят, что человек там видел.
type Mark = { at?: number; layer?: boolean; home?: number } | null;
// close отвечает false, если окно уже закрыто и ждёт снятия с экрана: шаг «Назад» ему не нужен.
type Close = () => boolean | void;
// left — человек ушёл из этой записи в другой раздел: окно снимет каркас, а запись истории и адрес
// остаются, и «Назад» возвращает к ней, а не к списку под ней (T62, круг 101).
type Layer = { at: number; close: Close; card?: Card; left?: boolean };

const mark = () => window.history.state as Mark;
let at = mark()?.at ?? 0;
let home = mark()?.home ?? at;
// Место, которое сейчас на экране.
let shown = "";
const layers: Layer[] = [];
// Каркас на экране и слушает «Назад».
let watching = false;
// Записи истории, чьё окно человек закрыл крестиком, пока поверх лежала другая запись: меню окна
// тоже занимает свою. «Назад» проходит их и закрытое окно не открывает.
const passed = new Map<number, Card>();
// Номер записи, из которой ушли: следующее место её не занимает. 0 — такой нет.
let kept = 0;

// Что человек видел на месте: отборы, раскрытые страницы списка, прокрутка (D-252). «Назад»
// возвращает его к той же строке, а не к началу списка. Хранит только эта вкладка: слова поиска —
// это имена и телефоны, в адрес и в память браузера они не попадают.
type Seen = { top: number; values: Map<string, unknown> };
const seen = new Map<number, Seen>();
const live = new Map<string, unknown>();

// Список просят открыть с названными отборами (общий поиск, T62, круг 100). Остальные отборы — как
// в новом списке: прошлый город спрятал бы найденное.
let asked: Record<string, unknown> | null = null;
export function askList(values: Record<string, unknown>): void {
  asked = values;
}

// Каркас покажет другой раздел и снимет окна записей.
function leaveCards() {
  for (const layer of layers) if (layer.card) layer.left = true;
}

// Человек уходит с места. Зовут до смены экрана: после неё прокрутки уже нет.
// away — уходит в другой раздел, а не в другое представление этого.
export function leavePlace(top: number, away = false): void {
  asked = null;
  if (away) {
    leaveCards();
    kept = layers.some((layer) => layer.left && layer.at === at) ? at : 0;
  }
  seen.set(home, { top, values: new Map(live) });
}

// Сессия закончилась: войти может другой человек. Прошлые слова поиска ему не видны.
export function forgetSeen(): void {
  seen.clear();
  asked = null;
}

export const seenTop = (): number => seen.get(home)?.top ?? 0;

export function seenValue<T>(name: string, first: T): T {
  if (asked) return name in asked ? (asked[name] as T) : first;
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
const spare = () =>
  Boolean(mark()?.layer) && at !== kept && !layers.some((layer) => layer.at === at);

// Адрес того, что на экране: место и верхняя открытая запись. Окно без адреса (вопрос, выбор
// товара) оставляет адрес записи под ним.
function address(): string {
  const place = readPlace(shown) ?? readPlace(window.location.hash);
  if (!place) return window.location.hash;
  const card = layers.filter((layer) => layer.card).at(-1)?.card;
  return placeHash({ ...place, card });
}

function rewrite() {
  // Экран заблокирован: каркас ушёл вместе с окнами. Адрес помнит запись, вход её вернёт.
  if (!watching) return;
  const hash = address();
  if (hash !== window.location.hash) window.history.replaceState(mark(), "", hash);
}

// Адрес назвал запись: её откроет каркас. Место под окном остаётся без неё: «Назад» закроет окно.
export function takeCard(): Card | null {
  const place = readPlace(window.location.hash);
  if (!place?.card) return null;
  window.history.replaceState(mark(), "", placeHash({ ...place, card: undefined }));
  return place.card;
}

// Записи впереди стёрты, их номера займут другие места.
function forgetAhead() {
  for (const key of seen.keys()) if (key >= at) seen.delete(key);
  for (const key of passed.keys()) if (key >= at) passed.delete(key);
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
export function openLayer(close: Close, card?: Card): () => void {
  // Из карточки открыли диалог: на телефоне он встаёт раньше, чем каркас записал «Сообщения». У них
  // 1 запись на двоих: «Назад» из диалога возвращает прямо в карточку.
  const early = kept > 0 && kept === at;
  if (!early) enter(window.location.hash, true);
  const layer: Layer = { at: early ? at + 1 : at, close, card };
  layers.push(layer);
  if (!early) rewrite();
  return () => {
    const index = layers.indexOf(layer);
    if (index < 0) return;
    layers.splice(index, 1);
    if (layer.left) return;
    // Крестик: запись истории осталась, а окна на экране уже нет — нет его и в адресе.
    if (card) passed.set(layer.at, card);
    rewrite();
  };
}

// Новое место на экране. moved — человек перешёл сам: «Назад» вернёт прошлое место.
// Иначе экран лишь уточнил представление: запись та же, адрес точнее.
export function writePlace(place: Place, moved: boolean): void {
  shown = placeHash(place);
  const hash = moved ? shown : address();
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
  watching = true;
  // Каркас встал заново, например после блокировки: место и номер записи называет адрес.
  at = mark()?.at ?? at;
  home = mark()?.home ?? at;
  shown = window.location.hash;
  const step = () => {
    leave();
    kept = 0;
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
    const place = readPlace(window.location.hash);
    // Запись, которую назвал адрес, открывают, если её окна нет на экране и человек его не закрывал.
    const known =
      layers.some((layer) => layer.at === to) ||
      [...passed].some(([key, card]) => key >= to && sameCard(card, place?.card)) ||
      (!typed && over.some((layer) => sameCard(layer.card, place?.card)));
    if (place && known) delete place.card;
    // «Вперёд» из записи в раздел, куда из неё уходили: она снова останется позади.
    if (place?.section !== readPlace(shown)?.section) leaveCards();
    // Шаг назад закрыл окно: экран под ним остаётся, даже если он успел сменить представление.
    if (acted && near && !place?.card) {
      if (shown) rewrite();
      return;
    }
    shown = window.location.hash;
    if (go(place)) acted = true;
    // Окно этой записи закрыто: адрес его больше не называет.
    rewrite();
    // Запись закрытого окна: на экране ничего не изменилось, шаг человека идёт дальше.
    if (back && !acted) window.history.back();
  };
  window.addEventListener("popstate", step);
  return () => {
    watching = false;
    window.removeEventListener("popstate", step);
  };
}

// Окно, меню или диалог поверх места: «Назад» закрывает его, пока on.
// stayed растёт, когда окно отказалось закрыться: следующий «Назад» снова придёт к нему.
// card — запись, которую показывает окно: она стоит в адресе.
export function useLayer(on: boolean, close: Close, stayed = 0, card?: Card): void {
  const latest = useRef(close);
  useLayoutEffect(() => {
    latest.current = close;
  });
  const { kind, id } = card ?? {};
  useEffect(
    () =>
      on ? openLayer(() => latest.current(), kind && id ? { kind, id } : undefined) : undefined,
    [on, stayed, kind, id],
  );
}

// Шаг внутри окна: «Назад» ведёт к прошлому шагу, как кнопка на экране, а не закрывает всё окно
// (T62, круг 104). leave отвечает, ушёл ли человек: набранное он мог оставить.
export function useStep(on: boolean, leave: () => boolean | Promise<boolean>): void {
  const [stayed, setStayed] = useState(0);
  useLayer(
    on,
    () => {
      void Promise.resolve(leave()).then((left) => {
        if (!left) setStayed((value) => value + 1);
      });
    },
    stayed,
  );
}
