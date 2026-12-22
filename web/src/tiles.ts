// Сетка плиток (D-202): сколько плиток стоит в ряду при 3 ширинах места, где они стоят.
// Последняя плитка не остаётся в ряду одна: такой ряд читается как ошибка.

export type TileColumns = { mid: number; wide: number; full: number; tail: boolean };

// Меньше пустых мест в последнем ряду лучше. При равенстве берём первый вариант списка.
function best(count: number, options: number[]): number {
  let found = options[0];
  let least = Infinity;
  for (const columns of options) {
    const rest = count % columns;
    const holes = rest === 0 ? 0 : columns - rest;
    if (rest !== 1 && holes < least) {
      found = columns;
      least = holes;
    }
  }
  return found;
}

export function tileColumns(count: number): TileColumns {
  // 1 и 2 плитки не растягиваются на весь ряд: ширина как у 4.
  if (count < 3) return { mid: 4, wide: 4, full: 4, tail: false };
  const mid = best(count, [4, 3]);
  return {
    mid,
    wide: best(count, [5, 4, 3]),
    full: best(count, [6, 5, 4, 3]),
    // 13 плиток: и по 4, и по 3 остаётся 1. Она занимает ряд целиком.
    tail: count % mid === 1,
  };
}
