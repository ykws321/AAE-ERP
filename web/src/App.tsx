import {
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type { FormEvent } from "react";
import {
  Bot,
  Boxes,
  ChevronDown,
  PanelLeftClose,
  PanelLeftOpen,
  RefreshCw,
  Search,
  TrendingUp,
  FlaskConical,
  MessageSquareWarning,
  ChartColumn,
  ClipboardList,
  Ellipsis,
  FileText,
  Globe,
  History,
  KeyRound,
  ListChecks,
  LogOut,
  Megaphone,
  MessageCircle,
  Package,
  Settings,
  SlidersHorizontal,
  Sun,
  Tags,
  UserRound,
  Users,
  Wallet,
  Warehouse,
  X,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { DOT, formatCount, fullName } from "./format";
import { browserStore } from "./browser";
import {
  ApiError,
  fetchLock,
  fetchMe,
  fetchSetup,
  login,
  loginCode,
  logout,
  postJson,
  reopen,
  SESSION_END,
  unlock,
  watchSession,
  watchView,
} from "./api";
import type { LockState, SessionEnd } from "./api";
import { watchActivity } from "./activity";
import { watchWheel } from "./wheel";
import type { Me } from "./api";
import type { ChatStart } from "./types";
import {
  MenuCodes,
  CardTurn,
  Waits,
  OnecSince,
  OpenClient,
  OpenDialog,
  OpenOrder,
  GoView,
  OpenSection,
  PageHeading,
  StartView,
  TellUnread,
  Unread,
  ViewsSlot,
  rowMark,
} from "./nav";
import type { SectionViews } from "./nav";
import { reload, useFresh } from "./fresh";
import {
  fitNames,
  useCurrentInView,
  usePickedInView,
  useClaimsWait,
  useFilesDue,
  useOnecSince,
  useReveal,
  useAlertsHere,
  useUnread,
} from "./hooks";
import {
  askList,
  forgetPlace,
  forgetSeen,
  leavePlace,
  readPlace,
  scrollBack,
  seenTop,
  takeCard,
  watchBack,
  writePlace,
} from "./place";
import type { Card, Place } from "./place";
import { findable } from "./find";
import { Guard } from "./Guard";
import Tour from "./Tour";
import { ended, guideSteps, OfferGuide, startAt } from "./guide";
import type { Chapter, GuideStep } from "./guide";
import { canWrite, rightsNews } from "./rights";
import type { RightsNews } from "./rights";
import type { Go } from "./find";
import { forgetTyped, same, typedNow, watchLeaving } from "./typed";
import Access from "./sections/Access";
import Agent from "./sections/Agent";
import Audit from "./sections/Audit";
import Reports from "./sections/Reports";
import Campaigns from "./sections/Campaigns";
import Site from "./sections/Site";
import Claims, { ClaimWindow } from "./sections/Claims";
import Samples from "./sections/Samples";
import Stock from "./sections/Stock";
import StockOutbox from "./sections/StockOutbox";
import CatalogQueue from "./sections/CatalogQueue";
import Chat from "./sections/Chat";
import Console from "./sections/Console";
import MyDay from "./sections/MyDay";
import Clients from "./sections/Clients";
import ClientWindow from "./sections/ClientWindow";
import DealWindow from "./sections/DealWindow";
import OrderWindow from "./sections/OrderWindow";
import Products from "./sections/Products";
import Documents from "./sections/Documents";
import FindWindow from "./sections/FindWindow";
import Orders from "./sections/Orders";
import Payments from "./sections/Payments";
import PayReminder from "./sections/PayReminder";
import { PaperHost } from "./sections/PaperHost";
import { guardDrop } from "./drop";
import Prices from "./sections/Prices";
import Profile from "./sections/Profile";
import SecondFactorGate, { CodeField } from "./sections/SecondFactor";
import SetupForm from "./sections/Setup";
import { ViewBand } from "./sections/Views";
import { errorText, sectionName, sectionShort, t } from "./strings";
import "./App.css";
import "./sections.css";
import {
  hasViewsColumn,
  moreGroups,
  pageClass,
  pageTitle,
  railEntries,
  readRailOpen,
  saveRailOpen,
} from "./shell";
import type { RailEntry } from "./shell";
import {
  AskHost,
  ErrorLine,
  Fell,
  Flyout,
  Modal,
  PageTitle,
  PasswordField,
  WindowGuard,
} from "./ui";
import { UndoBar } from "./UndoBar";

const ICONS: Record<string, LucideIcon> = {
  my_day: Sun,
  clients: Users,
  orders: ClipboardList,
  payments: Wallet,
  chat: MessageCircle,
  products: Package,
  prices: Tags,
  campaigns: Megaphone,
  site: Globe,
  reports: ChartColumn,
  stock: Warehouse,
  documents: FileText,
  catalog_queue: ListChecks,
  console: SlidersHorizontal,
  audit: History,
  access: KeyRound,
  agent: Bot,
  samples: FlaskConical,
  claims: MessageSquareWarning,
};

// Значки групп колонки разделов (D-166).
const GROUP_ICONS: Record<string, LucideIcon> = {
  goods: Boxes,
  growth: TrendingUp,
  admin: Settings,
};

type State =
  | { kind: "loading" }
  | { kind: "failed" }
  | { kind: "anonymous"; why?: string }
  | { kind: "locked"; typed?: boolean }
  | { kind: "setup"; code: boolean }
  | { kind: "user"; me: Me };

const START_MS = 15_000;

// Упал сам каркас или экран входа: меню нет, остаётся начать заново. Адрес забываем: виноватым мог
// быть он.
export default function App() {
  return (
    <Guard
      place={() => "page"}
      fallen={(cause) => (
        <div className="center">
          <Fell text={t.fell.page} cause={cause} again={reopen} button={t.fell.restart} />
        </div>
      )}
    >
      <Root />
    </Guard>
  );
}

function Root() {
  const [state, setState] = useState<State>({ kind: "loading" });
  // CRM не ответила при открытии: вкладка пробует сама. В приложении на телефоне нет кнопки
  // «Обновить», и человек остался бы на этом экране (T62).
  const [turn, setTurn] = useState(0);
  const failed = state.kind === "failed";
  useEffect(() => {
    if (!failed) return;
    const again = () => setTurn((value) => value + 1);
    const timer = window.setInterval(again, START_MS);
    window.addEventListener("online", again);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("online", again);
    };
  }, [failed]);

  useEffect(() => {
    let active = true;
    fetchMe()
      .then(async (me) => {
        if (me === "locked") return { kind: "locked" } as State;
        if (me !== "anonymous") return { kind: "user", me } as State;
        // Никто не вошёл. В пустой системе вместо входа идёт экран первого запуска.
        const first = await fetchSetup();
        return (
          first.needed ? { kind: "setup", code: first.code } : { kind: "anonymous" }
        ) as State;
      })
      .then((next) => {
        if (active) setState(next);
      })
      .catch(() => {
        if (active) setState({ kind: "failed" });
      });
    return () => {
      active = false;
    };
  }, [turn]);

  // Сервер закрыл сессию (S95): экран с данными уходит сразу, на любом разделе.
  useEffect(() => {
    const end = (event: Event) => {
      const kind = (event as CustomEvent<SessionEnd>).detail;
      // Окно под замком не держим: данные уходят с экрана. О набранном в нём говорим вслух.
      const typed = typedNow();
      setState((now) => {
        if (now.kind === "locked" && kind === "locked") return now;
        if (now.kind !== "user" && now.kind !== "locked") return now;
        return kind === "locked" ? { kind, typed } : { kind };
      });
    };
    window.addEventListener(SESSION_END, end);
    return () => window.removeEventListener(SESSION_END, end);
  }, []);

  // Чей экран стоит во вкладке. Блокировка его не меняет, выход забывает.
  const owner = useRef<number | null>(null);
  useEffect(() => {
    if (state.kind === "user") owner.current = state.me.id;
    if (state.kind === "anonymous") owner.current = null;
  }, [state]);
  // Кто вошёл на самом деле. Другой человек — чужие данные уходят с экрана, вкладка грузит своё.
  const settle = useCallback((me: Me) => {
    if (owner.current !== null && owner.current !== me.id) reopen();
    // Права того же человека могли смениться: новый ответ доходит до экрана, прежний его не трогает.
    else setState((now) => (now.kind === "user" && same(now.me, me) ? now : { kind: "user", me }));
  }, []);

  // Действия человека продлевают сессию. Простой проверяет сервер: он и решает, закрыть ли экран.
  const working = state.kind === "user";
  useEffect(() => (working ? watchActivity(settle) : undefined), [working, settle]);
  // В другой вкладке вошли, вышли или открыли экран: эта вкладка сразу показывает то же.
  useEffect(
    () =>
      watchSession(() => {
        fetchMe()
          .then((me) => {
            if (typeof me !== "string") settle(me);
            else window.dispatchEvent(new CustomEvent<SessionEnd>(SESSION_END, { detail: me }));
          })
          .catch(() => undefined); // нет связи: вкладку сверит проверка раз в минуту
      }),
    [settle],
  );
  useEffect(watchWheel, []);
  useEffect(() => watchView(), []);
  useEffect(() => guardDrop(), []);
  useEffect(() => watchLeaving(), []);
  const out = state.kind === "anonymous";
  useEffect(() => {
    if (!out) return;
    forgetTyped();
    forgetSeen();
  }, [out]);
  // Вход, выход и блокировка меняют экран целиком: новая версия CRM встаёт в этот миг (D-218).
  const { newer, renew } = useFresh();
  const latestRenew = useRef(renew);
  useEffect(() => {
    latestRenew.current = renew;
  });
  useEffect(() => latestRenew.current(), [state.kind]);

  return (
    <>
      {state.kind === "loading" && <p className="center loading">{t.loading}</p>}
      {state.kind === "failed" && (
        <div className="center">
          <ErrorLine text={t.loadError} onRetry={() => setTurn((value) => value + 1)} />
        </div>
      )}
      {state.kind === "anonymous" && (
        <LoginForm why={state.why} onLogin={(me) => setState({ kind: "user", me })} />
      )}
      {state.kind === "locked" && (
        <LockScreen
          typed={state.typed ?? false}
          onOpen={(me) => setState({ kind: "user", me })}
          onLogout={(why) => {
            void logout().finally(() => setState({ kind: "anonymous", why }));
          }}
        />
      )}
      {state.kind === "setup" && (
        <SetupForm
          needCode={state.code}
          brand={<BrandLine />}
          onDone={(me) => setState({ kind: "user", me })}
        />
      )}
      {state.kind === "user" && state.me.second_factor_setup && (
        <SecondFactorGate
          me={state.me}
          brand={<BrandLine />}
          onDone={(me) => setState({ kind: "user", me })}
          onLogout={() => {
            void logout().finally(() => setState({ kind: "anonymous" }));
          }}
        />
      )}
      {state.kind === "user" && !state.me.second_factor_setup && (
        <>
          {state.me.viewed && <ViewBand me={state.me} />}
          <Shell
            me={state.me}
            newer={newer}
            onRenew={renew}
            onLogout={() => setState({ kind: "anonymous" })}
          />
          <AskHost />
          <PaperHost />
        </>
      )}
    </>
  );
}

function Brand() {
  return (
    <p className="brand">
      {t.company}
      <small>{t.product}</small>
    </p>
  );
}

// Знак и имя компании в 1 строке: вход и первый запуск.
// Логотип-ярлык компании и имя системы: вход и первый запуск (D-166).
function BrandLine() {
  return (
    <div className="brand-line">
      <img className="brand-label" src="/brand/aae-label.png" alt={t.company} />
      <p className="brand">
        {t.product}
        <small>{t.company}</small>
      </p>
    </div>
  );
}

// Пароль набран русскими буквами: точки в поле этого не показывают, а причина чаще всего в этом.
const layoutHint = (password: string) =>
  /\p{Script=Cyrillic}/u.test(password) ? ` ${t.login.layout}` : "";

// Код этих отказов ничего не даёт: экран возвращается к паролю и говорит почему.
const CODE_OVER = ["code_expired", "too_many_attempts", "email_locked"];

function LoginForm({ onLogin, why = "" }: { onLogin: (me: Me) => void; why?: string }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  // Пароль верен, вход ждёт код приложения (второй фактор).
  const [asking, setAsking] = useState(false);
  const [code, setCode] = useState("");
  const [error, setError] = useState(why);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const step = await login(email, password);
      if ("email" in step && step.email) {
        onLogin(step);
        return;
      }
      setAsking(true);
      setCode("");
      setBusy(false);
    } catch (problem) {
      const known = problem instanceof ApiError ? problem.code : "server_error";
      const hint = known === "invalid_credentials" ? layoutHint(password) : "";
      setError(errorText(known) + hint);
      setBusy(false);
    }
  }

  async function submitCode(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      onLogin(await loginCode(code));
    } catch (problem) {
      const known = problem instanceof ApiError ? problem.code : "server_error";
      setError(errorText(known));
      if (CODE_OVER.includes(known)) {
        setAsking(false);
        setPassword("");
      }
      setBusy(false);
    }
  }

  if (asking) {
    return (
      <main className="login">
        <form className="surface" onSubmit={submitCode}>
          <BrandLine />
          <h1>{t.login.codeTitle}</h1>
          <p className="muted">{t.login.codeHint}</p>
          <CodeField value={code} onChange={setCode} />
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <button className="primary" type="submit" disabled={busy}>
            {busy ? t.login.wait : t.login.codeSubmit}
          </button>
          <p className="muted login-help">{t.login.codeHelp}</p>
          <button
            className="link"
            type="button"
            onClick={() => {
              setAsking(false);
              setPassword("");
              setError("");
            }}
          >
            {t.login.again}
          </button>
        </form>
      </main>
    );
  }

  return (
    <main className="login">
      <form className="surface" onSubmit={submit}>
        <BrandLine />
        <h1>{t.login.title}</h1>
        <label>
          {t.login.email}
          <input
            type="email"
            autoComplete="username"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </label>
        <PasswordField
          label={t.login.password}
          autoComplete="current-password"
          value={password}
          onChange={setPassword}
        />
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <button className="primary" type="submit" disabled={busy}>
          {busy ? t.login.wait : t.login.submit}
        </button>
        <p className="muted login-help">{t.login.help}</p>
      </form>
    </main>
  );
}

