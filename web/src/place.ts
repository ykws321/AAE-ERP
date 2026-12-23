// Место в CRM стоит в адресе страницы: «#/clients/risk» (D-201). «Назад» браузера и жест телефона
// закрывают верхнее окно, затем возвращают прошлое место. Обновление страницы место не теряет.
import { useEffect, useLayoutEffect, useRef } from "react";

export type Place = { section: string; view: string };

export function readPlace(hash: string): Place | null {
  const found = /^#\/([a-z_]+)(?:\/([a-z0-9_]+))?$/.exec(hash);
  return found ? { section: found[1], view: found[2] ?? "" } : null;
}

export function placeHash({ section, view }: Place): string {
  return view ? `#/${section}/${view}` : `#/${section}`;
}

// Запись истории: номер по порядку. layer — запись открытого окна, адрес у неё прежний.
type Mark = { at?: number; layer?: boolean } | null;
// close отвечает false, если окно уже закрыто и ждёт снятия с экрана: шаг «Назад» ему не нужен.
type Close = () => boolean | void;
type Layer = { at: number; close: Close };

const mark = () => window.history.state as Mark;
let at = mark()?.at ?? 0;
// Место, которое сейчас на экране.
let shown = "";
const layers: Layer[] = [];

// Окно закрыли крестиком, а его запись осталась последней. Её займёт следующее место или окно:
// 20 открытых и закрытых окон — это 1 запись, и «Назад» не нажимают 20 раз.
const spare = () => Boolean(mark()?.layer) && !layers.some((layer) => layer.at === at);

function enter(hash: string, layer: boolean) {
  if (spare()) {
    window.history.replaceState({ at, layer }, "", hash);
    return;
  }
  at += 1;
  window.history.pushState({ at, layer }, "", hash);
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
  else window.history.replaceState({ at, layer: Boolean(mark()?.layer) }, "", hash);
}

// Выход: следующий человек за этим компьютером начинает со своего первого раздела.
export function forgetPlace(): void {
  shown = "";
  window.history.replaceState({ at }, "", window.location.pathname + window.location.search);
}

// go показывает место и отвечает, изменился ли экран.
export function watchBack(go: (place: Place | null) => boolean): () => void {
  const step = () => {
    const to = mark()?.at ?? 0;
    const back = to < at;
    const near = to === at - 1;
    at = to;
    let acted = false;
    const over = layers.filter((layer) => layer.at > to).sort((a, b) => b.at - a.at);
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
