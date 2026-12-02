import { useEffect, useState } from "react";
import { useViews } from "../nav";
import { CopyCheck, Pencil, Plus, Search, Upload } from "lucide-react";
import { getJson, postJson } from "../api";
import type { Me } from "../api";
import { formatDate, formatPhone, formatStamp } from "../format";
import { t } from "../strings";
import type { Client, ClientPage, Deal, Merge, PairPage } from "../types";
import { problemText, useDebounced, useList } from "../hooks";
import { Empty, ErrorLine, Modal } from "../ui";
import { stageName } from "../deals";
import ClientForm from "./ClientForm";
import DealWindow from "./DealWindow";
import WriteButton from "./WriteButton";
import Funnel from "./Funnel";
import LeadForm from "./LeadForm";
import ImportWizard from "./ImportWizard";
import Pairs from "./Pairs";
import OrdersPart from "./OrdersPart";
import OrderWindow from "./OrderWindow";
import ProfilePart from "./ProfilePart";

const STATUSES = ["in_progress", "waiting", "active", "refused"];

function Status({ code }: { code: string }) {
  if (!code) return null;
  return <span className={`badge status-${code}`}>{t.clientStatus[code] ?? code}</span>;
}

export default function Clients({ me, startView }: { me: Me; startView?: string | null }) {
  const [text, setText] = useState("");
  const [city, setCity] = useState("");
  const [status, setStatus] = useState("");
  const [open, setOpen] = useState<Client | null>(null);
  const [importing, setImporting] = useState(false);
  const query = useDebounced(text.trim());
  const list = useList<Client, ClientPage>(
    (offset) =>
      getJson<ClientPage>("/api/v1/clients", { q: query, city, status, offset, limit: 50 }),
    `${query}|${city}|${status}`,
  );
  const canImport = me.actions.includes("clients.import");
  const canEdit = me.actions.includes("clients.edit");
  const canDeal = me.actions.includes("deals.work");
  const [view, setView] = useState(startView === "board" && canDeal ? "board" : "list");
  // Представления: список клиентов и воронка сделок. Без права на сделки — только список.
  useViews(
    canDeal
      ? [
          { key: "list", label: t.clients.views.list },
          { key: "board", label: t.clients.views.board },
        ]
      : null,
    view,
    setView,
  );
  const [leading, setLeading] = useState(false);
  const [deal, setDeal] = useState<number | null>(null);
  const [creating, setCreating] = useState(false);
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
          {canDeal && (
            <button className="ghost with-icon" type="button" onClick={() => setLeading(true)}>
              <Plus aria-hidden="true" />
              {t.deals.newLead}
            </button>
          )}
          {canAnswer && (canMerge || questions > 0) && (
            <button className="ghost with-icon" type="button" onClick={() => setPairs(true)}>
              <CopyCheck aria-hidden="true" />
              {t.pairs.button(questions)}
            </button>
          )}
          {canEdit && (
            <button className="ghost with-icon" type="button" onClick={() => setCreating(true)}>
              <Plus aria-hidden="true" />
              {t.clients.newButton}
            </button>
          )}
          {importButton}
        </span>
      </div>
      {view === "board" && <Funnel me={me} round={round} />}
      {view === "list" && (
        <>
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
            <select
              value={city}
              aria-label={t.clients.columns.city}
              onChange={(event) => setCity(event.target.value)}
            >
              <option value="">{t.clients.allCities}</option>
              {(list.data?.cities ?? (city ? [city] : [])).map((name) => (
                <option key={name}>{name}</option>
              ))}
            </select>
            <select
              value={status}
              aria-label={t.clients.columns.status}
              onChange={(event) => setStatus(event.target.value)}
            >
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
            <div
              className="rows clients"
              role="table"
              aria-label={t.menu.clients}
              aria-busy={list.busy}
            >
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
                  <button
                    className="row"
                    role="row"
                    type="button"
                    key={client.id}
                    onClick={() => setOpen(client)}
                  >
                    <span className="cell-name" role="cell">
                      <b>{client.name}</b>
                      <small>{client.activity || client.contact_person}</small>
                    </span>
                    <span className="cell-city" role="cell">
                      {client.city}
                    </span>
                    <span className="cell-phone num" role="cell">
                      {phone ? formatPhone(phone.phone) : <i>{t.clients.noPhone}</i>}
                      {client.contacts.length > 1 && (
                        <small>{t.clients.morePhones(client.contacts.length - 1)}</small>
                      )}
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
        </>
      )}
      {leading && (
        <LeadForm
          me={me}
          onClose={(created) => {
            setLeading(false);
            if (created) {
              list.reload();
              setRound((value) => value + 1);
              setDeal(created.id);
            }
          }}
        />
      )}
      {deal !== null && (
        <DealWindow
          me={me}
          dealId={deal}
          onClose={() => {
            setDeal(null);
            setRound((value) => value + 1);
          }}
        />
      )}
      {open && (
        <ClientCard
          me={me}
          client={open}
          canEdit={canEdit}
          canUndo={canMerge}
          onChange={(client) => {
            setOpen(client);
            list.reload();
            setRound((value) => value + 1);
          }}
          onClose={() => setOpen(null)}
        />
      )}
      {creating && (
        <ClientForm
          client={null}
          onClose={(saved) => {
            setCreating(false);
            if (saved) {
              setOpen(saved);
              list.reload();
              setRound((value) => value + 1);
            }
          }}
        />
      )}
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

function ClientCard(props: {
  me: Me;
  client: Client;
  canEdit: boolean;
  canUndo: boolean;
  onChange: (client: Client) => void;
  onClose: () => void;
}) {
  const { client, onClose } = props;
  // Написать клиенту может тот, кто ведёт диалоги.
  const canWrite = props.me.menu.includes("chat") && props.me.actions.includes("chat.work");
  const [editing, setEditing] = useState(false);
  const [merges, setMerges] = useState<Merge[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [consentError, setConsentError] = useState("");

  // Карточки, которые слиты в эту карточку. Ошибка здесь не мешает карточке.
  useEffect(() => {
    let active = true;
    getJson<Merge[]>(`/api/v1/clients/${client.id}/merges`)
      .then((rows) => {
        if (active) setMerges(rows);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [client]);

  const canDeal = props.me.actions.includes("deals.work");
  // Заказы клиента видит тот, у кого есть раздел «Заказы».
  const seesOrders = props.me.menu.includes("orders");
  const [orderOpen, setOrderOpen] = useState<number | null>(null);
  const [deals, setDeals] = useState<Deal[]>([]);
  const [dealOpen, setDealOpen] = useState<number | null>(null);
  const [adding, setAdding] = useState(false);
  const [turn, setTurn] = useState(0);

  // Сделки клиента, которые видит человек.
  useEffect(() => {
    if (!canDeal) return;
    let active = true;
    getJson<Deal[]>(`/api/v1/deals/client/${client.id}`)
      .then((rows) => {
        if (active) setDeals(rows);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [canDeal, client, turn]);

  // Согласие на рассылку: сотрудник записывает его со слов клиента или снимает.
  async function consent(value: boolean) {
    if (value === client.mailing_consent) return;
    setBusy(true);
    setConsentError("");
    try {
      props.onChange(
        await postJson<Client>(`/api/v1/clients/${client.id}/consent`, { consent: value }),
      );
    } catch (problem) {
      setConsentError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  async function undo(merge: Merge) {
    setBusy(true);
    setError("");
    try {
      await postJson(`/api/v1/clients/merges/${merge.id}/undo`);
      props.onChange(await getJson<Client>(`/api/v1/clients/${client.id}`));
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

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
  if (orderOpen !== null) {
    return (
      <OrderWindow
        key={orderOpen}
        me={props.me}
        orderId={orderOpen}
        onOpen={setOrderOpen}
        onClose={() => setOrderOpen(null)}
      />
    );
  }
  if (dealOpen !== null) {
    return (
      <DealWindow
        me={props.me}
        dealId={dealOpen}
        onClose={() => {
          setDealOpen(null);
          setTurn((value) => value + 1);
        }}
      />
    );
  }
  if (adding) {
    return (
      <LeadForm
        me={props.me}
        client={client}
        onClose={(created) => {
          setAdding(false);
          setTurn((value) => value + 1);
          if (created) setDealOpen(created.id);
        }}
      />
    );
  }
  if (editing) {
    return (
      <ClientForm
        client={client}
        onClose={(saved) => {
          setEditing(false);
          if (saved) props.onChange(saved);
        }}
      />
    );
  }
  return (
    <Modal title={client.name} onClose={onClose}>
      <p className="card-line">
        <Status code={client.status} />
        <span>{client.city}</span>
        {props.canEdit && (
          <button
            className="link with-icon card-edit"
            type="button"
            onClick={() => setEditing(true)}
          >
            <Pencil aria-hidden="true" />
            {t.clients.edit}
          </button>
        )}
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
                  {[
                    contact.name,
                    contact.kind === "landline" ? card.landline : "",
                    contact.is_primary ? card.primary : "",
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
                {canWrite && contact.kind !== "landline" && (
                  <WriteButton clientId={client.id} contactId={contact.id} />
                )}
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
      <section className="card-part consent-part">
        <h3>{card.consent}</h3>
        <p className="muted">
          {client.mailing_consent
            ? card.consentYes(formatStamp(client.mailing_consent_at))
            : card.consentNo}
        </p>
        {props.canEdit && (
          <>
            <span className="switch small" role="group" aria-label={card.consent}>
              <button
                type="button"
                aria-pressed={client.mailing_consent}
                disabled={busy}
                onClick={() => consent(true)}
              >
                {card.consentOn}
              </button>
              <button
                type="button"
                aria-pressed={!client.mailing_consent}
                disabled={busy}
                onClick={() => consent(false)}
              >
                {card.consentOff}
              </button>
            </span>
            <p className="form-hint">{card.consentHint}</p>
          </>
        )}
        {consentError && <ErrorLine text={consentError} />}
      </section>
      <ProfilePart clientId={client.id} canEdit={props.canEdit} />
      {client.note && (
        <section className="card-part">
          <h3>{card.note}</h3>
          <p className="note">{client.note}</p>
        </section>
      )}
      {canDeal && (
        <section className="card-part">
          <h3>{t.deals.inCard}</h3>
          <ul className="merges">
            {deals.map((item) => (
              <li key={item.id}>
                <span>
                  <b>{t.dealFunnels[item.funnel] ?? item.funnel}</b>
                  <small>
                    {[
                      item.result === "open"
                        ? stageName(item.funnel, item.stage)
                        : item.result === "won"
                          ? t.deals.resultWon
                          : t.deals.resultLost(t.dealReasons[item.lost_reason] ?? item.lost_reason),
                      item.owner,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </small>
                </span>
                <button className="link" type="button" onClick={() => setDealOpen(item.id)}>
                  {t.open}
                </button>
              </li>
            ))}
          </ul>
          <button className="link with-icon" type="button" onClick={() => setAdding(true)}>
            <Plus aria-hidden="true" />
            {t.deals.newDeal}
          </button>
        </section>
      )}
      {seesOrders && <OrdersPart clientId={client.id} onOpen={setOrderOpen} />}
      {merges.length > 0 && (
        <section className="card-part">
          <h3>{t.clients.merges.title}</h3>
          <ul className="merges">
            {merges.map((merge) => (
              <li key={merge.id}>
                <span>
                  <b>{merge.name}</b>
                  <small>
                    {[
                      merge.city,
                      formatDate(merge.created_at.slice(0, 10)),
                      merge.auto
                        ? t.clients.merges.auto
                        : merge.by
                          ? t.clients.merges.by(merge.by)
                          : "",
                      merge.undone ? t.clients.merges.undone : "",
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </small>
                </span>
                {props.canUndo && !merge.undone && (
                  <button
                    className="link"
                    type="button"
                    disabled={busy}
                    title={t.clients.merges.hint}
                    onClick={() => void undo(merge)}
                  >
                    {t.clients.merges.undo}
                  </button>
                )}
              </li>
            ))}
          </ul>
          {error && <ErrorLine text={error} />}
        </section>
      )}
    </Modal>
  );
}
