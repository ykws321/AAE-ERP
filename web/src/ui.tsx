import {
  Children,
  useCallback,
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import type { ChangeEvent, ComponentProps, CSSProperties, ReactNode } from "react";
import { createPortal } from "react-dom";
import { CircleHelp, Ellipsis, Eye, EyeOff, Link, X } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { splitActions } from "./actions";
import { askFirst, setAsker } from "./ask";
import type { Question } from "./ask";
import { textLimit } from "./compose";
import { DAY_FIRST, DAY_LAST, formatCount, formatMoment, groupSum, wholeDay } from "./format";
import { Guard } from "./Guard";
import { windowPlace } from "./faults";
import { isFinal, LIST_MAX, usePhone, usePickedInView, useRoom } from "./hooks";
import type { Searched } from "./hooks";
import { fileLook } from "./links";
import { useLeave } from "./motion";
import { useMenuKeys } from "./menuKeys";
import { copyText } from "./messages";
import { MenuCodes, OnecSince, OpenSection, PageHeading } from "./nav";
import { cardLink, useLayer } from "./place";
import type { Card } from "./place";
import { foreignText } from "./prices";
import { t } from "./strings";
import { tileColumns } from "./tiles";
import type { PriceKind } from "./types";
import { forgetWindow, hasTyped, holdWindow, noteField } from "./typed";
import { showInWindow, startFocus } from "./windowFocus";

// Заголовок страницы: каркас знает представление и раздел, раздел только ставит место.
export function PageTitle() {
  return <h1>{useContext(PageHeading)}</h1>;
}

// Доска этапов: воронка сделок и заказы по этапам. Компьютер: столбцы рядом. Телефон: 1 этап и ряд
// этапов над ним — до второго этапа не нужно листать все карточки первого (T62).
export type StageColumn = {
  key: string;
  title: string;
  total: number;
  note?: string;
  body: ReactNode;
};

export function StageBoard(props: { label: string; columns: StageColumn[] }) {
  const phone = usePhone();
  const [picked, setPicked] = useState("");
  const { columns } = props;
  const open =
    columns.find((column) => column.key === picked) ??
    columns.find((column) => column.total > 0) ??
    columns[0];
  const row = usePickedInView<HTMLDivElement>(open?.key);
  const count = (column: StageColumn) => (
    <span className="num">
      {formatCount(column.total)}
      {column.note && `\u00a0· ${column.note}`}
    </span>
  );
  if (phone && open) {
    return (
      <>
        <div className="stage-tabs" role="group" aria-label={props.label} ref={row}>
          {columns.map((column) => (
            <button
              key={column.key}
              type="button"
              aria-pressed={column.key === open.key}
              onClick={() => setPicked(column.key)}
            >
              {column.title}
              <span className="num">{formatCount(column.total)}</span>
            </button>
          ))}
        </div>
        <section className="board-column" aria-label={open.title}>
          {open.note && open.total > 0 && <p className="muted num">{open.note}</p>}
          {open.body}
        </section>
      </>
    );
  }
  return (
    <div className="board">
      {columns.map((column) => (
        <section className="board-column" key={column.key} aria-label={column.title}>
          <h2>
            {column.title}
            {count(column)}
          </h2>
          {column.body}
        </section>
      ))}
    </div>
  );
}

// Кнопка конца списка, одна на все разделы. Строки не пришли — кнопка говорит это и повторяет:
// раньше вверху экрана стояла ошибка, а кнопка писала «Загрузка…» без конца (T62, круг 123).
export function MoreButton(props: { busy?: boolean; failed?: boolean; onMore: () => void }) {
  const { busy = false, failed = false } = props;
  return (
    <button className="ghost more" type="button" disabled={busy} onClick={props.onMore}>
      {busy ? t.loading : failed ? t.moreFailed : t.more}
    </button>
  );
}

// Конец списка (T62): строк больше, чем показано, — «Показать ещё». Предел выбран — совет искать.
// error и onRetry — отказ чтения этого списка: без них кнопка писала «Загрузка…» без конца.
export function ListMore(props: {
  shown: number;
  total: number;
  size: number;
  onMore: () => void;
  error: string;
  onRetry: () => void;
}) {
  const { shown, total, size, error } = props;
  if (shown >= total) return null;
  if (size >= LIST_MAX) return <p className="muted num">{t.listEnd(shown, total)}</p>;
  const waits = shown < size;
  const failed = waits && error !== "";
  return (
    <MoreButton
      busy={waits && !failed}
      failed={failed}
      onMore={failed ? props.onRetry : props.onMore}
    />
  );
}

// Место для кнопок представления в шапке раздела (T62). Шапка на экране одна, поэтому и место одно.
let headPlace: HTMLElement | null = null;
const headReaders = new Set<() => void>();

function setHeadPlace(node: HTMLElement | null) {
  headPlace = node;
  headReaders.forEach((read) => read());
}

function readHead(read: () => void) {
  headReaders.add(read);
  return () => {
    headReaders.delete(read);
  };
}

// Главная кнопка представления: стоит в шапке раздела, как у всех разделов. Раздел без шапки
// («Сообщения») показывает её строкой над содержимым.
export function HeadAction({ children }: { children: ReactNode }) {
  const place = useSyncExternalStore(readHead, () => headPlace);
  return place ? createPortal(children, place) : <div className="toolbar">{children}</div>;
}

// Шапка раздела, одна на все разделы (T62): заголовок, кнопки, подсказка. На телефоне имя раздела
// стоит в верхней строке, представление — в капсуле: заголовок остаётся для чтения с экрана.
export function SectionHead(props: { hint?: string | string[]; children?: ReactNode }) {
  const actions = Children.toArray(props.children);
  return (
    <>
      <div className="section-head">
        <PageTitle />
        <div className="head-actions">
          {actions}
          <span className="head-slot" ref={setHeadPlace} />
        </div>
      </div>
      {props.hint && <PageHint text={props.hint} />}
    </>
  );
}

// Подсказка раздела. Длинная на телефоне свёрнута в 1 строку: сотрудник читает её 1 раз,
// а место на экране она занимает каждый день (T62).
const LONG_HINT = 90;

export function PageHint({ text }: { text: string | string[] }) {
  const [open, setOpen] = useState(false);
  const parts = [text].flat();
  const lines = parts.map((part) => (
    <p className="muted hint-line" key={part}>
      {part}
    </p>
  ));
  if (parts.join(" ").length <= LONG_HINT) return lines;
  return (
    <div className={open ? "page-hint open" : "page-hint"}>
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
        <CircleHelp aria-hidden="true" />
        {open ? t.shell.hintHide : t.shell.hintShow}
      </button>
      {lines}
    </div>
  );
}

// Редкие действия раздела за 1 кнопкой: главное действие остаётся на виду (T62).
export type Action = {
  label: string;
  icon?: LucideIcon;
  onPick?: () => void;
  // Файл: пункт — ссылка. file — имя файла: бумага и фото открываются, остальное скачивается.
  href?: string;
  file?: string;
  hint?: string;
  danger?: boolean;
  // Кнопка формы: сохраняет по нажатию и по Enter в поле.
  submit?: boolean;
  disabled?: boolean;
};

export function ActionMenu({
  items,
  text,
  disabled,
}: {
  items: Action[];
  text?: string;
  disabled?: boolean;
}) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const close = useCallback(() => setAnchor(null), []);
  if (items.length === 0) return null;
  return (
    <>
      <button
        className={text ? "ghost with-icon" : "ghost icon-only"}
        type="button"
        disabled={disabled}
        aria-label={text ? undefined : t.shell.actions}
        title={t.shell.actions}
        aria-haspopup="true"
        aria-expanded={anchor !== null}
        onClick={(event) => setAnchor(anchor ? null : event.currentTarget)}
      >
        <Ellipsis aria-hidden="true" />
        {text}
      </button>
      {anchor && (
        <Flyout anchor={anchor} label={t.shell.actions} onClose={close}>
          {items.map((item) => (
            <ActionItem key={item.label} item={item} onPicked={close} />
          ))}
        </Flyout>
      )}
    </>
  );
}