// Экран блокировки (S95): данных под ним нет. Открывает код приложения, без него — пароль.
function LockScreen(props: {
  typed: boolean;
  onOpen: (me: Me) => void;
  onLogout: (why?: string) => void;
}) {
  const [lock, setLock] = useState<LockState | null>(null);
  const [secret, setSecret] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const { onLogout } = props;

  useEffect(() => {
    let active = true;
    fetchLock()
      .then((state) => active && setLock(state))
      .catch((problem: unknown) => {
        if (!active) return;
        const code = problem instanceof ApiError ? problem.code : "server_error";
        // Входа больше нет: срок сессии вышел или её закрыли. Нет связи — это не выход.
        if (code === "unauthorized") onLogout();
        else setError(errorText(code));
      });
    return () => {
      active = false;
    };
    // Спрашиваем 1 раз при открытии экрана.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      props.onOpen(await unlock(secret));
    } catch (problem) {
      const code = problem instanceof ApiError ? problem.code : "server_error";
      if (code === "unauthorized" || code === "unlock_ended") {
        // 5 неверных ответов закрыли вход: экран входа говорит об этом сам.
        onLogout(code === "unlock_ended" ? errorText(code) : undefined);
        return;
      }
      setError(code === "wrong_password" ? t.lock.wrong + layoutHint(secret) : errorText(code));
      setSecret("");
      setBusy(false);
    }
  }

  return (
    <main className="login">
      <form className="surface" onSubmit={submit}>
        <BrandLine />
        <h1>{t.lock.title}</h1>
        {lock && (
          <>
            {/* Менеджер паролей узнаёт учётную запись по почте. */}
            <input type="hidden" autoComplete="username" value={lock.email} readOnly />
            <p>
              <b>{lock.name || lock.email}</b>
            </p>
            <p className="muted">
              {lock.factor === "code" ? t.lock.hintCode : t.lock.hintPassword}
            </p>
            {props.typed && <p className="alert-line warn">{t.lock.typed}</p>}
            {lock.factor === "code" ? (
              <CodeField value={secret} onChange={setSecret} />
            ) : (
              <PasswordField
                label={t.login.password}
                autoComplete="current-password"
                value={secret}
                onChange={setSecret}
              />
            )}
          </>
        )}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <button className="primary" type="submit" disabled={busy || !lock}>
          {busy ? t.login.wait : t.lock.submit}
        </button>
        {lock && (
          <p className="muted login-help">
            {lock.factor === "code" ? t.login.codeHelp : t.login.help}
          </p>
        )}
        <button className="link" type="button" onClick={() => onLogout()}>
          {t.lock.leave}
        </button>
      </form>
    </main>
  );
}

