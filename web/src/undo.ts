// «Вернуть» после шага в 1 нажатие (T62, D-237): что сделано и как это вернуть. Человек промахнулся
// на телефоне, и строка ушла из списка: вернуть её было нечем. Полосу рисует UndoBar.tsx.
export const UNDO_SHOWN = 60_000;

export type UndoOffer = {
  id: number;
  text: string;
  back: () => Promise<unknown>;
  after: () => void;
};

let offer: UndoOffer | null = null;
let count = 0;
const watchers = new Set<() => void>();

export const readUndo = () => offer;

function put(next: UndoOffer | null) {
  offer = next;
  watchers.forEach((tell) => tell());
}

export function watchUndo(tell: () => void) {
  watchers.add(tell);
  return () => {
    watchers.delete(tell);
  };
}

// text — что сделано. back — запрос возврата. after — прочитать список заново.
export function offerUndo(text: string, back: () => Promise<unknown>, after: () => void) {
  count += 1;
  put({ id: count, text, back, after });
}

export const dropUndo = () => put(null);