// 1 действие: кнопка или ссылка на файл. В меню класс не нужен: вид даёт само меню.
function ActionItem(props: {
  item: Action;
  className?: string;
  disabled?: boolean;
  onPicked?: () => void;
}) {
  const { label, icon: Icon, onPick, href, file, hint, danger, submit } = props.item;
  const look = [props.className, danger && "danger"].filter(Boolean).join(" ") || undefined;
  const body = (
    <>
      {Icon && <Icon aria-hidden="true" />}
      {label}
    </>
  );
  if (href)
    return (
      <a className={look} {...fileLook(href, file ?? "")} title={hint} onClick={props.onPicked}>
        {body}
      </a>
    );
  return (
    <button
      className={look}
      type={submit ? "submit" : "button"}
      title={hint}
      disabled={props.disabled || props.item.disabled}
      onClick={() => {
        props.onPicked?.();
        onPick?.();
      }}
    >
      {body}
    </button>
  );
}

// Действия окна (T62): главное — 1 и всегда на виду. На компьютере рядом стоят ещё 2–4,
// на телефоне остальные ждут в меню «Ещё»: раньше они закрывали половину окна.
// fault — отказ сервера. Полоса всегда на экране, поэтому окно не прыгает к строке ошибки.
export function ActionBar(props: { main?: Action; items: Action[]; busy: boolean; fault: string }) {
  const { shown, hidden } = splitActions(props.items, useRoom(), Boolean(props.main));
  if (!props.main && props.items.length === 0 && !props.fault) return null;
  return (
    <div className="order-actions">
      {props.main && (
        <ActionItem item={props.main} className="primary compact" disabled={props.busy} />
      )}
      {shown.map((item) => (
        <ActionItem
          key={item.label}
          item={item}
          className="ghost with-icon"
          disabled={props.busy}
        />
      ))}
      <ActionMenu items={hidden} text={t.shell.moreActions} disabled={props.busy} />
      {props.fault && <ErrorLine text={props.fault} />}
    </div>
  );
}

