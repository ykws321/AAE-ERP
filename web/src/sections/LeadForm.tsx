import { useState } from "react";
import type { FormEvent } from "react";
import { ApiError, postJson } from "../api";
import type { Me } from "../api";
import { useDealsMeta } from "../deals";
import { problemText } from "../hooks";
import { t } from "../strings";
import type { Client, DealFull } from "../types";
import { nameText } from "../dialogName";
import { ErrorLine, Modal, TextField } from "../ui";

// Новый лид или новая сделка клиента. С клиентом форма не спрашивает название и телефон.
export default function LeadForm(props: {
  me: Me;
  client?: Client;
  onClose: (deal: DealFull | null) => void;
}) {
  const { me, client } = props;
  const meta = useDealsMeta();
  const canAssign = me.actions.includes("deals.all");
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [city, setCity] = useState("");
  const [person, setPerson] = useState("");
  const [note, setNote] = useState("");
  const [title, setTitle] = useState("");
  const [funnel, setFunnel] = useState("new_client");
  const [source, setSource] = useState("");
  const [owner, setOwner] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function save(event: FormEvent) {
    event.preventDefault();
    const form = event.currentTarget as HTMLFormElement;
    setBusy(true);
    setError("");
    const body: Record<string, unknown> = { funnel, source, title };
    if (owner) body.owner_id = Number(owner);
    if (client) body.client_id = client.id;
    else Object.assign(body, { name, phone, city, contact_person: person, note });
    try {
      props.onClose(await postJson<DealFull>("/api/v1/deals", body));
    } catch (problem) {
      const nameless = problem instanceof ApiError && problem.code === "name_required";
      setError(nameless ? t.deals.nameNeeded : problemText(problem));
      setBusy(false);
      if (nameless) form.querySelector("input")?.focus();
    }
  }

  return (
    <Modal
      title={client ? t.deals.dealTitle(nameText(client.name)) : t.deals.leadTitle}
      sticky
      onClose={() => props.onClose(null)}
    >
      <form className="form card-form" onSubmit={save}>
        {!client && (
          <>
            <p className="form-hint">{t.deals.leadHint}</p>
            {/* Без телефона CRM клиента не найдёт: имя нужно сразу. Отказ стоял внизу формы, а поле
                осталось за верхним краем телефона (T62, круг 73). */}
            <TextField
              label={t.deals.name}
              required={!phone.trim()}
              value={name}
              onChange={setName}
            />
            <div className="pair">
              <TextField label={t.deals.phone} type="tel" value={phone} onChange={setPhone} />
              <TextField label={t.clients.columns.city} value={city} onChange={setCity} />
            </div>
            <TextField label={t.clients.card.contactPerson} value={person} onChange={setPerson} />
          </>
        )}
        <div className="pair">
          <label className="field">
            {t.deals.funnel}
            <select value={funnel} onChange={(event) => setFunnel(event.target.value)}>
              {(meta?.funnels ?? [{ code: "new_client" }])
                .filter((item) => !meta?.system_funnels.includes(item.code))
                .map((item) => (
                  <option key={item.code} value={item.code}>
                    {t.dealFunnels[item.code] ?? item.code}
                  </option>
                ))}
            </select>
          </label>
          <label className="field">
            {t.deals.source}
            <select value={source} onChange={(event) => setSource(event.target.value)}>
              <option value="">{t.deals.noSource}</option>
              {(meta?.sources ?? []).map((code) => (
                <option key={code} value={code}>
                  {t.dealSources[code] ?? code}
                </option>
              ))}
            </select>
          </label>
        </div>
        {canAssign && (
          <label className="field">
            {t.deals.owner}
            <select value={owner} onChange={(event) => setOwner(event.target.value)}>
              <option value="">{t.deals.me}</option>
              {(meta?.people ?? []).map((person) => (
                <option key={person.id} value={person.id}>
                  {person.name}
                </option>
              ))}
            </select>
          </label>
        )}
        <TextField label={t.deals.about} value={title} onChange={setTitle} />
        {!client && (
          <label className="field">
            {t.clients.card.note}
            <textarea rows={3} value={note} onChange={(event) => setNote(event.target.value)} />
          </label>
        )}
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary compact" type="submit" disabled={busy}>
            {busy ? t.saving : t.deals.create}
          </button>
        </div>
      </form>
    </Modal>
  );
}
