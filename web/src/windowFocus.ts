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
    line.scrollIntoView({ block: "nearest" });
    return;
  }
  const bars = [...body.querySelectorAll<HTMLElement>(".actions, .order-actions")].filter(
    (bar) => bar.closest(".modal-body") === body && getComputedStyle(bar).position === "sticky",
  );
  // Строка в самой полосе уже на экране: прокрутка увела бы человека от строки, которую он правил.
  if (bars.some((bar) => bar.contains(line))) return;
  const height = Math.max(0, ...bars.map((bar) => bar.offsetHeight));
  line.style.scrollMarginBottom = `${height + 12}px`;
  line.scrollIntoView({ block: "nearest" });
}