// Всплывающее меню у кнопки: меню профиля, группа «Управление» (S62). У колонки разделов стоит
// справа от кнопки, в остальных местах — под ней или над ней: соседние кнопки видны (T62).
// Не выходит за край экрана. Закрывается по нажатию вне меню, после выбора пункта и с
// клавиатуры (menuKeys).
export function Flyout(props: {
  anchor: HTMLElement | null;
  label: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [place, setPlace] = useState<{ left: number; top: number } | null>(null);
  const { anchor, onClose } = props;
  useLeave(box);
  useLayer(true, onClose);

  useEffect(() => {
    const menu = box.current;
    if (!anchor || !menu) return;
    const spot = anchor.getBoundingClientRect();
    const height = menu.offsetHeight;
    const width = menu.offsetWidth;
    const under = spot.bottom + 8;
    if (anchor.closest(".rail") && spot.right + 8 + width <= window.innerWidth - 8) {
      const top = Math.max(8, Math.min(spot.top, window.innerHeight - height - 8));
      setPlace({ left: spot.right + 8, top });
    } else {
      // Под кнопкой, по её правому краю. Кнопка у левого края раздела или окна — по левому:
      // меню не заходит на соседнюю колонку. Кнопка у низа экрана — меню над ней.
      const area = anchor.closest("dialog, main")?.getBoundingClientRect().left ?? 0;
      const flush = spot.right - width;
      const left = flush < area + 8 ? spot.left : flush;
      const top = under + height > window.innerHeight - 8 ? spot.top - height - 8 : under;
      const last = window.innerWidth - width - 8;
      setPlace({ left: Math.max(8, Math.min(left, last)), top: Math.max(8, top) });
    }
  }, [anchor]);
  // До места меню скрыто, а скрытому пункту браузер фокус не даёт.
  useMenuKeys(box, () => anchor, onClose, place !== null);

  useEffect(() => {
    function away(event: PointerEvent) {
      const target = event.target as Node;
      if (box.current?.contains(target) || anchor?.contains(target)) return;
      onClose();
    }
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [anchor, onClose]);

  // Меню стоит в конце страницы, а не внутри колонки: колонка представлений и стекло
  // верхней строки не закрывают его и не сдвигают его координаты.
  return createPortal(
    <div
      ref={box}
      className="flyout"
      role="group"
      aria-label={props.label}
      style={place ? { left: place.left, top: place.top } : { visibility: "hidden" }}
    >
      {props.children}
    </div>,
    // Окно (dialog) лежит в верхнем слое: меню из окна стоит внутри него, иначе оно под окном.
    anchor?.closest("dialog") ?? document.body,
  );
}

// Ответ на нажатие в окне виден сразу (T62): строка встаёт над полосой кнопок, а не под ней.
function useSeen(text: string, page: boolean) {
  const line = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (text) showInWindow(line.current, page);
  }, [text, page]);
  return line;
}