// Нижнее меню телефона: столько разделов, остальные — за кнопкой «Ещё».
const PHONE_TABS = 4;

// Знак компании: логотип «aae» без подписи (D-166).
function Mark() {
  return <img className="mark" src="/brand/aae-mark.png" alt="" aria-hidden="true" />;
}

function ViewList({ views, kind }: { views: SectionViews; kind: "column" | "chips" }) {
  // Ряд капсул на телефоне прокручивается к выбранному представлению.
  const box = usePickedInView<HTMLDivElement>(rowMark(views));
  return (
    <div className={kind === "column" ? "view-list" : "view-chips"} role="group" ref={box}>
      {views.items.map((item) => (
        <button
          type="button"
          key={item.key}
          aria-pressed={item.key === views.current}
          onClick={() => views.pick(item.key)}
        >
          <span>{item.label}</span>
          {item.count !== undefined && item.count !== null && (
            <b className={item.alarm && item.count > 0 ? "view-count alarm num" : "view-count num"}>
              {formatCount(item.count)}
            </b>
          )}
        </button>
      ))}
    </div>
  );
}

// Разделы с данными 1С: в них стоит строка «Обмен с 1С стоит». Те же разделы пускает сервер.
const ONEC_SECTIONS = ["orders", "products", "prices", "payments", "reports"];

// Что ждёт сотрудника: непрочитанные диалоги у «Сообщений» (T66), претензии у «Претензий»,
// документы с истекающим сроком у «Документов». Раздел стоит в «Ещё» или в свёрнутой группе —
// число видно на ней.
function NavCount({ codes }: { codes: string[] }) {
  const unread = useContext(Unread);
  const waits = useContext(Waits);
  const chat = codes.includes("chat") ? unread : 0;
  const claims = codes.includes("claims") ? waits.claims : 0;
  const files = codes.includes("documents") ? waits.files : 0;
  const papers = codes.includes("documents") ? waits.papers : 0;
  const count = chat + claims + files + papers;
  if (!count) return null;
  const label = [
    chat && t.chat.unreadDialogs(chat),
    claims && t.claims.waitYou(claims),
    files && t.library.dueCount(files),
    papers && t.library.asks.count(papers),
  ]
    .filter(Boolean)
    .join(". ");
  return (
    <i className="nav-count num" aria-label={label}>
      {count > 99 ? "99+" : count}
    </i>
  );
}

function SectionButton(props: {
  code: string;
  role: string;
  current: boolean;
  onPick: (code: string) => void;
  // Пункт всплывающего меню группы: полное имя раздела в строку, без подсказки.
  full?: boolean;
  // Развёрнутая колонка разделов: полное имя рядом со значком (D-166).
  wide?: boolean;
}) {
  const Icon = ICONS[props.code] ?? ListChecks;
  const name = sectionName(props.code, props.role);
  return (
    <button
      type="button"
      aria-current={props.current ? "page" : undefined}
      title={props.full ? undefined : name}
      onClick={() => props.onPick(props.code)}
    >
      <Icon aria-hidden="true" />
      <span>{props.full || props.wide ? name : sectionShort(props.code, props.role)}</span>
      <NavCount codes={[props.code]} />
    </button>
  );
}

