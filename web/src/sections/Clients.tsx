import { useEffect, useState } from "react";
import { CopyCheck, Search, Upload } from "lucide-react";
import { getJson } from "../api";
import type { Me } from "../api";
import { formatDate, formatPhone } from "../format";
import { t } from "../strings";
import type { Client, ClientPage, PairPage } from "../types";
import { useDebounced, useList } from "../hooks";
import { Empty, ErrorLine, Modal } from "../ui";
import ImportWizard from "./ImportWizard";
import Pairs from "./Pairs";

const STATUSES = ["in_progress", "waiting", "active", "refused"];

function Status({ code }: { code: string }) {
  if (!code) return null;
  return <span className={`badge status-${code}`}>{t.clientStatus[code] ?? code}</span>;
}

export default function Clients({ me }: { me: Me }) {
  const [text, setText] = useState("");
  const [city, setCity] = useState("");
  const [status, setStatus] = useState("");
  const [open, setOpen] = useState<Client | null>(null);
  const [importing, setImporting] = useState(false);
  const query = useDebounced(text.trim());
  const list = useList<Client, ClientPage>(
    (offset) => getJson<ClientPage>("/api/v1/clients", { q: query, city, status, offset, limit: 50 }),
    `${query}|${city}|${status}`,
  );
  const canImport = me.actions.includes("clients.import");
  const canAnswer = me.actions.includes("clients.pairs");
  const canMerge = me.actions.includes("clients.merge");
  const [pairs, setPairs] = useState(false);
  const [questions, setQuestions] = useState(0);
  const [round, setRound] = useState(0);

  // Число вопросов о похожих клиентах для кнопки. Ошибка здесь не мешает списку.
  useEffect(() => {
    if (!canAnswer) return;
    let active = true;
    getJson<PairPage>("/api/v1/clients/pairs", { limit: 1 })
      .then((page) => {
        if (active) setQuestions(page.total);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [canAnswer, round]);
  const filtered = Boolean(query || city || status);
  const total = list.data?.total ?? 0;

  const importButton = canImport && (
    <button className="primary compact" type="button" onClick={() => setImporting(true)}>
      <Upload aria-hidden="true" />
      {t.clients.importButton}
    </button>
  );

  return (
    <>
      <div className="section-head">
        <h1>{t.menu.clients}</h1>
        <span className="head-actions">
          {canAnswer && (canMerge || questions > 0) && (
            <button className="ghost with-icon" type="button" onClick={() => setPairs(true)}>
              <CopyCheck aria-hidden="true" />
              {t.pairs.button(questions)}
            </button>
          )}
          {importButton}
        </span>
      </div>
      <div className="toolbar">
        <label className="search">
          <Search aria-hidden="true" />
          <input
            type="search"
            value={text}
            placeholder={t.clients.searchHint}
            aria-label={t.search}
            onChange={(event) => setText(event.target.value)}
          />
        </label>
        <select value={city} aria-label={t.clients.columns.city} onChange={(event) => setCity(event.target.value)}>
          <option value="">{t.clients.allCities}</option>
          {(list.data?.cities ?? (city ? [city] : [])).map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
        <select value={status} aria-label={t.clients.columns.status} onChange={(event) => setStatus(event.target.value)}>
          <option value="">{t.clients.allStatuses}</option>
          {STATUSES.map((code) => (
            <option key={code} value={code}>
              {t.clientStatus[code]}
            </option>
          ))}
        </select>
        {list.data && <span className="count num">{t.clients.count(total)}</span>}
      </div>
      {list.error && <ErrorLine text={list.error} onRetry={list.reload} />}
      {list.data && total === 0 && !filtered && (
        <Empty title={t.clients.empty} hint={canImport ? t.clients.emptyHint : undefined}>
          {importButton}
        </Empty>
      )}
      {list.data && total === 0 && filtered && <Empty title={t.clients.nothingFound} />}
      {list.items.length > 0 && (
        <div className="rows clients" role="table" aria-label={t.menu.clients} aria-busy={list.busy}>
          <div className="rows-head" role="row">
            {Object.values(t.clients.columns).map((title) => (
              <span role="columnheader" key={title}>
                {title}
              </span>
            ))}
          </div>
          {list.items.map((client) => {
            const phone = client.contacts[0];
            return (
              <button className="row" role="row" type="button" key={client.id} onClick={() => setOpen(client)}>
                <span className="cell-name" role="cell">
                  <b>{client.name}</b>
                  <small>{client.activity || client.contact_person}</small>
                </span>
                <span className="cell-city" role="cell">
                  {client.city}
                </span>
                <span className="cell-phone num" role="cell">
                  {phone ? formatPhone(phone.phone) : <i>{t.clients.noPhone}</i>}
                  {client.contacts.length > 1 && <small>{t.clients.morePhones(client.contacts.length - 1)}</small>}
                </span>
                <span className="cell-status" role="cell">
                  <Status code={client.status} />
                </span>
                <span className="cell-date num" role="cell">
                  {formatDate(client.last_contact_on)}
                </span>
                <span className="cell-manager" role="cell">
                  {client.manager_name}
                </span>
              </button>
            );
          })}
        </div>
      )}
      {list.items.length < total && (
        <button className="ghost more" type="button" disabled={list.busy} onClick={list.more}>
          {list.busy ? t.loading : t.more}
        </button>
      )}
      {!list.data && !list.error && <p className="muted">{t.loading}</p>}
      {open && <ClientCard client={open} onClose={() => setOpen(null)} />}
      {importing && (
        <ImportWizard
          onClose={(changed) => {
            setImporting(false);
            if (changed) {
              list.reload();
              setRound((value) => value + 1);
            }
          }}
        />
      )}
      {pairs && (
        <Pairs
          head={canMerge}
          onClose={(changed) => {
            setPairs(false);
            setRound((value) => value + 1);
            if (changed) list.reload();
          }}
        />
      )}
    </>
  );
}

function ClientCard({ client, onClose }: { client: Client; onClose: () => void }) {
  const card = t.clients.card;
  const facts: [string, string][] = [
    [card.contactPerson, client.contact_person],
    [card.activity, client.activity],
    [card.address, client.address],
    [card.email, client.email],
    [card.site, client.site],
    [card.bin, client.bin],
    [card.manager, client.manager_name],
    [card.lastContact, formatDate(client.last_contact_on)],
    [card.nextContact, formatDate(client.next_contact_on)],
    [card.nextStep, client.next_step],
    [card.taskStatus, client.task_status],
    [card.statusText, client.status_text],
  ];
  return (
    <Modal title={client.name} onClose={onClose}>
      <p className="card-line">
        <Status code={client.status} />
        <span>{client.city}</span>
      </p>
      {client.contacts.length > 0 && (
        <section className="card-part">
          <h3>{card.contacts}</h3>
          <ul className="phones">
            {client.contacts.map((contact) => (
              <li key={contact.id}>
                <a className="num" href={`tel:${contact.phone}`}>
                  {formatPhone(contact.phone)}
                </a>
                <span>
                  {[contact.name, contact.kind === "landline" ? card.landline : "", contact.is_primary ? card.primary : ""]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
      <dl className="facts">
        {facts
          .filter(([, value]) => value)
          .map(([title, value]) => (
            <div key={title}>
              <dt>{title}</dt>
              <dd>{value}</dd>
            </div>
          ))}
      </dl>
      {client.note && (
        <section className="card-part">
          <h3>{card.note}</h3>
          <p className="note">{client.note}</p>
        </section>
      )}
    </Modal>
  );
}