// Окно поверх экрана. Материал — плотная поверхность с тенью. На телефоне окно выезжает снизу.
export function Modal(props: {
  title: string;
  onClose: () => void;
  wide?: boolean;
  // Окно-карточка: свойства слева, работа справа.
  xl?: boolean;
  // Окно-вопрос: уже остальных.
  ask?: boolean;
  sticky?: boolean;
  // Запись, которую показывает окно: стоит в адресе страницы, ссылку отправляют коллеге (T73).
  card?: Card;
  // Окно, которое сохраняет само: закрытие ждёт ответ. false — не сохранилось, окно остаётся.
  beforeClose?: () => Promise<boolean>;
  // Список, который человек собрал нажатиями, отличается от записанного: окно спросит (D-351).
  unsaved?: boolean;
  children: ReactNode;
}) {
  const box = useRef<HTMLDialogElement>(null);
  const heading = useId();
  const [stayed, setStayed] = useState(0);
  useLeave(box);
  // «Назад» закрывает окно так же, как крестик (D-201).
  useLayer(
    true,
    () => {
      if (!box.current?.open) return false;
      void leave();
    },
    stayed,
    props.card,
  );
  useEffect(() => {
    const dialog = box.current;
    return () => forgetWindow(dialog);
  }, []);
  const unsaved = props.unsaved ?? false;
  useEffect(() => holdWindow(box.current, unsaved), [unsaved]);

  // Окно с автосохранением ждёт запись, окно с набранным текстом спрашивает (D-210).
  async function leave() {
    const ready = props.beforeClose
      ? await props.beforeClose()
      : !hasTyped(box.current) || (await askFirst(t.leaveTyped));
    if (ready) box.current?.close();
    else setStayed((value) => value + 1);
  }

  // Esc берём сами: Chrome со 2-го Esc подряд закрывает окно, не слушая отказа. Меню в окне
  // слышит клавишу раньше и гасит её. Поиск с текстом сначала очищает браузер.
  const escape = useRef(leave);
  useLayoutEffect(() => {
    escape.current = leave;
  });
  useEffect(() => {
    const key = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented || event.isComposing) return;
      const at = document.activeElement;
      if (!box.current || at?.closest("dialog") !== box.current) return;
      if (at instanceof HTMLInputElement && at.type === "search" && at.value) return;
      event.preventDefault();
      void escape.current();
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);

  useEffect(() => {
    const dialog = box.current;
    if (!dialog || dialog.open) return;
    dialog.showModal();
    const first = startFocus(dialog);
    first.focus();
    // Фокус прокручивает длинное значение к концу: в поле видно начало названия.
    first.scrollLeft = 0;
  }, []);

  return (
    <dialog
      ref={box}
      tabIndex={-1}
      className={["modal", props.wide && "wide", props.xl && "xl", props.ask && "ask"]
        .filter(Boolean)
        .join(" ")}
      aria-labelledby={heading}
      onClose={(event) => {
        // React поднимает «close» к окну снаружи: «Отмена заказа» закрывала и сам заказ (T62).
        if (event.target === box.current) props.onClose();
      }}
      onCancel={(event) => {
        // Закрытие браузером, например жестом телефона: так же, как крестик.
        if (event.target !== box.current) return;
        event.preventDefault();
        void leave();
      }}
      onFocus={(event) => noteField(box.current, event.target)}
      onClick={(event) => {
        if (!props.sticky && event.target === box.current) void leave();
      }}
    >
      <header className="modal-head">
        <h2 id={heading}>{props.title}</h2>
        {props.card && <CardLink card={props.card} />}
        <button
          className="icon-button"
          type="button"
          aria-label={t.close}
          title={t.close}
          onClick={() => void leave()}
        >
          <X aria-hidden="true" />
        </button>
      </header>
      <div className="modal-body">
        <Guard
          place={() => windowPlace(props.card?.kind)}
          fallen={(cause, again) => <Fell text={t.fell.window} cause={cause} again={again} />}
        >
          {props.children}
        </Guard>
      </div>
    </dialog>
  );
}

const SAID_MS = 4000;

// «Ссылка для коллеги» в шапке окна: в приложении на телефоне строки адреса нет (T73).
function CardLink({ card }: { card: Card }) {
  const [said, setSaid] = useState("");
  // «Скопировано» уходит само. Ссылка, которую человек копирует рукой, остаётся.
  useEffect(() => {
    if (said !== t.cardLink.done) return;
    const timer = window.setTimeout(() => setSaid(""), SAID_MS);
    return () => window.clearTimeout(timer);
  }, [said]);
  async function copy() {
    const link = cardLink(card);
    setSaid((await copyText(link)) ? t.cardLink.done : t.cardLink.failed(link));
  }
  return (
    <>
      <button
        className="icon-button"
        type="button"
        aria-label={t.cardLink.copy}
        title={t.cardLink.copy}
        onClick={() => void copy()}
      >
        <Link aria-hidden="true" />
      </button>
      <span className="card-link-said" role="status">
        {said}
      </span>
    </>
  );
}

