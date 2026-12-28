import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { ArrowRightLeft, Pencil, Plus, X } from "lucide-react";
import { getJson, postJson } from "../api";
import type { Me } from "../api";
import { DOT, formatDate, formatStamp } from "../format";
import { mailHref, placeHref, siteHref } from "../links";
import { OpenClient } from "../nav";
import type { Card } from "../place";
import { canWrite } from "../rights";
import { t } from "../strings";
import type { Client, Deal, Merge } from "../types";
import { afterMove, problemText, useAgain } from "../hooks";
import { useGuide } from "../guide";
import { HandWindow } from "./HandWindow";
import { cardName, freshFacts, nameText } from "../dialogName";
import { ErrorLine, Modal, NoteLine, Reading } from "../ui";
import type { Note } from "../ui";
import { cardDeals } from "../care";
import { stageName } from "../deals";
import ClientForm from "./ClientForm";
import ClientName from "./ClientName";
import DealWindow from "./DealWindow";
import WriteButton from "./WriteButton";
import LinkedText from "./LinkedText";
import OutLink from "./OutLink";
import PhoneLink from "./PhoneLink";
import LeadForm from "./LeadForm";
import ActPart from "./ActPart";
import OrdersPart from "./OrdersPart";
import SalesPart from "./SalesPart";
import OrderWindow from "./OrderWindow";
import ProfilePart from "./ProfilePart";
import CarePart from "./CarePart";
import { ClaimStart, ClaimWindow } from "./Claims";
import { SampleWindow } from "./Samples";

// Карточка клиента: 1 реализация для раздела «Клиенты» (окно) и «Сообщений» (панель справа).
export function Status({ code }: { code: string }) {
  if (!code) return null;
  return <span className={`badge status-${code}`}>{t.clientStatus[code] ?? code}</span>;
}

