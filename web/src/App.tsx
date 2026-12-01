import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  Bot,
  ChartColumn,
  ClipboardList,
  FileText,
  History,
  KeyRound,
  ListChecks,
  LogOut,
  Megaphone,
  MessageCircle,
  Package,
  SlidersHorizontal,
  Sun,
  Tags,
  UserRound,
  Users,
  Warehouse,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { ApiError, fetchMe, fetchSetup, login, logout } from "./api";
import type { Me } from "./api";
import { OpenDialog } from "./nav";
import Access from "./sections/Access";
import Agent from "./sections/Agent";
import CatalogQueue from "./sections/CatalogQueue";
import Chat from "./sections/Chat";
import Console from "./sections/Console";
import MyDay from "./sections/MyDay";
import Clients from "./sections/Clients";
import Products from "./sections/Products";
import Documents from "./sections/Documents";
import Orders from "./sections/Orders";
import Prices from "./sections/Prices";
import Profile from "./sections/Profile";
import SetupForm from "./sections/Setup";
import { errorText, t } from "./strings";
import "./App.css";
import "./sections.css";
import { PasswordField } from "./ui";

const ICONS: Record<string, LucideIcon> = {
  my_day: Sun,
  clients: Users,
  orders: ClipboardList,
  chat: MessageCircle,
  products: Package,
  prices: Tags,
  campaigns: Megaphone,
  reports: ChartColumn,
  stock: Warehouse,
  documents: FileText,
  catalog_queue: ListChecks,
  console: SlidersHorizontal,
  audit: History,
  access: KeyRound,
  agent: Bot,
};

type State =
  | { kind: "loading" }
  | { kind: "failed" }
  | { kind: "anonymous" }
  | { kind: "setup"; code: boolean }
  | { kind: "user"; me: Me };

export default function App() {
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    let active = true;
    fetchMe()
      .then(async (me) => {
        if (me) return { kind: "user", me } as State;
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
  }, []);

  return (
    <>
      <div className="ambient" aria-hidden="true">
        <i />
        <i />
        <i />
      </div>
      {state.kind === "loading" && <p className="center">{t.loading}</p>}
      {state.kind === "failed" && <p className="center error">{t.loadError}</p>}
      {state.kind === "anonymous" && <LoginForm onLogin={(me) => setState({ kind: "user", me })} />}
      {state.kind === "setup" && (
        <SetupForm
          needCode={state.code}
          brand={<Brand />}
          onDone={(me) => setState({ kind: "user", me })}
        />
      )}
      {state.kind === "user" && (
        <Shell me={state.me} onLogout={() => setState({ kind: "anonymous" })} />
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

function LoginForm({ onLogin }: { onLogin: (me: Me) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      onLogin(await login(email, password));
    } catch (problem) {
      setError(errorText(problem instanceof ApiError ? problem.code : "server_error"));
      setBusy(false);
    }
  }

  return (
    <main className="login">
      <form className="glass" onSubmit={submit}>
        <Brand />
        <h2>{t.login.title}</h2>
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
      </form>
    </main>
  );
}

function Shell({ me: first, onLogout }: { me: Me; onLogout: () => void }) {
  const [me, setMe] = useState(first);
  const [profile, setProfile] = useState(false);
  const [section, setSection] = useState(me.menu[0] ?? "");
  // Диалог, который раздел «Сообщения» открывает сразу: сотрудник нажал «Написать» в карточке.
  const [chatStart, setChatStart] = useState<number | null>(null);
  const openDialog = useCallback((dialogId: number) => {
    setChatStart(dialogId);
    setSection("chat");
  }, []);
  const [error, setError] = useState("");
  const nav = useRef<HTMLElement>(null);

  // Подсветка активного раздела едет к выбранной кнопке.
  useLayoutEffect(() => {
    const box = nav.current;
    if (!box) return;
    const place = () => {
      const button = box.querySelector<HTMLElement>('[aria-current="page"]');
      if (!button) return;
      box.style.setProperty("--pill-x", `${button.offsetLeft}px`);
      box.style.setProperty("--pill-y", `${button.offsetTop}px`);
      box.style.setProperty("--pill-w", `${button.offsetWidth}px`);
      box.style.setProperty("--pill-h", `${button.offsetHeight}px`);
    };
    place();
    box
      .querySelector<HTMLElement>('[aria-current="page"]')
      ?.scrollIntoView({ block: "nearest", inline: "nearest" });
    const observer = new ResizeObserver(place);
    observer.observe(box);
    return () => observer.disconnect();
  }, [section]);

  async function leave() {
    try {
      await logout();
      onLogout();
    } catch {
      setError(errorText("server_error"));
    }
  }

  const exit = (
    <button
      className="icon-button"
      type="button"
      onClick={leave}
      aria-label={t.logout}
      title={t.logout}
    >
      <LogOut aria-hidden="true" />
    </button>
  );

  return (
    <div className="shell">
      <header className="topbar glass">
        <Brand />
        <span className="topbar-actions">
          <button
            className="icon-button"
            type="button"
            aria-label={t.profile.open}
            title={t.profile.open}
            onClick={() => setProfile(true)}
          >
            <UserRound aria-hidden="true" />
          </button>
          {exit}
        </span>
      </header>
      <aside className="rail glass">
        <Brand />
        <nav className="nav" ref={nav} aria-label={t.navLabel}>
          <span className="pill" aria-hidden="true" />
          {me.menu.map((key) => {
            const Icon = ICONS[key] ?? ListChecks;
            return (
              <button
                type="button"
                key={key}
                aria-current={key === section ? "page" : undefined}
                onClick={() => {
                  setChatStart(null);
                  setSection(key);
                }}
              >
                <Icon aria-hidden="true" />
                {t.menu[key] ?? key}
              </button>
            );
          })}
        </nav>
        <div className="who">
          <button
            className="who-button"
            type="button"
            title={t.profile.open}
            onClick={() => setProfile(true)}
          >
            <b>{me.email}</b>
            <span>{t.roles[me.role] ?? me.role}</span>
          </button>
          {exit}
        </div>
      </aside>
      <OpenDialog.Provider value={openDialog}>
        <main className="page surface" key={section}>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          {section === "clients" && <Clients me={me} />}
          {section === "products" && <Products />}
          {section === "access" && <Access />}
          {section === "catalog_queue" && <CatalogQueue />}
          {section === "my_day" && <MyDay me={me} />}
          {section === "chat" && <Chat me={me} startWith={chatStart} />}
          {section === "console" && <Console />}
          {section === "agent" && <Agent me={me} />}
          {section === "documents" && <Documents me={me} />}
          {section === "prices" && <Prices me={me} />}
          {section === "orders" && <Orders me={me} />}
          {section &&
            ![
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
            ].includes(section) && (
              <>
                <h1>{t.menu[section] ?? section}</h1>
                <p>{t.sectionInWork}</p>
              </>
            )}
          {!section && <p>{t.noSections}</p>}
        </main>
      </OpenDialog.Provider>
      {profile && (
        <Profile
          me={me}
          onClose={() => setProfile(false)}
          onEmail={(email) => setMe({ ...me, email })}
        />
      )}
    </div>
  );
}