// Второе нажатие двойного щелчка не отвечает на вопрос, который только что встал под пальцем.
const ASK_MS = 350;

// Место для вопросов askFirst (D-250). Стоит рядом с разделами: блокировка экрана убирает и вопрос.
export function AskHost() {
  const [asked, setAsked] = useState<{
    question: Question;
    answer: (yes: boolean) => void;
    turn: number;
  }>();
  const turn = useRef(0);
  const waits = useRef<(yes: boolean) => void>(undefined);
  useEffect(() => {
    setAsker(
      (question) =>
        new Promise((answer) => {
          waits.current?.(false);
          waits.current = answer;
          turn.current += 1;
          setAsked({ question, answer, turn: turn.current });
        }),
    );
    return () => {
      setAsker(null);
      waits.current?.(false);
    };
  }, []);
  if (!asked) return null;
  return (
    // У каждого вопроса своё окно. Esc закрывает окно сразу, а «закрыто» браузер сообщает на 5 мс
    // позже: новый вопрос, заданный за это время, получал чужое «нет» и пропадал (T62, круг 72).
    <AskWindow
      key={asked.turn}
      question={asked.question}
      onAnswer={(yes) => {
        setAsked(undefined);
        asked.answer(yes);
      }}
    />
  );
}

function AskWindow(props: { question: Question; onAnswer: (yes: boolean) => void }) {
  const { title, text, yes, danger } = props.question;
  const agreed = useRef(false);
  const born = useRef(0);
  const first = useRef<HTMLButtonElement>(null);
  // Enter отвечает «да», как в окне браузера. Опасный шаг ждёт осознанного нажатия: фокус на «Назад».
  useEffect(() => {
    born.current = performance.now();
    first.current?.focus();
  }, []);
  // Закрывает само окно: браузер возвращает фокус на кнопку, которая спросила.
  const close = (button: HTMLElement) => button.closest("dialog")?.close();
  return (
    <Modal title={title} ask sticky onClose={() => props.onAnswer(agreed.current)}>
      {text && <p>{text}</p>}
      <div className="actions">
        <button
          ref={danger ? first : undefined}
          className="ghost"
          type="button"
          onClick={(event) => close(event.currentTarget)}
        >
          {t.back}
        </button>
        <button
          ref={danger ? undefined : first}
          className={danger ? "primary compact danger" : "primary compact"}
          type="button"
          onClick={(event) => {
            if (event.timeStamp - born.current < ASK_MS) return;
            agreed.current = true;
            close(event.currentTarget);
          }}
        >
          {yes}
        </button>
      </div>
    </Modal>
  );
}

// Сохранённый выбор, которого в списке больше нет: сотрудника отключили, тип цены ушёл из 1С,
// с номера сняли отправку. Без своей строки список показывал первую — чужую (T62, круг 59).
export function KeptOption(props: {
  value: number | null;
  among: { id: number }[];
  name?: string | null;
}) {
  const { value, among, name } = props;
  if (!value || among.some((item) => item.id === value)) return null;
  return (
    <option value={value} disabled>
      {name ? t.keptOption(name) : t.keptUnknown}
    </option>
  );
}

// Почему типа цен нет в выборе: он не в тенге (D-353). Молчащий список выглядел бы сбоем обмена.
// bare — типы без НДС: агент и сайт о НДС не говорят, такую цену называет менеджер (D-354).
export function ForeignTypes(props: { rows?: PriceKind[]; bare?: string[] }) {
  const text = foreignText(props.rows);
  const bare = props.bare ?? [];
  return (
    <>
      {text && <small className="form-hint">{text}</small>}
      {bare.length > 0 && <small className="form-hint">{t.bareTypes(bare)}</small>}
    </>
  );
}

// Кому отдать работу. Кто в отпуске, стоит в списке, но не выбирается: сервер ответит отказом.
export function PeopleOptions(props: { people: { id: number; name: string; away?: boolean }[] }) {
  return props.people.map((person) => (
    <option key={person.id} value={person.id} disabled={person.away}>
      {person.away ? t.personAway(person.name) : person.name}
    </option>
  ));
}

