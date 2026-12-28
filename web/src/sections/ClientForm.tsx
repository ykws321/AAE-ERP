import { useEffect, useId, useState } from "react";
import type { FormEvent } from "react";
import { Plus, X } from "lucide-react";
import { ApiError, getJson, postJson } from "../api";
import type { Me } from "../api";
import { nameText } from "../dialogName";
import { problemText } from "../hooks";
import { t } from "../strings";
import type { Client, ClientPage, UnfilledPage } from "../types";
import { DAY_LAST, fullName, today } from "../format";
import { ErrorLine, Modal, TextField, WordList } from "../ui";

const STATUSES = ["", "in_progress", "waiting", "active", "refused"];
// Поля формы в том же виде, в котором их ждёт сервер.
const FIELDS = [
  "name",
  "city",
  "status",
  "contact_person",
  "activity",
  "address",
  "email",
  "site",
  "bin",
  "manager_name",
  "next_contact_on",
  "next_step",
  "note",
] as const;
type FieldName = (typeof FIELDS)[number];
type Values = Record<FieldName, string>;
type Phone = { phone: string; name: string };

function valuesOf(client: Client | null, draft: Partial<Values> = {}): Values {
  const values = {} as Values;
  for (const name of FIELDS) values[name] = client ? String(client[name] ?? "") : "";
  return { ...values, ...draft };
}

function phonesOf(client: Client | null): Phone[] {
  const rows = client
    ? client.contacts.map((contact) => ({ phone: contact.phone, name: contact.name }))
    : [];
  return rows.length > 0 ? rows : [{ phone: "", name: "" }];
}

function samePhones(left: Phone[], right: Phone[]) {
  const text = (rows: Phone[]) =>
    rows
      .filter((row) => row.phone.trim())
      .map((row) => `${row.phone.trim()}|${row.name.trim()}`)
      .join("\n");
  return text(left) === text(right);
}

const digits = (text: string) => text.replace(/\D/g, "").slice(-10);

// Чей это телефон или БИН. «Найдите его через поиск» значило закрыть форму и набрать всё заново.
async function holder(own: Client | null, code: string, bin: string, phones: Phone[]) {
  const asked = code === "bin_taken" ? [bin] : phones.map((row) => row.phone);
  for (const q of asked.map((text) => text.trim()).filter(Boolean)) {
    const page = await getJson<ClientPage>("/api/v1/clients", { q });
    const found = page.items.find(
      (row) =>
        row.id !== own?.id &&
        (code === "bin_taken"
          ? row.bin === q
          : row.contacts.some((contact) => digits(contact.phone) === digits(q))),
    );
    if (found) return found.name;
  }
  return "";
}

