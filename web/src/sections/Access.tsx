import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { UserPlus } from "lucide-react";
import { askFirst } from "../ask";
import { ApiError, getJson, postJson } from "../api";
import { DOT, formatDate, fullName } from "../format";
import { problemText, useAgain, useList } from "../hooks";
import { actionGroups, rightNotes } from "../rights";
import type { Right, RoleRights } from "../rights";
import { useViews, useStartView } from "../nav";
import { sectionName, t } from "../strings";
import { onlyChanged } from "../typed";
import { DEAL_ROLES, workSum } from "../deals";
import type { WorkOf } from "../types";
import {
  ErrorLine,
  FaultLine,
  Modal,
  NoteLine,
  PasswordField,
  Reading,
  SectionHead,
  SectionLink,
  TextField,
} from "../ui";
import type { Fault, Note } from "../ui";
import { Sessions } from "./Sessions";
import { TransferWindow } from "./TransferWindow";
import { ViewStart } from "./Views";

type Person = {
  id: number;
  email: string;
  first_name: string;
  last_name: string;
  role: string;
  is_active: boolean;
  last_login: string | null;
  totp_on: string | null;
  // Обучение при первом входе (T103): «done», «skipped», шаг или пусто.
  guide?: string;
};
type People = { total: number; roles: string[]; me: number; items: Person[] };

// Прошёл ли человек обучение: видно тому, кто открывал ему доступ.
const guideState = (state: string) =>
  t.guide.states[state] ?? (state ? t.guide.going : t.guide.none);

function RoleSelect(props: {
  value: string;
  roles: string[];
  disabled?: boolean;
  onChange: (role: string) => void;
}) {
  // Роль, которую этот человек выдать не может, видна в списке, но выбрать другую такую нельзя.
  // «Агент» — роль программы: человек с ней не войдёт, поэтому выбрать её здесь нельзя.
  const people = props.roles.filter((role) => role !== "agent");
  const options = people.includes(props.value) ? people : [props.value, ...people];
  return (
    <label className="field">
      {t.access.role}
      <select
        value={props.value}
        disabled={props.disabled}
        onChange={(event) => props.onChange(event.target.value)}
      >
        {options.map((role) => (
          <option key={role} value={role}>
            {t.roles[role] ?? role}
          </option>
        ))}
      </select>
    </label>
  );
}

// Раздел «Доступы»: сотрудники, их роли и доступ. Пароль сотрудника система не показывает.
export default function Access() {
  const [view, setView] = useStartView("people");
  useViews(
    ["people", "rights"].map((key) => ({ key, label: t.access.views[key] })),
    view,
    setView,
  );
  return view === "rights" ? <Rights /> : <Staff />;
}

function Staff() {
  const list = useList<Person, People>(async () => {
    const data = await getJson<Omit<People, "total">>("/api/v1/users");
    return { ...data, total: data.items.length };
  }, "all");
  const [adding, setAdding] = useState(false);
  const [open, setOpen] = useState<Person | null>(null);
  const roles = list.data?.roles ?? [];
  // РОП видит список ради прав ролей: сотрудников заводит директор или владелец (D-172).
  const manages = roles.length > 0;
  const columns = t.access.columns;

  return (
    <>
      <SectionHead>
        {manages && (
          <button className="primary compact" type="button" onClick={() => setAdding(true)}>
            <UserPlus aria-hidden="true" />
            {t.access.add}
          </button>
        )}
      </SectionHead>
      {list.data && <p className="muted num">{t.access.count(list.items.length)}</p>}
      {list.error && <ErrorLine text={list.error} onRetry={list.reload} />}
      {!list.data && !list.error && <p className="muted loading">{t.loading}</p>}
      {list.items.length > 0 && (
        <div className="rows people" role="group" aria-label={t.menu.access}>
          {/* Строка — кнопка: чтение вслух называет её целиком, шапка нужна только глазам. */}
          <div className="rows-head" aria-hidden="true">
            {Object.values(columns).map((title) => (
              <span key={title}>{title}</span>
            ))}
          </div>
          {list.items.map((person) => (
            <button
              className="row"
              type="button"
              key={person.id}
              disabled={!manages}
              onClick={() => setOpen(person)}
            >
              <span className="cell-name">
                <b>{fullName(person) || person.email}</b>
                <small>
                  {[
                    fullName(person) ? person.email : "",
                    person.id === list.data?.me ? t.access.you : "",
                  ]
                    .filter(Boolean)
                    .join(DOT)}
                </small>
              </span>
              <span className="cell-role">{t.roles[person.role] ?? person.role}</span>
              <span className="cell-status">
                <span className={person.is_active ? "badge" : "badge status-refused"}>
                  {person.is_active ? t.access.active : t.access.off}
                </span>
              </span>
              <span className="cell-date num">
                {formatDate(person.last_login) || <i>{t.access.never}</i>}
                {person.last_login && person.guide !== undefined && (
                  <small className="muted">{guideState(person.guide)}</small>
                )}
              </span>
            </button>
          ))}
        </div>
      )}
      {adding && (
        <AddPerson
          roles={roles}
          onClose={(changed) => {
            setAdding(false);
            if (changed) list.reload();
          }}
        />
      )}
      {open && (
        <EditPerson
          person={open}
          roles={roles}
          mine={open.id === list.data?.me}
          onClose={(changed) => {
            setOpen(null);
            if (changed) list.reload();
          }}
        />
      )}
    </>
  );
}