// Строка с товаром, которого в каталоге больше нет: его сняли в 1С или он стал копией. Отказ
// сервера говорил «Уберите строку», а какую — экран не показывал (T62, круг 60).
export function GoneProduct() {
  return (
    <small className="gone-product">
      <span className="badge status-refused">{t.goneProduct}</span> {t.goneProductHint}
    </small>
  );
}

// Плитки чисел: сколько их в ряду, решает tileColumns по их числу и по ширине места.
export function Tiles(props: { kind?: string; children: ReactNode }) {
  const { mid, wide, full, tail } = tileColumns(Children.toArray(props.children).length);
  const name = ["stat-tiles", props.kind, tail && "tail"].filter(Boolean).join(" ");
  return (
    <div className="tiles-box">
      <div
        className={name}
        style={{ "--mid": mid, "--wide": wide, "--full": full } as CSSProperties}
      >
        {props.children}
      </div>
    </div>
  );
}

export function Empty({
  title,
  hint,
  children,
}: {
  title: string;
  hint?: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty">
      <b>{title}</b>
      {hint && <p>{hint}</p>}
      {children}
    </div>
  );
}

// Текст отправил в другой раздел — рядом кнопка туда (T62): человек не ищет его в меню.
// name — имя места, как в тексте. Раздела нет в меню — нет и кнопки.
export function SectionLink(props: { section: string; view?: string; name: string }) {
  const open = useContext(OpenSection);
  if (!useContext(MenuCodes).includes(props.section)) return null;
  return (
    <button type="button" className="link" onClick={() => open(props.section, props.view)}>
      {t.shell.openPlace(props.name)}
    </button>
  );
}

// Обмен с 1С стоит — экран говорит, чего он из-за этого не знает и что проверить (T62, круг 81).
// Время среза серой строкой человек не замечал: 6 дней разницы выглядели как сегодня.
// otherwise — что стоит на этом месте, пока обмен идёт: например, обещание срока.
export function OnecLate(props: { what: keyof typeof t.onecLate.now; otherwise?: ReactNode }) {
  const since = useContext(OnecSince);
  if (!since) return props.otherwise ?? null;
  return (
    <p className="alert-line warn num" role="status">
      {t.onecLate.since(formatMoment(since))} {t.onecLate.now[props.what]}{" "}
      <SectionLink section="console" view="onec" name={t.menu.console} />
    </p>
  );
}

// Итог действия в форме: успех (зелёная строка) или ошибка.
export type Note = { ok: boolean; text: string } | null;

export function NoteLine({ note }: { note: Note }) {
  const line = useSeen(note?.text ?? "", true);
  if (!note) return null;
  return (
    <p ref={line} className={note.ok ? "ok-line" : "error"} role={note.ok ? "status" : "alert"}>
      {note.text}
    </p>
  );
}

// Поле суммы: разряды разделены — «5 000 000», а не «5000000». Вход в поле текст не меняет: пробелы
// убирались, выделение пропадало, и Tab с набором «7000000» давал 50 000 007 000 000 (T62, круг 111).
// Печатает человек — стоит то, что он набрал; ушёл из поля — разряды расставлены заново.
export function MoneyInput({
  value,
  onChange,
  ...rest
}: Omit<ComponentProps<"input">, "value" | "onChange"> & {
  value: string;
  onChange: (value: string) => void;
}) {
  const [typed, setTyped] = useState<string | null>(null);
  const plain = (text: string) => text.replace(/\s/g, "");
  return (
    <input
      className="num"
      inputMode="decimal"
      autoComplete="off"
      {...rest}
      // Экран поставил своё число (сохранил, отменил) — видно его, а не набранное раньше.
      value={typed !== null && plain(typed) === value ? typed : groupSum(value)}
      onBlur={() => setTyped(null)}
      // Для человека сумма — 1 слово, а браузер выделял 3 цифры между пробелами.
      onDoubleClick={(event) => event.currentTarget.select()}
      onChange={(event) => {
        setTyped(event.target.value);
        onChange(plain(event.target.value));
      }}
    />
  );
}

// Файл в окне с кнопкой отправки. Тот же файл после правки в Excel браузер новым не считает и о
// выборе молчит: поэтому выбор открыли — прежний файл снят (T62, круг 112).
export function FilePick(props: {
  accept: string;
  required?: boolean;
  onPick: (file: File | null) => void;
}) {
  return (
    <input
      type="file"
      accept={props.accept}
      required={props.required}
      onClick={(event) => {
        event.currentTarget.value = "";
        props.onPick(null);
      }}
      onChange={(event) => props.onPick(event.target.files?.[0] ?? null)}
    />
  );
}