// Нижний край колонки разделов: знак профиля. Меню: кто вошёл, «Мой профиль», «Выйти» (S62).
function Account(props: {
  me: Me;
  role: string;
  className: string;
  // Развёрнутая колонка: рядом со знаком имя и роль. Видно, чей это вход.
  wide?: boolean;
  onProfile: () => void;
  onLeave: () => void;
}) {
  // Открытое меню помнит свою кнопку: меню встаёт рядом с ней.
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const close = useCallback(() => setAnchor(null), []);
  const letter = (props.me.first_name || props.me.email).slice(0, 1).toUpperCase();
  const name = fullName(props.me);
  return (
    <div className={props.className}>
      <button
        className={props.wide ? "who-line" : "avatar"}
        type="button"
        aria-label={`${t.shell.account}: ${name || props.me.email}, ${props.role}`}
        title={`${name || props.me.email}\n${props.role}`}
        aria-haspopup="true"
        aria-expanded={anchor !== null}
        onClick={(event) => setAnchor(anchor ? null : event.currentTarget)}
      >
        {props.wide ? (
          <>
            <span className="avatar">{letter}</span>
            <span className="who-name">
              <b>{name || props.me.email}</b>
              <small>{props.role}</small>
            </span>
          </>
        ) : (
          letter
        )}
      </button>
      {anchor && (
        <Flyout anchor={anchor} label={t.shell.account} onClose={close}>
          <p className="flyout-who">
            <b>{name || props.me.email}</b>
            {name && <span>{props.me.email}</span>}
            <span>{props.role}</span>
          </p>
          <button
            type="button"
            onClick={() => {
              close();
              props.onProfile();
            }}
          >
            <UserRound aria-hidden="true" />
            {t.shell.myProfile}
          </button>
          <hr />
          <button type="button" onClick={props.onLeave}>
            <LogOut aria-hidden="true" />
            {t.logout}
          </button>
        </Flyout>
      )}
    </div>
  );
}

// Группа колонки разделов (D-166). Свёрнутая колонка: 1 пункт с всплывающим меню.
// Развёрнутая: заголовок группы раскрывает её разделы под собой, открыта 1 группа.
function RailGroup(props: {
  group: string;
  codes: string[];
  role: string;
  section: string;
  wide: boolean;
  open: boolean;
  onToggle: () => void;
  onPick: (code: string) => void;
}) {
  // Открытое меню помнит свою кнопку: меню встаёт рядом с ней.
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const close = useCallback(() => setAnchor(null), []);
  const current = props.codes.includes(props.section);
  const Icon = GROUP_ICONS[props.group] ?? ListChecks;
  const name = t.shell.groups[props.group] ?? props.group;
  // Группа раскрылась у нижнего края колонки: её разделы видны сразу.
  const box = useReveal<HTMLDivElement>(props.wide && props.open);
  if (props.wide) {
    return (
      <div className={props.open ? "rail-group open" : "rail-group"} ref={box}>
        <button
          type="button"
          className="rail-group-head"
          aria-expanded={props.open}
          aria-current={current && !props.open ? "page" : undefined}
          title={name}
          data-group={props.group}
          onClick={props.onToggle}
        >
          <Icon aria-hidden="true" />
          <span>{name}</span>
          {!props.open && <NavCount codes={props.codes} />}
          <ChevronDown className="rail-chevron" aria-hidden="true" />
        </button>
        {props.open &&
          props.codes.map((code) => (
            <SectionButton
              key={code}
              code={code}
              role={props.role}
              current={code === props.section}
              wide
              onPick={props.onPick}
            />
          ))}
      </div>
    );
  }
  return (
    <>
      <button
        type="button"
        aria-current={current ? "page" : undefined}
        aria-haspopup="true"
        aria-expanded={anchor !== null}
        title={name}
        data-group={props.group}
        onClick={(event) => setAnchor(anchor ? null : event.currentTarget)}
      >
        <Icon aria-hidden="true" />
        <span>{name}</span>
        <NavCount codes={props.codes} />
      </button>
      {anchor && (
        <Flyout anchor={anchor} label={name} onClose={close}>
          {props.codes.map((code) => (
            <SectionButton
              key={code}
              code={code}
              role={props.role}
              current={code === props.section}
              full
              onPick={(picked) => {
                close();
                props.onPick(picked);
              }}
            />
          ))}
        </Flyout>
      )}
    </>
  );
}

// Пункты колонки разделов: разделы и группы (D-166).
function RailItems(props: {
  entries: RailEntry[];
  role: string;
  section: string;
  wide: boolean;
  onPick: (code: string) => void;
}) {
  // Раскрытая группа развёрнутой колонки. undefined — группа текущего раздела.
  const [chosen, setChosen] = useState<string | null | undefined>(undefined);
  const auto = props.entries.find(
    (entry) => entry.kind === "group" && entry.codes.includes(props.section),
  );
  const open = chosen === undefined ? (auto?.kind === "group" ? auto.key : null) : chosen;
  const pick = (code: string) => {
    setChosen(undefined);
    props.onPick(code);
  };
  return (
    <>
      {props.entries.map((entry) =>
        entry.kind === "section" ? (
          <SectionButton
            key={entry.code}
            code={entry.code}
            role={props.role}
            current={entry.code === props.section}
            wide={props.wide}
            onPick={pick}
          />
        ) : (
          <RailGroup
            key={entry.key}
            group={entry.key}
            codes={entry.codes}
            role={props.role}
            section={props.section}
            wide={props.wide}
            open={open === entry.key}
            onToggle={() => setChosen(open === entry.key ? null : entry.key)}
            onPick={pick}
          />
        ),
      )}
    </>
  );
}

// На месте упавшего раздела: меню и колонка представлений работают, соседнее представление может
// открыться (T62, круг 109).
function FallenSection(props: { cause: string; onShow: () => void; again: () => void }) {
  const { onShow } = props;
  useLayoutEffect(onShow, [onShow]);
  return (
    <>
      <PageTitle />
      <Fell text={t.fell.section} cause={props.cause} again={props.again} />
    </>
  );
}

// Запись по ссылке: заказ, клиент, сделка или претензия поверх раздела (T73, D-315). Права
// проверяет сервер: чужую запись окно не покажет и скажет почему.
function LinkedCard(props: {
  me: Me;
  card: Card;
  onOrder: (id: number) => void;
  onClose: () => void;
}) {
  const { me, card, onClose } = props;
  const same = { me, onClose };
  if (card.kind === "order")
    return <OrderWindow {...same} orderId={card.id} onOpen={props.onOrder} />;
  if (card.kind === "client") return <ClientWindow {...same} clientId={card.id} />;
  if (card.kind === "deal") return <DealWindow {...same} dealId={card.id} />;
  return <ClaimWindow {...same} claimId={card.id} />;
}