// Форма новой карточки и правки карточки. Правка шлёт только изменённые поля.
export default function ClientForm(props: {
  me: Me;
  client: Client | null;
  // Новая карточка из записи 1С: название и БИН уже в полях (T72).
  draft?: Partial<Values>;
  onClose: (saved: Client | null) => void;
}) {
  const { client, me } = props;
  // Менеджера у клиента ставит РОП. Остальные видят, кто его ведёт; новую карточку ведёт автор.
  const heads = me.actions.includes("clients.manager");
  const leads = client
    ? client.manager_name || (client.owner_name ?? "")
    : fullName(me) || me.email;
  const form = t.clients.form;
  const card = t.clients.card;
  const [values, setValues] = useState(() => valuesOf(client, props.draft));
  const [phones, setPhones] = useState(() => phonesOf(client));
  // Карточка при открытии: правку сверяем с тем, что человек видел. Со свежей карточкой чужая
  // правка сошла бы за его собственную и вернулась бы к прежнему значению (D-351).
  const [opened] = useState(() => ({ values: valuesOf(client), phones: phonesOf(client) }));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // Города и индустрии CRM: слово из списка сразу относит клиента к региону и сегменту. Без них
  // форма работает как раньше.
  const [words, setWords] = useState<Partial<UnfilledPage>>({});
  const cities = useId();
  const activities = useId();
  useEffect(() => {
    let active = true;
    getJson<UnfilledPage>("/api/v1/clients/unfilled", { limit: 1 })
      .then((page) => {
        if (active) setWords(page);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);
  const set = (name: FieldName) => (value: string) =>
    setValues((old) => ({ ...old, [name]: value }));

  function setPhone(index: number, patch: Partial<Phone>) {
    setPhones((rows) => rows.map((row, at) => (at === index ? { ...row, ...patch } : row)));
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    const body: Record<string, unknown> = {};
    for (const name of FIELDS) {
      if (!client || values[name] !== opened.values[name])
        body[name] = values[name] || (name === "next_contact_on" ? null : "");
    }
    const filled = (rows: Phone[]) => rows.filter((row) => row.phone.trim());
    if (!client || !samePhones(phones, opened.phones)) {
      body.contacts = filled(phones);
      if (client) body.contacts_was = filled(opened.phones);
    }
    if (client && Object.keys(body).length === 0) {
      props.onClose(null);
      return;
    }
    setBusy(true);
    setError("");
    try {
      const url = client ? `/api/v1/clients/${client.id}` : "/api/v1/clients";
      props.onClose(await postJson<Client>(url, body));
    } catch (problem) {
      const code = problem instanceof ApiError ? problem.code : "";
      let name = "";
      if (code === "phone_taken" || code === "bin_taken") {
        // Имя не нашлось — остаётся общий текст ошибки.
        name = await holder(client, code, values.bin, phones).catch(() => "");
      }
      const taken = code === "bin_taken" ? form.binOf : form.phoneOf;
      setError(name ? taken(nameText(name)) : problemText(problem));
      setBusy(false);
    }
  }

  return (
    <Modal
      title={client ? form.editTitle : form.newTitle}
      wide
      sticky
      onClose={() => props.onClose(null)}
    >
      <WordList id={cities} words={words.cities ?? []} />
      <WordList id={activities} words={words.activities ?? []} />
      <form className="form card-form" onSubmit={save}>
        <div className="pair">
          <TextField label={form.name} required value={values.name} onChange={set("name")} />
          <TextField
            label={t.clients.columns.city}
            value={values.city}
            onChange={set("city")}
            list={cities}
          />
        </div>
        <div className="pair">
          <TextField
            label={card.contactPerson}
            value={values.contact_person}
            onChange={set("contact_person")}
          />
          <label className="field">
            {t.clients.columns.status}
            <select value={values.status} onChange={(event) => set("status")(event.target.value)}>
              {STATUSES.map((code) => (
                <option key={code} value={code}>
                  {t.clientStatus[code || "unknown"]}
                </option>
              ))}
            </select>
          </label>
        </div>
        <fieldset className="phone-rows">
          <legend>{card.contacts}</legend>
          {phones.length > 1 && <p className="form-hint">{form.mainHint}</p>}
          {phones.map((row, index) => (
            <div className="phone-row" key={index}>
              <TextField
                label={index === 0 ? form.mainPhone : form.phone}
                type="tel"
                value={row.phone}
                onChange={(phone) => setPhone(index, { phone })}
              />
              <TextField
                label={form.phoneLabel}
                value={row.name}
                onChange={(name) => setPhone(index, { name })}
              />
              <button
                className="icon-button"
                type="button"
                aria-label={form.removePhone}
                title={form.removePhone}
                onClick={() =>
                  setPhones((rows) =>
                    rows.length > 1
                      ? rows.filter((_, at) => at !== index)
                      : [{ phone: "", name: "" }],
                  )
                }
              >
                <X aria-hidden="true" />
              </button>
              {index > 0 && row.phone.trim() && (
                <button
                  className="link phone-main"
                  type="button"
                  onClick={() =>
                    setPhones((rows) => [rows[index], ...rows.filter((_, at) => at !== index)])
                  }
                >
                  {form.makeMain}
                </button>
              )}
            </div>
          ))}
          <button
            className="link with-icon"
            type="button"
            onClick={() => setPhones((rows) => [...rows, { phone: "", name: "" }])}
          >
            <Plus aria-hidden="true" />
            {form.addPhone}
          </button>
        </fieldset>
        <div className="pair">
          <TextField
            label={card.activity}
            value={values.activity}
            onChange={set("activity")}
            list={activities}
          />
          {/* Менеджера ставит РОП (T63): у остальных поле показывает, кто ведёт клиента. */}
          <TextField
            label={card.manager}
            value={heads ? values.manager_name : leads}
            disabled={!heads}
            onChange={set("manager_name")}
            hint={
              !heads
                ? client
                  ? t.clients.hand.locked
                  : t.clients.hand.own
                : client?.owner_name && !values.manager_name
                  ? form.managerNow(client.owner_name)
                  : ""
            }
          />
        </div>
        <div className="pair">
          <TextField
            label={card.nextContact}
            type="date"
            // Прежняя дата могла пройти: форма её показывает, а новая — от сегодня.
            min={[client?.next_contact_on ?? "", today()].filter(Boolean).sort()[0]}
            max={DAY_LAST}
            value={values.next_contact_on}
            onChange={set("next_contact_on")}
          />
          <TextField label={card.nextStep} value={values.next_step} onChange={set("next_step")} />
        </div>
        <div className="pair">
          <TextField label={card.email} type="email" value={values.email} onChange={set("email")} />
          <TextField label={card.site} inputMode="url" value={values.site} onChange={set("site")} />
        </div>
        <div className="pair">
          <TextField label={card.address} value={values.address} onChange={set("address")} />
          <TextField
            label={card.bin}
            inputMode="numeric"
            value={values.bin}
            onChange={set("bin")}
          />
        </div>
        <label className="field">
          {card.note}
          <textarea
            rows={4}
            value={values.note}
            onChange={(event) => set("note")(event.target.value)}
          />
        </label>
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary compact" type="submit" disabled={busy}>
            {busy ? t.saving : client ? t.save : form.create}
          </button>
        </div>
      </form>
    </Modal>
  );
}