// acted — ответ на нажатие в строке списка: он виден и под нижней карточкой (FaultLine).
export function ErrorLine(props: {
  text: string;
  onRetry?: () => void;
  retryText?: string;
  acted?: boolean;
}) {
  const { text, onRetry, retryText = t.retry, acted = false } = props;
  const line = useSeen(text, acted);
  return (
    <p ref={line} className="error" role="alert">
      {text}{" "}
      {onRetry && (
        <button className="link" type="button" onClick={onRetry}>
          {retryText}
        </button>
      )}
    </p>
  );
}

// Что стоит на месте упавшего (Guard): ошибка, путь дальше и причина на снимок экрана.
export function Fell(props: { text: string; cause: string; again: () => void; button?: string }) {
  return (
    <div className="fell">
      <ErrorLine text={props.text} onRetry={props.again} retryText={props.button} />
      <p className="muted">
        <small>{t.fell.cause(props.cause)}</small>
      </p>
    </div>
  );
}

// Окно поверх раздела упало целиком: раздел под ним работает, крестик его закрывает.
export function WindowGuard(props: { place: string; onClose: () => void; children: ReactNode }) {
  return (
    <Guard
      place={() => props.place}
      fallen={(cause, again) => (
        <Modal title={t.fell.windowTitle} onClose={props.onClose}>
          <Fell text={t.fell.window} cause={cause} again={again} />
        </Modal>
      )}
    >
      {props.children}
    </Guard>
  );
}

// Ошибка действия в окне стоит у своей кнопки (T62, круг 42). Строка вверху длинного окна уводила
// человека от поля: «Выберите отзыв клиента» — а отзыв ниже экрана. at — какое действие не прошло.
// gone — строку уже закрыл другой человек (hooks.refusal): onFresh читает список заново.
export type Fault = { at: string; text: string; gone?: boolean } | null;
export function FaultLine(props: { fault: Fault; at: string; onFresh?: () => void }) {
  const { fault, at, onFresh } = props;
  if (fault?.at !== at) return null;
  return (
    <ErrorLine
      text={fault.text}
      onRetry={fault.gone ? onFresh : undefined}
      retryText={t.refreshList}
      acted
    />
  );
}

// Данных ещё нет: идёт чтение или оно не удалось. Без «Повторить» человек на телефоне закрывал
// окно и открывал его снова (T62, круг 39).
export function Reading({ error, onRetry }: { error: string; onRetry?: () => void }) {
  if (error) return <ErrorLine text={error} onRetry={isFinal(error) ? undefined : onRetry} />;
  return <p className="muted loading">{t.loading}</p>;
}

// Что с поиском в форме: идёт, ничего не нашлось, ошибка. Молчащее поле человек читает как
// «не работает», а ошибку связи — как «такого нет». left — сколько найденных строк ещё не выбрано.
export function SearchNote(props: { search: Searched<unknown>; none: string; left?: number }) {
  const { rows, busy, done, error } = props.search;
  if (error) return <ErrorLine text={error} onRetry={props.search.retry} />;
  const offered = rows.length > 0 && props.left !== 0;
  // Прошлые строки стоят на месте, но бледнеют и не нажимаются: они ответ на старый текст.
  if (offered) return busy ? <i className="search-late" aria-hidden="true" /> : null;
  const line = busy ? t.lookup.busy : rows.length > 0 ? t.lookup.taken : done ? props.none : "";
  if (!line) return null;
  return (
    <p className="muted" role="status">
      {line}
    </p>
  );
}

// Подбор отдаёт первые строки ответа и молчал об этом: нужного товара в них нет — и человек
// решал, что товара нет в каталоге (T62, круг 66). limit — сколько строк отдаёт сервер.
export function SearchCut({ search, limit }: { search: Searched<unknown>; limit: number }) {
  if (search.rows.length < limit) return null;
  return <p className="muted search-cut">{t.lookup.cut}</p>;
}

