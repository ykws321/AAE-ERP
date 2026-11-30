import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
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
  Users,
  Warehouse,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { ApiError, fetchMe, login, logout } from "./api";
import type { Me } from "./api";
import Clients from "./sections/Clients";
import Products from "./sections/Products";
import { errorText, t } from "./strings";
import "./App.css";
import "./sections.css";

const ICONS: Record<string, LucideIcon> = {
  my_day: Sun,
  clients: Users,
  orders: ClipboardList,
  chat: MessageCircle,
  products: Package,
  campaigns: Megaphone,
  reports: ChartColumn,
  stock: Warehouse,
  documents: FileText,
  catalog_queue: ListChecks,
  console: SlidersHorizontal,
  audit: History,
  access: KeyRound,
};

type State =
  | { kind: "loading" }
  | { kind: "failed" }
  | { kind: "anonymous" }
  | { kind: "user"; me: Me };

export default function App() {
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    let active = true;
    fetchMe()
      .then((me) => {
        if (active) setState(me ? { kind: "user", me } : { kind: "anonymous" });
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
      {state.kind === "anonymous" && (
        <LoginForm onLogin={(me) => setState({ kind: "user", me })} />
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
        <label>
          {t.login.password}
          <input
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </label>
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

function Shell({ me, onLogout }: { me: Me; onLogout: () => void }) {
  const [section, setSection] = useState(me.menu[0] ?? "");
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
    <button className="icon-button" type="button" onClick={leave} aria-label={t.logout} title={t.logout}>
      <LogOut aria-hidden="true" />
    </button>
  );

  return (
    <div className="shell">
      <header className="topbar glass">
        <Brand />
        {exit}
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
                onClick={() => setSection(key)}
              >
                <Icon aria-hidden="true" />
                {t.menu[key] ?? key}
              </button>
            );
          })}
        </nav>
        <div className="who">
          <div>
            <b>{me.email}</b>
            <span>{t.roles[me.role] ?? me.role}</span>
          </div>
          {exit}
        </div>
      </aside>
      <main className="page surface" key={section}>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {section === "clients" && <Clients me={me} />}
        {section === "products" && <Products />}
        {section && section !== "clients" && section !== "products" && (
          <>
            <h1>{t.menu[section] ?? section}</h1>
            <p>{t.sectionInWork}</p>
          </>
        )}
        {!section && <p>{t.noSections}</p>}
      </main>
    </div>
  );
}
