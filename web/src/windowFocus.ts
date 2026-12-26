// Фокус и ответ окна (T62). Правило 1: курсор стоит в первом поле, а не на крестике.
// Правило 2: строка с итогом действия видна сразу, даже если окно прокручено.

const CONTROLS = "a[href], button, input, select, textarea, summary, [tabindex]";
const FIELDS =
  'input:not([type="checkbox"], [type="radio"], [type="file"], [type="hidden"]), select, textarea';

// На компьютере окно, которое начинается с поля, сразу ждёт ввод. Иначе фокус у самого окна:
// Esc и Tab работают, рамка вокруг крестика не стоит. На телефоне поле открыло бы клавиатуру:
// её просит только окно поиска, где кроме набора делать нечего (data-type).
export function startFocus(dialog: HTMLElement, mouse = hasMouse()): HTMLElement {
  const typed = dialog.querySelector<HTMLElement>("[data-type]");
  if (typed) return typed;
  if (!mouse) return dialog;
  // Окно действия лежит внутри окна заказа: берётся только своя часть, без крестика и шапки.
  const body = dialog.querySelector(":scope > .modal-body");
  const controls = [...(body?.querySelectorAll<HTMLElement>(CONTROLS) ?? [])];
  const first = controls.find((item) => !item.matches(":disabled") && !item.closest("[hidden]"));
  return first?.matches(FIELDS) ? first : dialog;
}

function hasMouse(): boolean {
  return window.matchMedia?.("(pointer: fine)").matches ?? false;
}

// Полоса кнопок стоит у нижнего края окна и закрывает низ текста: строка встаёт над ней.
// page — строка отвечает на нажатие и вне окна: под нижней карточкой её закрывало меню телефона
// (T62, круг 55). Ошибка чтения экран не двигает: она приходит и без нажатия.
export function showInWindow(line: HTMLElement | null, page = false) {
  const body = line?.closest<HTMLElement>(".modal-body");
  if (!line || (!body && !page)) return;
  if (!body) {
    line.style.scrollMarginBottom = `${roomBelow(line) + heldBelow()}px`;
    line.scrollIntoView({ block: "nearest" });
    return;
  }
  const bars = [...body.querySelectorAll<HTMLElement>(".actions, .order-actions")].filter(
    (bar) => bar.closest(".modal-body") === body && getComputedStyle(bar).position === "sticky",
  );
  // Строка в самой полосе уже на экране: прокрутка увела бы человека от строки, которую он правил.
  if (bars.some((bar) => bar.contains(line))) return;
  const height = Math.max(0, ...bars.map((bar) => bar.offsetHeight));
  const next = bars.includes(line.nextElementSibling as HTMLElement) ? 0 : roomBelow(line);
  line.style.scrollMarginBottom = `${height + 12 + next}px`;
  line.scrollIntoView({ block: "nearest" });
}

// Полоса выбранных строк («Написать первым: 1») висит над низом страницы и закрывала кнопку,
// которую просят нажать ещё раз (T62, круг 141). 24 — её отступ от края и зазор над ней.
function heldBelow(): number {
  const bar = document.querySelector<HTMLElement>("main .pick-bar");
  return bar ? bar.offsetHeight + 24 : 0;
}

// «Нажмите ещё раз», а сама кнопка стоит под этой строкой: ошибка сдвигала её за край экрана
// (T62, круг 110). Высокий блок целиком не нужен: хватает первого ряда кнопок.
function roomBelow(line: HTMLElement): number {
  const next = line.nextElementSibling as HTMLElement | null;
  const pressed = next?.matches("button") || next?.querySelector("button");
  return next && pressed ? Math.min(next.offsetHeight, 96) + 12 : 0;
}