// Поле пароля с кнопкой «показать». Человек видит, что он ввёл.
// Дата периода: список читается сразу, без кнопки. Пока человек печатает, поле держит его цифры:
// журнал спрашивал данные на каждой цифре года, а «Оплаты» сбивали месяц — 12.01 вставало как
// 12.12 (T62, круг 111). Наверх идёт целая дата или пустое поле, недописанная — нет.
export function DayField(props: {
  label: string;
  value: string;
  onChange: (day: string) => void;
  min?: string;
  max?: string;
}) {
  const [typed, setTyped] = useState<string | null>(null);
  return (
    <label className="day-field">
      <span>{props.label}</span>
      <input
        type="date"
        min={props.min || DAY_FIRST}
        max={props.max || DAY_LAST}
        value={typed ?? props.value}
        onChange={(event) => {
          const day = event.target.value;
          setTyped(day);
          if (day ? wholeDay(day) : !event.target.validity.badInput) props.onChange(day);
        }}
        onBlur={(event) => {
          setTyped(null);
          event.target.value = props.value;
        }}
      />
    </label>
  );
}

export function PasswordField(props: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  autoComplete: "current-password" | "new-password" | "off";
}) {
  const [shown, setShown] = useState(false);
  const Icon = shown ? EyeOff : Eye;
  const hint = shown ? t.hidePassword : t.showPassword;
  return (
    <label className="field">
      {props.label}
      <span className="password">
        <input
          type={shown ? "text" : "password"}
          autoComplete={props.autoComplete}
          required
          value={props.value}
          onChange={(event) => props.onChange(event.target.value)}
        />
        <button
          className="icon-button"
          type="button"
          aria-label={hint}
          title={hint}
          onClick={() => setShown(!shown)}
        >
          <Icon aria-hidden="true" />
        </button>
      </span>
    </label>
  );
}

// Слова для подсказки: поле называет их через list. Своё слово тоже можно набрать.
export function WordList({ id, words }: { id: string; words: string[] }) {
  return (
    <datalist id={id}>
      {words.map((word) => (
        <option key={word} value={word} />
      ))}
    </datalist>
  );
}

// Текст с пределом (D-352). Своё maxLength браузер выполняет молча: конец вставленного текста
// пропадает, и клиенту ушёл бы обрывок. Здесь лишнее остаётся в поле, счётчик краснеет, а форма
// не отправляется. Предел считает и сервер: знаки, а не пары кодов, без пробелов по краям.
type LongTextProps = Omit<ComponentProps<"textarea">, "maxLength" | "value" | "onChange"> & {
  limit: number;
  value: string;
  onChange: (event: ChangeEvent<HTMLTextAreaElement | HTMLInputElement>) => void;
  // Поле в 1 строку: тема письма, адрес доставки.
  line?: boolean;
  list?: string;
};
export function LongText({ limit, line, list, rows, ...rest }: LongTextProps) {
  const box = useRef<HTMLTextAreaElement & HTMLInputElement>(null);
  const id = useId();
  const length = [...rest.value.trim()].length;
  const { show, over } = textLimit(length, limit);
  const text = over > 0 ? t.textOver(limit, over) : "";
  useLayoutEffect(() => box.current?.setCustomValidity(text), [text]);
  const field = {
    ...(rest as ComponentProps<"input"> & ComponentProps<"textarea">),
    ref: box,
    "aria-invalid": over > 0 || undefined,
    "aria-describedby": show ? id : rest["aria-describedby"],
  };
  return (
    <>
      {line ? <input type="text" list={list} {...field} /> : <textarea rows={rows} {...field} />}
      {show && (
        <small id={id} className={over > 0 ? "text-limit over" : "text-limit"}>
          {over > 0 && <span role="alert">{text}</span>}
          <span className="num">{t.chat.textCount(length, limit)}</span>
        </small>
      )}
    </>
  );
}

export function TextField(props: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  type?: "text" | "email" | "tel" | "date";
  autoComplete?: string;
  // Клавиатура телефона: цифры для БИН, адрес для сайта.
  inputMode?: "numeric" | "url";
  required?: boolean;
  // Границы даты.
  min?: string;
  max?: string;
  hint?: string;
  // Значение видно, а менять его этому сотруднику нельзя: почему — говорит hint.
  disabled?: boolean;
  // Имя списка подсказок WordList.
  list?: string;
}) {
  return (
    <label className="field">
      {props.label}
      <input
        type={props.type ?? "text"}
        disabled={props.disabled}
        list={props.list}
        min={props.min}
        max={props.max}
        autoComplete={props.autoComplete ?? "off"}
        inputMode={props.inputMode}
        required={props.required}
        value={props.value}
        onChange={(event) => props.onChange(event.target.value)}
      />
      {props.hint && <small className="form-hint">{props.hint}</small>}
    </label>
  );
}
