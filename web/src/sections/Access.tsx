import { useState } from "react";
import type { FormEvent } from "react";
import { UserPlus } from "lucide-react";
import { getJson, postJson } from "../api";
import { formatDate } from "../format";
import { problemText, useList } from "../hooks";
import { t } from "../strings";
import { ErrorLine, Modal, NoteLine, PasswordField, TextField } from "../ui";
import type { Note } from "../ui";

type Person = {
  id: number;
  email: string;
  first_name: string;
  last_name: string;
  role: string;
  is_active: boolean;
  last_login: string | null;
  totp_on: string | null;
};
type People = { total: number; roles: string[]; me: number; items: Person[] };

function fullName(person: Person): string {
  return [person.first_name, person.last_name].filter(Boolean).join(" ");
}

function RoleSelect(props: {
  value: string;
  roles: string[];
  disabled?: boolean;
  onChange: (role: string) => void;
}) {
  // Роль, которую этот человек выдать не может, видна в списке, но выбрать другую такую нельзя.
  const options = props.roles.includes(props.value) ? props.roles : [props.value, ...props.roles];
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
  const list = useList<Person, People>(async () => {
    const data = await getJson<Omit<People, "total">>("/api/v1/users");
    return { ...data, total: data.items.length };
  }, "all");
  const [adding, setAdding] = useState(false);
  const [open, setOpen] = useState<Person | null>(null);
  const roles = list.data?.roles ?? [];
  const columns = t.access.columns;

  return (
    <>
      <div className="section-head">
        <h1>{t.menu.access}</h1>
        <button className="primary compact" type="button" onClick={() => setAdding(true)}>
          <UserPlus aria-hidden="true" />
          {t.access.add}
        </button>
      </div>
      {list.data && <p className="muted num">{t.access.count(list.items.length)}</p>}
      {list.error && <ErrorLine text={list.error} onRetry={list.reload} />}
      {!list.data && !list.error && <p className="muted">{t.loading}</p>}
      {list.items.length > 0 && (
        <div className="rows people" role="table" aria-label={t.menu.access}>
          <div className="rows-head" role="row">
            {Object.values(columns).map((title) => (
              <span role="columnheader" key={title}>
                {title}
              </span>
            ))}
          </div>
          {list.items.map((person) => (
            <button
              className="row"
              role="row"
              type="button"
              key={person.id}
              onClick={() => setOpen(person)}
            >
              <span className="cell-name" role="cell">
                <b>{fullName(person) || person.email}</b>
                <small>
                  {[
                    fullName(person) ? person.email : "",
                    person.id === list.data?.me ? t.access.you : "",
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              </span>
              <span className="cell-role" role="cell">
                {t.roles[person.role] ?? person.role}
              </span>
              <span className="cell-status" role="cell">
                <span className={person.is_active ? "badge status-active" : "badge status-refused"}>
                  {person.is_active ? t.access.active : t.access.off}
                </span>
              </span>
              <span className="cell-date num" role="cell">
                {formatDate(person.last_login) || <i>{t.access.never}</i>}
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

function AddPerson({ roles, onClose }: { roles: string[]; onClose: (changed: boolean) => void }) {
  const [email, setEmail] = useState("");
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [role, setRole] = useState(roles.includes("manager") ? "manager" : (roles[0] ?? ""));
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await postJson("/api/v1/users", {
        email,
        password,
        role,
        first_name: firstName,
        last_name: lastName,
      });
      onClose(true);
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  return (
    <Modal title={t.access.addTitle} sticky onClose={() => onClose(false)}>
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
    if (!window.confirm(t.access.codeResetAsk)) return;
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
    const body: Record<string, string | boolean> = { first_name: firstName, last_name: lastName };
    if (!props.mine) {
      body.role = role;
      body.is_active = active;
    }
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
    <Modal title={person.email} sticky onClose={() => props.onClose(changed)}>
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
        {props.mine && <p className="form-hint">{t.errors.own_account}</p>}
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary compact" type="submit" disabled={busy || locked}>
            {busy ? t.saving : t.save}
          </button>
        </div>
      </form>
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
          {note && (
            <p className="ok-line" role="status">
              {note}
            </p>
          )}
          <div className="actions">
            <button className="ghost" type="submit" disabled={busy}>
              {t.access.setPassword}
            </button>
          </div>
        </form>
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
    </Modal>
  );
}