// Кто пишет клиентам: чаты видит сотрудник номера.
const CHAT_ROLES = ["manager", "team_lead"];

function AddPerson({ roles, onClose }: { roles: string[]; onClose: (changed: boolean) => void }) {
  const [email, setEmail] = useState("");
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [role, setRole] = useState(roles.includes("manager") ? "manager" : (roles[0] ?? ""));
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // Добавленный сотрудник: окно говорит, что передать ему и что сделать дальше (T62, круг 75).
  const [made, setMade] = useState<Person | null>(null);
  const [added, setAdded] = useState(false);

  function another() {
    setMade(null);
    setEmail("");
    setFirstName("");
    setLastName("");
    setPassword("");
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const person = await postJson<Person>("/api/v1/users", {
        email,
        password,
        role,
        first_name: firstName,
        last_name: lastName,
      });
      setMade(person);
      setAdded(true);
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  if (made)
    return (
      <Modal title={t.access.madeTitle} onClose={() => onClose(true)}>
        <div className="form">
          <p>
            <b>{t.access.made(fullName(made) || made.email, t.roles[made.role] ?? made.role)}</b>
          </p>
          <p>{t.access.madeLogin(made.email)}</p>
          {CHAT_ROLES.includes(made.role) && (
            <p>
              {t.access.madeChat}{" "}
              <SectionLink section="chat" view="numbers" name={t.chat.numbers} />
            </p>
          )}
          <div className="actions">
            <button className="ghost compact" type="button" onClick={another}>
              {t.access.another}
            </button>
            <button className="primary compact" type="button" onClick={() => onClose(true)}>
              {t.close}
            </button>
          </div>
        </div>
      </Modal>
    );
  return (
    <Modal title={t.access.addTitle} sticky onClose={() => onClose(added)}>
      <form className="form" onSubmit={submit}>
        <TextField label={t.access.email} type="email" required value={email} onChange={setEmail} />
        <div className="pair">
          <TextField label={t.access.firstName} value={firstName} onChange={setFirstName} />
          <TextField label={t.access.lastName} value={lastName} onChange={setLastName} />
        </div>
        <RoleSelect value={role} roles={roles} onChange={setRole} />
        <PasswordField
          label={t.access.password}
          autoComplete="new-password"
          value={password}
          onChange={setPassword}
        />
        <p className="form-hint">
          {t.passwordRules} {t.access.passwordHint}
        </p>
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary compact" type="submit" disabled={busy}>
            {busy ? t.saving : t.access.create}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// Отключают сотрудника здесь, а работу передают в «Моём дне»: связи не было, и клиенты оставались
// за тем, кто больше не войдёт (T62, круг 59). То же при смене роли: кладовщик сделок не видит
// (круг 61). Права на передачу нет — нет и строки.
function WorkLeft({ id, why, onMove }: { id: number; why: string; onMove: () => void }) {
  const [work, setWork] = useState<WorkOf | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);

  useEffect(() => {
    let live = true;
    getJson<WorkOf>(`/api/v1/deals/work/${id}`)
      .then((data) => live && setWork(data))
      .catch((problem: unknown) => {
        if (live && !(problem instanceof ApiError && problem.status === 403))
          setError(problemText(problem));
      });
    return () => {
      live = false;
    };
  }, [id, again]);

  if (error) return <ErrorLine text={error} onRetry={retry} />;
  if (!work || workSum(work) === 0) return null;
  return (
    <div className="work-left">
      <p className="num">{t.roleDay.transferWhat(work)}</p>
      <p className="form-hint">{why}</p>
      <button className="ghost compact" type="button" onClick={onMove}>
        {t.roleDay.transferDo}
      </button>
    </div>
  );
}

function EditPerson(props: {
  person: Person;
  roles: string[];
  mine: boolean;
  onClose: (changed: boolean) => void;
}) {
  const { person } = props;
  const [firstName, setFirstName] = useState(person.first_name);
  const [lastName, setLastName] = useState(person.last_name);
  const [role, setRole] = useState(person.role);
  const [active, setActive] = useState(person.is_active);
  const [codeOn, setCodeOn] = useState(person.totp_on);
  const [codeNote, setCodeNote] = useState<Note>(null);
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [changed, setChanged] = useState(false);
  const [moving, setMoving] = useState(false);
  const [moved, setMoved] = useState(0);
  // Запись, которую этот человек менять не может: владелец платформы для директора.
  const locked = !props.roles.includes(person.role);

  async function run(work: () => Promise<unknown>, done: string, close: boolean) {
    setBusy(true);
    setError("");
    setNote("");
    try {
      await work();
      setChanged(true);
      if (close) props.onClose(true);
      else setNote(done);
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  // Сброс кода: ответ пишется в блоке второго фактора, не в блоке пароля.
  async function resetCode() {
    if (!(await askFirst(t.access.codeResetAsk))) return;
    setBusy(true);
    setCodeNote(null);
    try {
      await postJson(`/api/v1/users/${person.id}/second-factor`);
      setCodeOn(null);
      setChanged(true);
      setCodeNote({ ok: true, text: t.access.codeResetDone });
    } catch (problem) {
      setCodeNote({ ok: false, text: problemText(problem) });
    } finally {
      setBusy(false);
    }
  }

  function save(event: FormEvent) {
    event.preventDefault();
    // Правка имени не возвращает доступ, который в это время закрыл другой руководитель.
    const body = onlyChanged(
      { first_name: firstName, last_name: lastName, role, is_active: active },
      person,
    );
    void run(() => postJson(`/api/v1/users/${person.id}`, body), t.saved, true);
  }

  function setNewPassword(event: FormEvent) {
    event.preventDefault();
    void run(
      async () => {
        await postJson(`/api/v1/users/${person.id}/password`, { password });
        setPassword("");
      },
      t.access.passwordSet,
      false,
    );
  }

  return (
    <Modal title={fullName(person) || person.email} sticky onClose={() => props.onClose(changed)}>
      <p className="muted form-hint">{person.email}</p>
      <form className="form" onSubmit={save}>
        <div className="pair">
          <TextField label={t.access.firstName} value={firstName} onChange={setFirstName} />
          <TextField label={t.access.lastName} value={lastName} onChange={setLastName} />
        </div>
        <RoleSelect
          value={role}
          roles={props.roles}
          disabled={props.mine || locked}
          onChange={setRole}
        />
        <label className="check">
          <input
            type="checkbox"
            checked={active}
            disabled={props.mine || locked}
            onChange={(event) => setActive(event.target.checked)}
          />
          {t.access.working}
        </label>
        {(!active || !DEAL_ROLES.includes(role)) && !locked && (
          <WorkLeft
            key={moved}
            id={person.id}
            why={active ? t.access.workLeftRole : t.access.workLeft}
            onMove={() => setMoving(true)}
          />
        )}
        {props.mine && <p className="form-hint">{t.errors.own_account}</p>}
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary compact" type="submit" disabled={busy || locked}>
            {busy ? t.saving : t.save}
          </button>
        </div>
      </form>
      {/* Частое выше: «Смотреть как», разделы. Код и пароль меняют редко — они внизу (T62). */}
      {!props.mine &&
        !locked &&
        person.is_active &&
        person.role !== "platform_owner" &&
        person.role !== "agent" && <ViewStart userId={person.id} />}
      {/* Разделы человека ведёт владелец платформы: только он выдаёт роль владельца. */}
      {!props.mine &&
        props.roles.includes("platform_owner") &&
        person.role !== "platform_owner" &&
        person.role !== "agent" && <PersonSections id={person.id} role={person.role} />}
      {!props.mine && props.roles.includes("platform_owner") && person.role !== "agent" && (
        <Sessions userId={person.id} />
      )}
      {!props.mine && !locked && (
        <section className="form">
          <h3>{t.secondFactor.title}</h3>
          <p className="form-hint">
            {codeOn ? t.access.codeOn(formatDate(codeOn)) : t.access.codeOff}
          </p>
          {codeOn && (
            <div className="actions">
              <button
                className="ghost danger"
                type="button"
                disabled={busy}
                onClick={() => void resetCode()}
              >
                {t.access.codeReset}
              </button>
            </div>
          )}
          <NoteLine note={codeNote} />
        </section>
      )}
      {!props.mine && !locked && (
        <form className="form" onSubmit={setNewPassword}>
          <h3>{t.access.newPasswordTitle}</h3>
          <PasswordField
            label={t.access.newPassword}
            autoComplete="new-password"
            value={password}
            onChange={setPassword}
          />
          <p className="form-hint">
            {t.passwordRules} {t.access.passwordHint}
          </p>
          <NoteLine note={note ? { ok: true, text: note } : null} />
          <div className="actions">
            <button className="ghost" type="submit" disabled={busy}>
              {t.access.setPassword}
            </button>
          </div>
        </form>
      )}
      {moving && (
        <TransferWindow
          from={person.id}
          name={fullName(person) || person.email}
          onClose={(done) => {
            setMoving(false);
            if (done) setMoved((count) => count + 1);
          }}
        />
      )}
    </Modal>
  );
}

// Разделы человека (S97): отметка снята — раздела нет в меню, и сервер отвечает отказом.
function PersonSections({ id, role }: { id: number; role: string }) {
  const [items, setItems] = useState<{ code: string; allowed: boolean }[] | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [busy, setBusy] = useState(false);
  const path = `/api/v1/users/${id}/sections`;

  useEffect(() => {
    getJson<{ items: { code: string; allowed: boolean }[] }>(path)
      .then((data) => setItems(data.items))
      .catch((problem: unknown) => setError(problemText(problem)));
  }, [path, again]);

  async function change(code: string, allowed: boolean) {
    setBusy(true);
    setError("");
    try {
      const body = { code, allowed };
      setItems((await postJson<{ items: { code: string; allowed: boolean }[] }>(path, body)).items);
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="form">
      <h3>{t.access.sectionsTitle}</h3>
      <p className="form-hint">{t.access.sectionsHint}</p>
      {!items && <Reading error={error} onRetry={retry} />}
      {items && (
        <fieldset className="checks pairs" aria-label={t.access.sectionsTitle}>
          {items.map((item) => (
            <label key={item.code}>
              <input
                type="checkbox"
                checked={item.allowed}
                disabled={busy}
                onChange={(event) => void change(item.code, event.target.checked)}
              />
              <span>{sectionName(item.code, role)}</span>
            </label>
          ))}
        </fieldset>
      )}
      {items && error && <ErrorLine text={error} />}
    </section>
  );
}

// Права ролей: раздел или действие включено у роли. Изменение действует со следующего
// запроса сотрудника и пишется в журнал действий. Опасное право меняет владелец платформы.
function Rights() {
  const [roles, setRoles] = useState<RoleRights[] | null>(null);
  const [role, setRole] = useState("");
  const [fault, setFault] = useState<Fault>(null);
  // «Повторить» — только для чтения: ошибка кнопки живёт отдельно и таймером не стирается.
  const [lost, setLost] = useState("");
  const [busy, setBusy] = useState("");

  const [round, setRound] = useState(0);
  useEffect(() => {
    getJson<{ roles: RoleRights[] }>("/api/v1/rights")
      .then((data) => {
        setRoles(data.roles);
        setLost("");
      })
      .catch((problem: unknown) => setLost(problemText(problem)));
  }, [round]);

  const current = roles?.find((row) => row.role === role) ?? roles?.[0];

  async function change(item: Right, allowed: boolean) {
    if (!current) return;
    const at = `${item.kind}:${item.code}`;
    setBusy(at);
    setFault(null);
    try {
      const body = { role: current.role, kind: item.kind, code: item.code, allowed };
      setRoles((await postJson<{ roles: RoleRights[] }>("/api/v1/rights", body)).roles);
    } catch (problem) {
      setFault({ at, text: problemText(problem) });
    } finally {
      setBusy("");
    }
  }

  function line(item: Right, label: string) {
    const at = `${item.kind}:${item.code}`;
    return (
      <div className="right-cell" key={at}>
        <label>
          <input
            type="checkbox"
            checked={item.allowed}
            disabled={!item.editable || busy !== ""}
            onChange={(event) => void change(item, event.target.checked)}
          />
          <span>
            {label}
            {rightNotes(item).map((note) => (
              <small key={note}>
                {DOT}
                {note}
              </small>
            ))}
          </span>
        </label>
        <FaultLine fault={fault} at={at} />
      </div>
    );
  }

  const groups = actionGroups(current?.items ?? []);

  return (
    <>
      <SectionHead />
      {!roles && <Reading error={lost} onRetry={() => setRound((value) => value + 1)} />}
      {roles && !current && <p className="muted">{t.access.rightsNone}</p>}
      {current && (
        <div className="form">
          <RoleSelect
            value={current.role}
            roles={roles?.map((row) => row.role) ?? []}
            onChange={setRole}
          />
          <p className="form-hint">{t.access.rightsHint}</p>
          <fieldset className="checks pairs">
            <legend>{t.access.rightsSections}</legend>
            {current.items
              .filter((item) => item.kind === "section")
              .map((item) => line(item, t.menu[item.code] ?? item.code))}
          </fieldset>
          <h3 aria-level={2}>{t.access.rightsActions}</h3>
          {groups.map(({ group, items }) => (
            <fieldset className="checks pairs" key={group}>
              <legend>{t.access.rightGroups[group] ?? group}</legend>
              {items.map((item) => line(item, t.rightNames[item.code] ?? item.code))}
            </fieldset>
          ))}
        </div>
      )}
    </>
  );
}
