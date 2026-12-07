import { useEffect, useState } from "react";
import { Pencil, Plus, X } from "lucide-react";
import { getJson, postJson } from "../api";
import type { Me } from "../api";
import { formatDate, formatPhone, formatStamp } from "../format";
import { t } from "../strings";
import type { Client, Deal, Merge } from "../types";
import { problemText } from "../hooks";
import { ErrorLine, Modal } from "../ui";
import { stageName } from "../deals";
import ClientForm from "./ClientForm";
import DealWindow from "./DealWindow";
import WriteButton from "./WriteButton";
import LeadForm from "./LeadForm";
import ActPart from "./ActPart";
import OrdersPart from "./OrdersPart";
import SalesPart from "./SalesPart";
import OrderWindow from "./OrderWindow";
import ProfilePart from "./ProfilePart";

// Карточка клиента: 1 реализация для раздела «Клиенты» (окно) и «Сообщений» (панель справа).
export function Status({ code }: { code: string }) {
  if (!code) return null;
  return <span className={`badge status-${code}`}>{t.clientStatus[code] ?? code}</span>;
}

export default function ClientCard(props: {
  me: Me;
  // Окно поверх экрана или панель справа в «Сообщениях» (S62).
  frame?: "modal" | "panel";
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
  const window =
    orderOpen !== null ? (
      <OrderWindow
        key={orderOpen}
        me={props.me}
        orderId={orderOpen}
        onOpen={setOrderOpen}
        onClose={() => setOrderOpen(null)}
      />
    ) : dealOpen !== null ? (
      <DealWindow
        me={props.me}
        dealId={dealOpen}
        onClose={() => {
          setDealOpen(null);
          setTurn((value) => value + 1);
        }}
      />
    ) : adding ? (
      <LeadForm
        me={props.me}
        client={client}
        onClose={(created) => {
          setAdding(false);
          setTurn((value) => value + 1);
          if (created) setDealOpen(created.id);
        }}
      />
    ) : editing ? (
      <ClientForm
        client={client}
        onClose={(saved) => {
          setEditing(false);
          if (saved) props.onChange(saved);
        }}
      />
    ) : null;
  const body = (
    <>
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
      {seesOrders && <SalesPart clientId={client.id} />}
      {props.me.actions.includes("clients.act") && <ActPart clientId={client.id} />}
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
    </>
  );
  if (props.frame !== "panel")
    return (
      window ?? (
        <Modal title={client.name} onClose={onClose}>
          {body}
        </Modal>
      )
    );
  // Панель справа: карточка остаётся на экране, окно сделки или заказа встаёт поверх.
  return (
    <>
      <aside className="client-panel" aria-label={client.name}>
        <header className="panel-head">
          <h2>{client.name}</h2>
          <button
            className="icon-button"
            type="button"
            aria-label={t.chat.profileHide}
            title={t.chat.profileHide}
            onClick={onClose}
          >
            <X aria-hidden="true" />
          </button>
        </header>
        <div className="panel-body">{body}</div>
      </aside>
      {window}
    </>
  );
}