export default function ClientCard(props: {
  me: Me;
  // Окно поверх экрана или панель справа в «Сообщениях» (S62).
  frame?: "modal" | "panel";
  // null: карточка ещё читается, окно уже на экране и показывает reading.
  client: Client | null;
  reading?: ReactNode;
  // Чья карточка читается: номер стоит в адресе и пока её нет (T73).
  card?: Card;
  // Имя собеседника: в «Сообщениях» клиент без имени назван им, а не номером.
  called?: string;
  canEdit: boolean;
  canUndo: boolean;
  onChange: (client: Client) => void;
  onClose: () => void;
}) {
  const { client: given, onClose } = props;
  useGuide("client", given !== null && props.frame !== "panel");
  // Написать клиенту может тот, кто ведёт диалоги.
  const writes = canWrite(props.me);
  const [editing, setEditing] = useState(false);
  const [handing, setHanding] = useState(false);
  const [merges, setMerges] = useState<Merge[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [consentError, setConsentError] = useState("");
  // Отмена слияния вернула карточку: её акты, факты и заказы у этой больше не стоят.
  const [note, setNote] = useState<Note>(null);
  const [split, setSplit] = useState(0);

  // Карточки, которые слиты в эту карточку. Ошибка здесь не мешает карточке.
  useEffect(() => {
    if (!given) return;
    let active = true;
    getJson<Merge[]>(`/api/v1/clients/${given.id}/merges`)
      .then((rows) => {
        if (active) setMerges(rows);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [given]);

  const canDeal = props.me.actions.includes("deals.work");
  // Заказы клиента видит тот, у кого есть раздел «Заказы».
  const seesOrders = props.me.menu.includes("orders");
  const [orderOpen, setOrderOpen] = useState<number | null>(null);
  const [deals, setDeals] = useState<Deal[] | null>(null);
  const [dealsError, setDealsError] = useState("");
  const [again, retry] = useAgain(setDealsError);
  const work = deals && cardDeals(deals, props.me.menu.includes("claims"));
  const [dealOpen, setDealOpen] = useState<number | null>(null);
  const [sampleOpen, setSampleOpen] = useState<number | null>(null);
  const [claimOpen, setClaimOpen] = useState<number | null>(null);
  const [claiming, setClaiming] = useState(false);
  const [adding, setAdding] = useState(false);
  const [turn, setTurn] = useState(0);
  // Окно из карточки закрыли. В «Сообщениях» карточка всё это время стоит рядом и показывала
  // прежние заказы и слово «Лид» (T62, круг 73). Карточку уже закрыли — ответ её не открывает.
  const change = useRef(props.onChange);
  useEffect(() => {
    change.current = props.onChange;
  });
  useEffect(() => {
    if (turn === 0) return;
    let active = true;
    getJson<Client>(`/api/v1/clients/${given?.id}`)
      .then((fresh) => active && change.current(fresh))
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [given?.id, turn]);

  // Сделки клиента, которые видит человек.
  useEffect(() => {
    if (!canDeal || !given) return;
    let active = true;
    getJson<Deal[]>(`/api/v1/deals/client/${given.id}`)
      .then((rows) => {
        if (!active) return;
        setDeals(rows);
        setDealsError("");
      })
      .catch((problem) => active && setDealsError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [canDeal, given, turn, again]);

  // Ответ меняет текст этого же окна: 2 окна подряд мигали и стояли друг на друге (T62).
  if (!given)
    return (
      <Modal title={t.chat.profileTitle} card={props.card} onClose={onClose}>
        {props.reading}
      </Modal>
    );
  const client = given;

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
    setNote(null);
    try {
      await postJson(`/api/v1/clients/merges/${merge.id}/undo`);
      props.onChange(await getJson<Client>(`/api/v1/clients/${client.id}`));
      setNote({ ok: true, text: t.clients.merges.back(nameText(merge.name)) });
      setSplit((value) => value + 1);
      setTurn((value) => value + 1);
    } catch (problem) {
      // Слияние уже отменил другой человек: карточка показывает его сразу.
      const fresh = await afterMove(problem, () => getJson<Client>(`/api/v1/clients/${client.id}`));
      if (fresh) props.onChange(fresh);
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  const card = t.clients.card;
  const facts: [string, string, ((value: string) => string)?][] = [
    [card.contactPerson, client.contact_person],
    [card.activity, client.activity],
    [card.address, client.address, (value) => placeHref(client.city, value)],
    [card.email, client.email, mailHref],
    [card.site, client.site, siteHref],
    [card.bin, client.bin],
    [card.manager, client.manager_name || client.owner_name],
    [card.lastContact, formatDate(client.last_contact_on)],
    [card.nextContact, formatDate(client.next_contact_on)],
    [card.nextStep, client.next_step],
    [card.taskStatus, client.task_status],
    [card.statusText, client.status_text],
  ];
  const known = facts.filter(([, value]) => value);
  // Карточка уже открыта: в окнах из неё имя клиента — текст, а не ссылка на неё же.
  const nested =
    orderOpen !== null ? (
      <OrderWindow
        key={orderOpen}
        me={props.me}
        orderId={orderOpen}
        onOpen={setOrderOpen}
        onClose={() => {
          setOrderOpen(null);
          setTurn((value) => value + 1);
        }}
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
    ) : sampleOpen !== null ? (
      <SampleWindow
        me={props.me}
        sampleId={sampleOpen}
        openDeal
        onClose={() => {
          setSampleOpen(null);
          setTurn((value) => value + 1);
        }}
      />
    ) : claimOpen !== null ? (
      <ClaimWindow
        me={props.me}
        claimId={claimOpen}
        onClose={() => {
          setClaimOpen(null);
          setTurn((value) => value + 1);
        }}
      />
    ) : claiming ? (
      <ClaimStart
        me={props.me}
        client={client}
        onClose={() => {
          setClaiming(false);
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
    ) : handing ? (
      <HandWindow
        client={client}
        onClose={(saved) => {
          setHanding(false);
          setTurn((value) => value + 1);
          if (saved) props.onChange(saved);
        }}
      />
    ) : editing ? (
      <ClientForm
        me={props.me}
        client={client}
        onClose={(saved) => {
          setEditing(false);
          if (saved) props.onChange(saved);
        }}
      />
    ) : null;
  const window = nested && <OpenClient.Provider value={null}>{nested}</OpenClient.Provider>;
  const body = (
    <>
      <p className="card-line">
        {client.lead && <em className="row-lead">{t.clients.lead}</em>}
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
                <PhoneLink phone={contact.phone} />
                <span>
                  {freshFacts(client.name, [
                    contact.name,
                    contact.kind === "landline" ? card.landline : "",
                    contact.is_primary ? card.primary : "",
                  ])
                    .map(nameText)
                    .join(DOT)}
                </span>
                {writes && contact.kind !== "landline" && (
                  <WriteButton clientId={client.id} contactId={contact.id} />
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
      {known.length > 0 && (
        <dl className="facts">
          {known.map(([title, value, href]) => (
            <div key={title}>
              <dt>{title}</dt>
              <dd>
                <OutLink href={href ? href(value) : ""}>{value}</OutLink>
              </dd>
            </div>
          ))}
        </dl>
      )}
      {/* Своего клиента отдаёт менеджер, любого — РОП (T63, D-373). */}
      {canDeal && (client.mine || props.me.actions.includes("clients.manager")) && (
        <p className="card-part">
          <button className="link with-icon" type="button" onClick={() => setHanding(true)}>
            <ArrowRightLeft aria-hidden="true" />
            {t.clients.hand.open}
          </button>
        </p>
      )}
      {client.note && (
        <section className="card-part">
          <h3>{card.note}</h3>
          <p className="note">
            <LinkedText text={client.note} />
          </p>
        </section>
      )}
      {canDeal && (
        <section className="card-part">
          <h3>{t.deals.inCard}</h3>
          {/* Молчащая часть читается как «сделок нет», и человек заводит вторую (T62). */}
          {deals && dealsError && <ErrorLine text={dealsError} />}
          {!deals && <Reading error={dealsError} onRetry={retry} />}
          {work?.length === 0 && (
            <p className="muted">
              {client.lead
                ? t.deals.leadElsewhere
                : props.me.actions.includes("deals.all")
                  ? t.deals.noneInCard
                  : t.deals.noneOwn}
            </p>
          )}
          {(work?.length ?? 0) > 0 && (
            <ul className="merges">
              {work?.map((item) => (
                <li key={item.id}>
                  <span>
                    <b>{t.dealFunnels[item.funnel] ?? item.funnel}</b>
                    <small>
                      {[
                        item.result === "open"
                          ? stageName(item.funnel, item.stage)
                          : item.result === "won"
                            ? t.deals.resultWon
                            : t.deals.resultLost(
                                t.dealReasons[item.lost_reason] ?? item.lost_reason,
                              ),
                        item.owner,
                      ]
                        .filter(Boolean)
                        .join(DOT)}
                    </small>
                  </span>
                  <button className="link" type="button" onClick={() => setDealOpen(item.id)}>
                    {t.open}
                  </button>
                </li>
              ))}
            </ul>
          )}
          <button className="link with-icon" type="button" onClick={() => setAdding(true)}>
            <Plus aria-hidden="true" />
            {t.deals.newDeal}
          </button>
        </section>
      )}
      {seesOrders && <OrdersPart clientId={client.id} turn={turn} onOpen={setOrderOpen} />}
      {/* Внесли БИН — карточка связалась с покупателем 1С: оба блока 1С читаются заново. */}
      {seesOrders && <SalesPart key={`sales-${client.bin}-${split}`} clientId={client.id} />}
      <CarePart
        me={props.me}
        clientId={client.id}
        turn={turn}
        onSample={setSampleOpen}
        onClaim={setClaimOpen}
        onNewClaim={
          !client.lead && props.me.actions.includes("claims.create")
            ? () => setClaiming(true)
            : undefined
        }
      />
      {/* Лид без БИН: заказов и покупателя 1С у него нет, сверять нечего (T62, круг 73). */}
      {props.me.actions.includes("clients.act") && !(client.lead && !client.bin) && (
        <ActPart key={`act-${client.bin}-${split}`} clientId={client.id} />
      )}
      {/* Сначала работа с клиентом, потом то, что меняют редко: профиль и согласие (T62). */}
      <ProfilePart key={`profile-${split}`} clientId={client.id} canEdit={props.canEdit} />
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
      {merges.length > 0 && (
        <section className="card-part">
          <h3>{t.clients.merges.title}</h3>
          <ul className="merges">
            {merges.map((merge) => (
              <li key={merge.id}>
                <span>
                  <b>
                    <ClientName id={merge.back ?? null} name={merge.name} />
                  </b>
                  <small>
                    {[
                      merge.city,
                      formatDate(merge.created_at),
                      merge.auto
                        ? t.clients.merges.auto
                        : merge.by
                          ? t.clients.merges.by(merge.by)
                          : "",
                      merge.undone ? t.clients.merges.undone : "",
                    ]
                      .filter(Boolean)
                      .join(DOT)}
                  </small>
                  {props.canUndo && !merge.undone && merge.first && (
                    <small className="muted">{t.clients.merges.later(nameText(merge.first))}</small>
                  )}
                </span>
                {props.canUndo && !merge.undone && !merge.first && (
                  <button
                    className="link"
                    type="button"
                    disabled={busy}
                    onClick={() => void undo(merge)}
                  >
                    {t.clients.merges.undo}
                  </button>
                )}
              </li>
            ))}
          </ul>
          {props.canUndo && merges.some((merge) => !merge.undone) && (
            <p className="form-hint">{t.clients.merges.hint}</p>
          )}
          <NoteLine note={note} />
          {error && <ErrorLine text={error} />}
        </section>
      )}
    </>
  );
  const name = cardName(client.name, props.called);
  if (props.frame !== "panel")
    return (
      window ?? (
        <Modal title={name} card={{ kind: "client", id: client.id }} onClose={onClose}>
          {body}
        </Modal>
      )
    );
  // Панель справа: карточка остаётся на экране, окно сделки или заказа встаёт поверх.
  return (
    <>
      <aside className="client-panel" aria-label={name}>
        <header className="panel-head">
          <h2>{name}</h2>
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