function Shell(props: { me: Me; newer: string; onRenew: () => void; onLogout: () => void }) {
  const { me: first, newer, onRenew, onLogout } = props;
  const [me, setMe] = useState(first);
  const [profile, setProfile] = useState(false);
  const [more, setMore] = useState(false);
  // Адрес страницы помнит место: обновление, блокировка экрана и ссылка его не теряют (D-201).
  const [startPlace] = useState(() => {
    const place = readPlace(window.location.hash);
    return place && me.menu.includes(place.section) ? place : null;
  });
  const [section, setSection] = useState(startPlace?.section ?? me.menu[0] ?? "");
  const [views, putViews] = useState<SectionViews | null>(null);
  // Представления нет в списке сотрудника (адрес чужой или право сняли) — открываем первое.
  // Последний список раздела и куда человек в нём шёл. Упавший раздел свой список снимает, а
  // человеку он нужен (Guard).
  const standing = useRef<SectionViews | null>(null);
  const turnTo = useCallback(
    (view: string) => {
      if (standing.current) standing.current = { ...standing.current, current: view };
      views?.pick(view);
    },
    [views],
  );
  const setViews = useCallback((next: SectionViews | null) => {
    putViews(next);
    if (next) standing.current = next;
    if (next && next.items.length > 0 && !next.items.some((item) => item.key === next.current))
      next.pick(next.items[0].key);
  }, []);
  // Диалог, который раздел «Сообщения» открывает сразу: сотрудник нажал «Написать» в карточке.
  const [chatStart, setChatStart] = useState<ChatStart | null>(null);
  // Счёт открытий: «Написать» из самих «Сообщений» открывает названный диалог заново.
  const [chatTurn, setChatTurn] = useState(0);
  // Карточка клиента и заказ поверх раздела. Переход в другой раздел закрывает их.
  const [clientOpen, setClientOpen] = useState<number | null>(null);
  const [cardTurn, setCardTurn] = useState(0);
  const [orderOpen, setOrderOpen] = useState<number | null>(null);
  // Запись, которую назвал адрес: ссылка коллеги, обновление страницы, «Вперёд» (T73).
  // turn: та же ссылка ещё раз — новое окно, прошлое в это время закрывается.
  const [linked, setLinked] = useState<{ card: Card; turn: number } | null>(null);
  const linkTurn = useRef(0);
  const openLinked = useCallback((card: Card) => {
    linkTurn.current += 1;
    setLinked({ card, turn: linkTurn.current });
  }, []);
  useEffect(() => {
    const card = takeCard();
    if (card) openLinked(card);
  }, [openLinked]);
  // Общий поиск (T62, круг 100). word — прошлый поиск: по нему ищут снова.
  const [finding, setFinding] = useState(false);
  const [word, setWord] = useState("");
  // Список открыли с другим текстом: раздел читает его заново, даже если уже стоит на экране.
  const [listTurn, setListTurn] = useState(0);
  const canFind = findable(me.menu).length > 0;
  const closeCards = useCallback(() => {
    setClientOpen(null);
    setOrderOpen(null);
    setLinked(null);
  }, []);
  // Запись закрыли: окно и список под ней читают себя заново.
  const cardClosed = () => setCardTurn((value) => value + 1);
  const closeOrder = () => {
    setOrderOpen(null);
    cardClosed();
  };
  const closeLinked = () => {
    setLinked(null);
    cardClosed();
  };
  const closeClient = () => {
    setClientOpen(null);
    cardClosed();
  };
  // На телефоне прокручивается каркас, на компьютере — страница.
  const shell = useRef<HTMLDivElement>(null);
  const leaveHere = useCallback(
    (away = false) =>
      leavePlace(
        Math.max(shell.current?.scrollTop ?? 0, document.scrollingElement?.scrollTop ?? 0),
        away,
      ),
    [],
  );
  const openDialog = useCallback(
    (dialogId: number, text = "", kind = "") => {
      // «Написать» из самих «Сообщений» места не меняет.
      if (section !== "chat") leaveHere(true);
      setChatStart({ id: dialogId, text, kind });
      setChatTurn((turn) => turn + 1);
      setSection("chat");
      closeCards();
    },
    [section, leaveHere, closeCards],
  );
  const [error, setError] = useState("");
  // Права сменили, пока CRM открыта (T62, круг 106). Убрали раздел или кнопку — окна закрываются,
  // место читается заново, из закрытого раздела человек попадает на главный экран.
  const [news, setNews] = useState<(RightsNews & { typed: boolean }) | null>(null);
  const [rightsTurn, setRightsTurn] = useState(0);
  const known = useRef(first);

  // Представление, с которого раздел открывается: экран дня открывает воронку (S49).
  const [startView, setStartView] = useState<string | null>(startPlace?.view || null);
  // Другой раздел: представления прошлого раздела уходят сразу, в том же кадре.
  // Иначе колонка показывает чужие представления, пока новый раздел не поставит свои.
  const show = useCallback(
    (code: string, view?: string) => {
      setMore(false);
      setChatStart(null);
      setStartView(view ?? null);
      closeCards();
      if (code !== section) {
        putViews(null);
        standing.current = null;
      } else if (view) turnTo(view);
      setSection(code);
    },
    [section, turnTo, closeCards],
  );
  useEffect(() => {
    if (known.current === first) return;
    const changed = rightsNews(known.current, first);
    known.current = first;
    setMe(first);
    if (!changed) return;
    setNews({ ...changed, typed: changed.less && typedNow() });
    if (!changed.less) return;
    closeCards();
    setRightsTurn((value) => value + 1);
    if (!first.menu.includes(section)) show(first.menu[0] ?? "");
  }, [first, section, show, closeCards]);
  // Представление выбрал человек: «Назад» вернёт прошлое. Раздел сменил его сам — не вернёт.
  const byHand = useRef(false);
  // Переход человека: «Назад» вернёт его к той же строке (D-252).
  const pick = useCallback(
    (code: string, view?: string) => {
      leaveHere(code !== section);
      // Ссылка в другое представление этого же раздела — такой же переход (T62, круг 78).
      if (code === section && view && views && view !== views.current) byHand.current = true;
      show(code, view);
    },
    [leaveHere, show, section, views],
  );

  // Упавший раздел открывается заново: на том же представлении или на соседнем. Диалог забываем:
  // раздел мог упасть на нём.
  const reopenSection = useCallback((view?: string) => {
    setChatStart(null);
    setStartView(view ?? null);
    setListTurn((value) => value + 1);
  }, []);
  const showStanding = useCallback(() => {
    const last = standing.current;
    putViews(last && { ...last, pick: reopenSection });
  }, [reopenSection]);

  const goFound = (go: Go, text: string) => {
    setWord(text);
    setFinding(false);
    if ("card" in go) openLinked(go.card);
    else if ("dialog" in go) openDialog(go.dialog);
    else {
      pick(go.section, go.view || undefined);
      askList({ [go.field]: go.text });
      setListTurn((value) => value + 1);
    }
  };
  // Ctrl+K на любой раскладке. Открыто окно — в нём своё дело, поиск ждёт.
  useEffect(() => {
    if (!canFind) return;
    const key = (event: KeyboardEvent) => {
      if (event.code !== "KeyK" || !(event.ctrlKey || event.metaKey)) return;
      if (event.altKey || event.shiftKey) return;
      event.preventDefault();
      if (!document.querySelector("dialog[open]")) setFinding(true);
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [canFind]);

  // Раздел выбран в меню: прошлый экран всё равно уходит, и новая версия CRM встаёт вместе с ним.
  // Переход из карточки ведёт к своему объекту, его обновление потеряло бы.
  const pickMenu = (code: string) => {
    pick(code);
    if (code !== section) onRenew();
  };

  const pickView = (key: string) => {
    if (key === views?.current) return;
    leaveHere();
    byHand.current = true;
    turnTo(key);
  };
  const latestPick = useRef(pickView);
  useEffect(() => {
    latestPick.current = pickView;
  });
  const goView = useCallback((key: string) => latestPick.current(key), []);
  const place = views?.current ?? null;
  const written = useRef("");
  useEffect(() => {
    if (!section) return;
    const known = readPlace(window.location.hash);
    // Представления раздела ещё не пришли, а адрес уже этого раздела: уточнять нечего.
    // У «Товаров» менеджера их и не будет. Раздел всё равно показан: после обновления страницы
    // следующий раздел занимал его запись, и «Назад» его пропускал (T62, круг 72).
    if (place === null && known?.section === section) {
      written.current = section;
      return;
    }
    const moved = byHand.current || (written.current !== "" && written.current !== section);
    byHand.current = false;
    written.current = section;
    writePlace({ section, view: place ?? "" }, moved);
  }, [section, place]);

  const goTo = useRef<(place: Place | null) => boolean>(() => false);
  useEffect(() => {
    goTo.current = (next) => {
      const known = next && me.menu.includes(next.section) ? next : null;
      const code = known?.section ?? me.menu[0] ?? "";
      const view = known?.view ?? "";
      const card = next?.card ? takeCard() : null;
      if (code === section) {
        const other = Boolean(view && views && view !== views.current);
        if (other) turnTo(view);
        if (card) openLinked(card);
        return other || card !== null;
      }
      written.current = code;
      show(code, view || undefined);
      if (card) openLinked(card);
      return true;
    };
  });
  useEffect(() => watchBack((next) => goTo.current(next), leaveHere), [leaveHere]);

  async function leave() {
    try {
      await logout();
      forgetPlace();
      onLogout();
    } catch {
      setError(errorText("server_error"));
    }
  }

  // Обучение на экране (T103, D-381). Знакомство идёт само, пока человек его не прошёл и не
  // пропустил. В чужом экране и под записью, которую назвал адрес, его нет.
  const [guide, setGuide] = useState<Chapter | null>(() =>
    me.guide && !me.viewed && !ended(me.guide.start) && !readPlace(window.location.hash)?.card
      ? "start"
      : null,
  );
  // Место в обучении помнит сервер. Связи нет — человек увидит шаг ещё раз, работе это не мешает.
  const saveGuide = useCallback((chapter: Chapter, state: string) => {
    postJson<Record<string, string>>("/api/v1/account/guide", { chapter, state })
      .then((next) => setMe((now) => ({ ...now, guide: next })))
      .catch(() => undefined);
  }, []);
  const { menu, actions, role: post } = me;
  const lessons = useMemo(
    () => (guide ? guideSteps(guide, { menu, actions, role: post }) : []),
    [guide, menu, actions, post],
  );
  const guideStep = (step: GuideStep) => {
    if (!guide) return;
    if (guide === "start" && !ended(me.guide?.start)) saveGuide(guide, step.key);
    if (!step.section) return;
    if (step.section !== section || step.view) {
      // Раздел открыло обучение, а не человек: «Назад» по его шагам не ходит.
      written.current = step.section;
      show(step.section, step.view);
    }
  };
  const endGuide = (state: "done" | "skipped") => {
    if (guide) saveGuide(guide, state);
    setGuide(null);
  };
  const seenGuide = useRef(new Set<Chapter>());
  const offerGuide = useCallback(
    (chapter: Chapter) => {
      if (me.viewed || me.guide?.start !== "done" || me.guide[chapter]) return;
      // Ответ сервера ещё едет, а человек открыл второе такое же окно.
      if (seenGuide.current.has(chapter)) return;
      seenGuide.current.add(chapter);
      setGuide((now) => now ?? chapter);
    },
    [me.viewed, me.guide],
  );
  const repeatGuide = () => {
    setProfile(false);
    seenGuide.current.clear();
    saveGuide("start", "again");
    setMe((now) => ({ ...now, guide: {} }));
    setGuide("start");
  };

  const tabs = me.menu.length <= PHONE_TABS + 1 ? me.menu : me.menu.slice(0, PHONE_TABS);
  const rest = me.menu.slice(tabs.length);
  const role = t.roles[me.role] ?? me.role;
  const entries = railEntries(me.menu);
  const title = pageTitle(views, sectionName(section, me.role));
  const canCheck = me.actions.includes("payments.check") && me.menu.includes("payments");
  const canChat = canWrite(me);
  const [unread, tellUnread] = useUnread(section !== "chat", canChat);
  useAlertsHere(me, canChat, section === "chat", unread, () => pick("chat"));
  const claims = useClaimsWait(!me.viewed && me.menu.includes("claims"));
  const keepsFiles = me.menu.includes("documents") && me.actions.includes("library.edit");
  const files = useFilesDue(!me.viewed && keepsFiles);
  const waits = useMemo(
    () => ({ claims, files: files.count, papers: files.asked, bare: files.bare }),
    [claims, files],
  );
  const onecSince = useOnecSince(ONEC_SECTIONS.some((code) => me.menu.includes(code)));
  const tab = t.shell.tabName(sectionName(section, me.role), title, unread);
  useEffect(() => {
    const before = document.title;
    document.title = tab;
    return () => {
      document.title = before;
    };
  }, [tab]);
  // Колонка представлений стоит у каждого раздела, кроме рабочего места (D-166).
  const column = hasViewsColumn(section);
  // Колонка разделов развёрнута: полные имена разделов. Выбор помнит браузер.
  const [wide, setWide] = useState(() => readRailOpen(browserStore()));
  const toggleWide = () => {
    saveRailOpen(browserStore(), !wide);
    setWide(!wide);
  };
  // Другой раздел или представление открывается с начала, а после «Назад» — там, где его оставили.
  const current = views?.current;
  useEffect(
    () => scrollBack([shell.current, document.scrollingElement], seenTop()),
    [section, current],
  );
  const rail = useCurrentInView<HTMLElement>(`${section} ${wide}`, fitNames);
  const viewsColumn = useCurrentInView<HTMLElement>(`${section} ${current}`);
  const shellClass = ["shell", column && "has-views", wide && "rail-wide"]
    .filter(Boolean)
    .join(" ");

  return (
    <OfferGuide.Provider value={offerGuide}>
      <Unread.Provider value={unread}>
        <Waits.Provider value={waits}>
          <OnecSince.Provider value={onecSince}>
            {/* Проверка оплат (T32): напоминание раз в час вне раздела. В чужом экране его нет:
          там стоит полоса «Вы смотрите экран …», и отметить оплату всё равно нельзя.
          Полоса 1: новая версия CRM важнее, оплаты напомнят о себе после обновления. */}
            {!me.viewed && newer && <NewVersion build={newer} />}
            {!me.viewed && !newer && news && (
              <RightsBand news={news} role={me.role} onHide={() => setNews(null)} />
            )}
            {!me.viewed && !newer && !news && canCheck && (
              <PayReminder
                who={me.id}
                away={section === "payments"}
                onOpen={() => pick("payments")}
              />
            )}
            <div className={shellClass} ref={shell}>
              <header className="topbar">
                <Mark />
                {/* Где я (T62): имя раздела. Имя компании стоит на входе и в колонке разделов. */}
                <p className="topbar-title">{sectionName(section, me.role) || t.company}</p>
                {canFind && (
                  <button
                    className="topbar-find"
                    type="button"
                    aria-label={t.find.title}
                    onClick={() => setFinding(true)}
                  >
                    <Search aria-hidden="true" />
                  </button>
                )}
                {!me.viewed && (
                  <Account
                    me={me}
                    role={role}
                    className="topbar-actions"
                    onProfile={() => setProfile(true)}
                    onLeave={() => void leave()}
                  />
                )}
              </header>
              <aside className="rail">
                <div className="rail-brand" title={`${t.company} ${t.product}`}>
                  <Mark />
                  <Brand />
                </div>
                {canFind && (
                  <button
                    className="rail-find"
                    type="button"
                    title={t.find.button}
                    onClick={() => setFinding(true)}
                  >
                    <Search aria-hidden="true" />
                    <span>{t.find.title}</span>
                  </button>
                )}
                <nav className="nav" aria-label={t.navLabel} ref={rail}>
                  <RailItems
                    entries={entries}
                    role={me.role}
                    section={section}
                    wide={wide}
                    onPick={pickMenu}
                  />
                </nav>
                <button
                  type="button"
                  className="rail-toggle"
                  aria-expanded={wide}
                  title={wide ? t.shell.railClose : t.shell.railOpen}
                  onClick={toggleWide}
                >
                  {wide ? (
                    <PanelLeftClose aria-hidden="true" />
                  ) : (
                    <PanelLeftOpen aria-hidden="true" />
                  )}
                  <span>{wide ? t.shell.railClose : t.shell.railOpen}</span>
                </button>
                {/* Профиль сотрудника — его личное, «Выйти» закрыл бы вход смотрящего (S96). */}
                {!me.viewed && (
                  <Account
                    me={me}
                    role={role}
                    className="who"
                    wide={wide}
                    onProfile={() => setProfile(true)}
                    onLeave={() => void leave()}
                  />
                )}
              </aside>
              {column && (
                <aside className="views" aria-label={t.shell.views} ref={viewsColumn}>
                  <p className="views-title">{sectionName(section, me.role)}</p>
                  {views && <ViewList views={{ ...views, pick: pickView }} kind="column" />}
                </aside>
              )}
              {/* 1 представление — выбирать не из чего: ряд капсул не нужен. */}
              {views && views.items.length > 1 && (
                <div className="views-bar">
                  <p className="bar-title">{sectionName(section, me.role)}</p>
                  <ViewList views={{ ...views, pick: pickView }} kind="chips" />
                </div>
              )}
              <CardTurn.Provider value={cardTurn}>
                <MenuCodes.Provider value={me.menu}>
                  <PageHeading.Provider value={title}>
                    <OpenDialog.Provider value={canChat ? openDialog : null}>
                      <OpenSection.Provider value={pick}>
                        <OpenClient.Provider
                          value={me.menu.includes("clients") ? setClientOpen : null}
                        >
                          <OpenOrder.Provider
                            value={me.menu.includes("orders") ? setOrderOpen : null}
                          >
                            <GoView.Provider value={goView}>
                              <ViewsSlot.Provider value={setViews}>
                                <StartView.Provider value={startView}>
                                  <main
                                    className={pageClass(section)}
                                    key={`${section}|${listTurn}|${rightsTurn}`}
                                  >
                                    {/* Склад (S64): отметки без связи ждут и уходят на сервер в любом разделе. */}
                                    {!me.viewed && me.actions.includes("orders.ship") && (
                                      <StockOutbox who={me.id} />
                                    )}
                                    {error && (
                                      <p className="error" role="alert">
                                        {error}
                                      </p>
                                    )}
                                    <Guard
                                      place={() =>
                                        [section, standing.current?.current]
                                          .filter(Boolean)
                                          .join("/")
                                      }
                                      fallen={(cause) => (
                                        <FallenSection
                                          cause={cause}
                                          onShow={showStanding}
                                          again={() => reopenSection(standing.current?.current)}
                                        />
                                      )}
                                    >
                                      {section === "clients" && <Clients me={me} />}
                                      {section === "products" && <Products me={me} />}
                                      {section === "access" && <Access />}
                                      {section === "catalog_queue" && <CatalogQueue />}
                                      {section === "my_day" && <MyDay me={me} />}
                                      {section === "chat" && (
                                        <TellUnread.Provider value={tellUnread}>
                                          <Chat
                                            key={chatTurn}
                                            me={me}
                                            start={
                                              chatStart ?? {
                                                id: null,
                                                text: "",
                                                kind: startView ?? "",
                                              }
                                            }
                                          />
                                        </TellUnread.Provider>
                                      )}
                                      {section === "console" && <Console />}
                                      {section === "agent" && <Agent />}
                                      {section === "documents" && <Documents me={me} />}
                                      {section === "prices" && <Prices me={me} />}
                                      {section === "orders" && <Orders me={me} />}
                                      {section === "payments" && <Payments me={me} />}
                                      {section === "audit" && <Audit me={me} />}
                                      {section === "stock" && <Stock me={me} />}
                                      {section === "reports" && <Reports me={me} />}
                                      {section === "campaigns" && <Campaigns />}
                                      {section === "site" && <Site />}
                                      {section === "samples" && <Samples me={me} />}
                                      {section === "claims" && <Claims me={me} />}
                                      {section && !BUILT.includes(section) && (
                                        <>
                                          <PageTitle />
                                          <p>{t.sectionInWork}</p>
                                        </>
                                      )}
                                      {!section && <p>{t.noSections}</p>}
                                    </Guard>
                                  </main>
                                </StartView.Provider>
                              </ViewsSlot.Provider>
                            </GoView.Provider>
                          </OpenOrder.Provider>
                          {orderOpen !== null && (
                            <WindowGuard key={orderOpen} place="order" onClose={closeOrder}>
                              <OrderWindow
                                me={me}
                                orderId={orderOpen}
                                onOpen={setOrderOpen}
                                onClose={closeOrder}
                              />
                            </WindowGuard>
                          )}
                          {linked && (
                            <WindowGuard
                              key={`linked-${linked.turn}`}
                              place={linked.card.kind}
                              onClose={closeLinked}
                            >
                              <LinkedCard
                                me={me}
                                card={linked.card}
                                onOrder={(id) => openLinked({ kind: "order", id })}
                                onClose={closeLinked}
                              />
                            </WindowGuard>
                          )}
                          {clientOpen !== null && (
                            <WindowGuard
                              key={`client-${clientOpen}`}
                              place="client"
                              onClose={closeClient}
                            >
                              <ClientWindow me={me} clientId={clientOpen} onClose={closeClient} />
                            </WindowGuard>
                          )}
                        </OpenClient.Provider>
                      </OpenSection.Provider>
                    </OpenDialog.Provider>
                  </PageHeading.Provider>
                </MenuCodes.Provider>
              </CardTurn.Provider>
              <UndoBar place={section} />
              <nav className="tabbar glass" aria-label={t.navLabel}>
                {tabs.map((code) => (
                  <SectionButton
                    key={code}
                    code={code}
                    role={me.role}
                    current={code === section}
                    onPick={pickMenu}
                  />
                ))}
                {rest.length > 0 && (
                  <button
                    type="button"
                    aria-current={rest.includes(section) ? "page" : undefined}
                    aria-haspopup="dialog"
                    onClick={() => setMore(true)}
                  >
                    <Ellipsis aria-hidden="true" />
                    <span>{t.shell.more}</span>
                    <NavCount codes={rest} />
                  </button>
                )}
              </nav>
              {finding && (
                <WindowGuard place="find" onClose={() => setFinding(false)}>
                  <FindWindow
                    menu={me.menu}
                    icons={ICONS}
                    start={word}
                    sums={["orders.work", "orders.all"].some((code) => me.actions.includes(code))}
                    onGo={goFound}
                    onClose={() => setFinding(false)}
                  />
                </WindowGuard>
              )}
              {more && (
                <Modal title={t.shell.moreTitle} onClose={() => setMore(false)}>
                  <nav className="more-groups" aria-label={t.navLabel}>
                    {moreGroups(rest).map((group) => (
                      <section key={group.key || "rest"}>
                        {group.key && <h3>{t.shell.groups[group.key] ?? group.key}</h3>}
                        <div className="more-grid">
                          {group.codes.map((code) => (
                            <SectionButton
                              key={code}
                              code={code}
                              role={me.role}
                              current={code === section}
                              onPick={pickMenu}
                            />
                          ))}
                        </div>
                      </section>
                    ))}
                  </nav>
                </Modal>
              )}
              {profile && (
                <WindowGuard place="profile" onClose={() => setProfile(false)}>
                  <Profile
                    me={me}
                    onClose={() => setProfile(false)}
                    onEmail={(email) => setMe({ ...me, email })}
                    onMe={setMe}
                    onGuide={repeatGuide}
                  />
                </WindowGuard>
              )}
            </div>
            {guide && lessons.length > 0 && (
              <Tour
                key={guide}
                chapter={guide}
                steps={lessons}
                first={guide === "start" ? startAt(lessons, me.guide?.start) : 0}
                name={me.first_name}
                role={me.role}
                onStep={guideStep}
                onEnd={endGuide}
                onPause={() => setGuide(null)}
              />
            )}
          </OnecSince.Provider>
        </Waits.Provider>
      </Unread.Provider>
    </OfferGuide.Provider>
  );
}

// CRM обновилась, а вкладка открыта со старой версией. Набранное кнопка не сотрёт молча: браузер
// спросит сам.
function NewVersion({ build }: { build: string }) {
  return (
    <div className="top-band" role="status">
      <RefreshCw aria-hidden="true" />
      <p>
        <b>{t.shell.newVersion}</b>
        <small>{t.shell.newVersionHint}</small>
      </p>
      <button type="button" className="ghost compact" onClick={() => reload(build)}>
        {t.shell.newVersionTake}
      </button>
    </div>
  );
}

// Руководитель сменил права (S97, T37): что закрыто и что открыто. Меню уже новое.
function RightsBand(props: {
  news: RightsNews & { typed: boolean };
  role: string;
  onHide: () => void;
}) {
  const { closed, opened, typed } = props.news;
  const names = (codes: string[]) => codes.map((code) => sectionName(code, props.role));
  const s = t.shell;
  const parts = [
    closed.length > 0 && s.rightsClosed(names(closed)),
    opened.length > 0 && s.rightsOpened(names(opened)),
    closed.length + opened.length === 0 && s.rightsButtons,
    typed && s.rightsTyped,
  ].filter(Boolean);
  return (
    <div className="top-band" role="status">
      <KeyRound aria-hidden="true" />
      <p>
        <b>{s.rights}</b>
        <small>{parts.join(DOT)}</small>
      </p>
      <button
        type="button"
        className="icon-button"
        aria-label={s.rightsHide}
        title={s.rightsHide}
        onClick={props.onHide}
      >
        <X aria-hidden="true" />
      </button>
    </div>
  );
}

// Разделы, у которых есть экран. Остальные показывают строку «Раздел в разработке».
const BUILT = [
  "clients",
  "products",
  "access",
  "catalog_queue",
  "my_day",
  "chat",
  "console",
  "agent",
  "documents",
  "prices",
  "orders",
  "payments",
  "audit",
  "stock",
  "reports",
  "campaigns",
  "site",
  "samples",
  "claims",
];
