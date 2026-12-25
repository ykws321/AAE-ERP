import { useContext, useEffect, useState } from "react";
import { StartView, useViews, useStartView } from "../nav";
import { CopyCheck, Link2, UserPen, Plus, Search, Upload } from "lucide-react";
import { getJson } from "../api";
import type { Me } from "../api";
import { DOT, formatDate, formatPhone } from "../format";
import { agreedText, talkedText } from "../deals";
import { t } from "../strings";
import type { BuyerPage, Client, ClientPage, PairPage, UnfilledPage } from "../types";
import { useDebounced, useList, usePulse } from "../hooks";
import { nameText } from "../dialogName";
import { useKept } from "../place";
import { ActionMenu, Empty, ErrorLine, SectionHead } from "../ui";
import type { Action } from "../ui";
import Buyers from "./Buyers";
import ClientForm from "./ClientForm";
import DealWindow from "./DealWindow";
import Funnel from "./Funnel";
import LeadForm from "./LeadForm";
import ImportWizard from "./ImportWizard";
import Pairs from "./Pairs";
import Prospects from "./Prospects";
import Unfilled from "./Unfilled";
import ClientCard, { Status } from "./ClientCard";

const STATUSES = ["in_progress", "waiting", "active", "refused"];

// Названия нет — карточку зовут именем контакта: второй раз под ним оно не стоит (T62).
const contactOf = (client: Client) =>
  client.contact_person === client.name ? "" : client.contact_person;

export default function Clients({ me }: { me: Me }) {
  const [text, setText] = useKept("clients.text", "");
  const [city, setCity] = useKept("clients.city", "");
  const [picked, setStatus] = useKept("clients.status", "");
  const [keptOwner, setOwner] = useKept("clients.owner", "");
  const [open, setOpen] = useState<Client | null>(null);
  const [importing, setImporting] = useState(false);
  const query = useDebounced(text.trim());
  const canDeal = me.actions.includes("deals.work");
  const [view, setView] = useStartView("list");
  // Под риском колонка «Статус» — статус ритма: отбора по статусу клиента там нет.
  const status = view === "risk" ? "" : picked;
  // Отбор по менеджеру (T62, круг 77). «Под риском» менеджер и так видит только своих.
  const canPickAny = me.actions.includes("deals.all");
  const owner = canDeal && (canPickAny || view !== "risk") ? keptOwner : "";
  // «Клиенты», «Лиды» (S70) и «Под риском» (T62) — тот же список с фильтром.
  const kind = ["clients", "leads", "risk"].includes(view) ? view : "";
  const list = useList<Client, ClientPage>(
    (offset) =>
      getJson<ClientPage>("/api/v1/clients", {
        ...{ q: query, city, status, kind, owner },
        ...{ offset, limit: 50 },
      }),
    `${query}|${city}|${status}|${kind}|${owner}`,
  );
  usePulse(list.reload);
  const canImport = me.actions.includes("clients.import");
  const canEdit = me.actions.includes("clients.edit");
  // Представления: все клиенты, клиенты, лиды. «Под риском» и воронка — с правом на сделки.
  useViews(
    [
      { key: "list", label: t.clients.views.list },
      { key: "clients", label: t.clients.views.clients },
      { key: "leads", label: t.clients.views.leads },
      ...(canDeal
        ? [
            { key: "risk", label: t.clients.views.risk },
            { key: "board", label: t.clients.views.board },
          ]
        : []),
      { key: "search", label: t.clients.views.search },
    ],
    view,
    setView,
  );
  const [leading, setLeading] = useState(false);
  const [deal, setDeal] = useState<number | null>(null);
  const [creating, setCreating] = useState(false);
  const canAnswer = me.actions.includes("clients.pairs");
  const canMerge = me.actions.includes("clients.merge");
  // Плитки «Качества данных» открывают окно сразу: раздел ведёт к записям, а не к началу списка.
  const start = useContext(StartView);
  const [pairs, setPairs] = useState(canAnswer && start === "pairs");
  const [questions, setQuestions] = useState(0);
  const [round, setRound] = useState(0);

  const [buyers, setBuyers] = useState(canMerge && start === "buyers");
  const [loose, setLoose] = useState(0);
  // Покупатели 1С без карточки (T72): число для кнопки. Ошибка здесь не мешает списку.
  useEffect(() => {
    if (!canMerge) return;
    let active = true;
    getJson<BuyerPage>("/api/v1/clients/buyers", { limit: 1 })
      .then((page) => {
        if (active) setLoose(page.total);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [canMerge, round]);

  // Карточки без города или деятельности (T62, круг 115): менеджер видит своих, руководитель — всех.
  const [filling, setFilling] = useState(canEdit && start === "unfilled");
  const [blank, setBlank] = useState(0);
  useEffect(() => {
    if (!canEdit) return;
    let active = true;
    getJson<UnfilledPage>("/api/v1/clients/unfilled", { limit: 1 })
      .then((page) => {
        if (active) setBlank(page.total);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [canEdit, round]);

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
  const filtered = Boolean(query || city || status || owner);
  const owners = canPickAny
    ? [
        ["", t.clients.allManagers],
        ...(list.data?.managers ?? []).map((person) => [String(person.id), person.name]),
        ["none", t.clients.noManager],
      ]
    : [
        ["", t.clients.allManagers],
        [String(me.id), t.clients.onlyMine],
      ];
  const total = list.data?.total ?? 0;

  // 1 главное действие (T62): в «Клиентах» — новый клиент, в остальных представлениях — новый лид.
  // Редкое — слияние похожих и загрузка файла — в меню «Другие действия».
  const all: (Action & { key: string; on: boolean })[] = [
    {
      key: "lead",
      on: canDeal,
      label: t.deals.newLead,
      icon: Plus,
      onPick: () => setLeading(true),
    },
    {
      key: "client",
      on: canEdit,
      label: t.clients.newButton,
      icon: Plus,
      onPick: () => setCreating(true),
    },
    {
      key: "pairs",
      on: canAnswer && (canMerge || questions > 0),
      label: t.pairs.button(questions),
      icon: CopyCheck,
      onPick: () => setPairs(true),
    },
    {
      key: "buyers",
      on: canMerge && loose > 0,
      label: t.buyers.button(loose),
      icon: Link2,
      onPick: () => setBuyers(true),
    },
    {
      key: "unfilled",
      on: canEdit && blank > 0,
      label: t.unfilled.button(blank),
      icon: UserPen,
      onPick: () => setFilling(true),
    },
    {
      key: "import",
      on: canImport,
      label: t.clients.importButton,
      icon: Upload,
      onPick: () => setImporting(true),
    },
  ];
  const actions = all.filter((item) => item.on);
  const first = view === "clients" ? "client" : "lead";
  const main = actions.find((item) => item.key === first) ?? actions[0];

  return (
    <>
      <SectionHead>
        {/* Поиск компаний (S78) — свои кнопки: кнопки карточек клиентов там не нужны. */}
        {view !== "search" && main && (
          <>
            <ActionMenu items={actions.filter((item) => item !== main)} />
            <button className="primary compact" type="button" onClick={main.onPick}>
              {main.icon && <main.icon aria-hidden="true" />}
              {main.label}
            </button>
          </>
        )}
      </SectionHead>
      {view === "board" && <Funnel me={me} round={round} />}
      {view === "search" && <Prospects />}
      {view !== "board" && view !== "search" && (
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
            {view !== "risk" && (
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
            )}
            {canDeal && (canPickAny || view !== "risk") && (
              <select
                value={owner}
                aria-label={t.clients.columns.manager}
                onChange={(event) => setOwner(event.target.value)}
              >
                {owners.map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            )}
            {list.data && (
              <span className="count num">
                {(view === "list"
                  ? t.clients.allCount
                  : view === "leads"
                    ? t.clients.leadCount
                    : t.clients.count)(total)}
              </span>
            )}
          </div>
          {list.error && <ErrorLine text={list.error} onRetry={list.reload} />}
          {list.data && total === 0 && !filtered && (view === "leads" || view === "risk") && (
            <Empty
              title={
                view === "leads"
                  ? t.clients.noLeads
                  : me.actions.includes("deals.all")
                    ? t.clients.noRisk
                    : t.clients.noRiskMine
              }
            />
          )}
          {list.data && total === 0 && !filtered && view !== "leads" && view !== "risk" && (
            <Empty title={t.clients.empty} hint={canImport ? t.clients.emptyHint : undefined}>
              {canImport && (
                <button className="ghost compact" type="button" onClick={() => setImporting(true)}>
                  <Upload aria-hidden="true" />
                  {t.clients.importButton}
                </button>
              )}
            </Empty>
          )}
          {list.data && total === 0 && filtered && <Empty title={t.clients.nothingFound} />}
          {list.items.length > 0 && (
            <div
              className="rows clients"
              role="group"
              aria-label={t.menu.clients}
              aria-busy={list.busy}
            >
              {/* Строка — кнопка: чтение вслух называет её целиком, шапка нужна только глазам. */}
              <div className="rows-head" aria-hidden="true">
                {Object.values(t.clients.columns).map((title) => (
                  <span key={title}>{title}</span>
                ))}
              </div>
              {list.items.map((client) => {
                const phone = client.contacts[0];
                return (
                  <button
                    className="row"
                    type="button"
                    key={client.id}
                    onClick={() => setOpen(client)}
                  >
                    <span className="cell-name">
                      <b>
                        {client.lead && view !== "leads" && (
                          <em className="row-lead">{t.clients.lead}</em>
                        )}
                        {nameText(client.name)}
                      </b>
                      {/* Под риском: сколько дней клиент молчит и какой у него порог. */}
                      <small className={client.rhythm ? "num" : undefined}>
                        {client.rhythm
                          ? [
                              client.rhythm.agreed?.on ? agreedText(client.rhythm.agreed) : "",
                              t.rhythm.days(client.rhythm.days, client.rhythm.threshold),
                            ]
                              .filter(Boolean)
                              .join(DOT)
                          : client.activity || contactOf(client)}
                      </small>
                    </span>
                    <span className="cell-city">{client.city}</span>
                    <span className="cell-phone num">
                      {phone ? (
                        formatPhone(phone.phone).replaceAll(" ", "\u00a0")
                      ) : (
                        <i>{t.clients.noPhone}</i>
                      )}
                      {client.contacts.length > 1 && (
                        <small>{t.clients.morePhones(client.contacts.length - 1)}</small>
                      )}
                    </span>
                    <span className="cell-status">
                      {client.rhythm?.agreed ? (
                        <span className="badge">{talkedText(client.rhythm.agreed)}</span>
                      ) : client.rhythm ? (
                        <span className="badge status-refused">
                          {t.rhythmStatus[client.rhythm.status]}
                        </span>
                      ) : (
                        <Status code={client.status} />
                      )}
                    </span>
                    <span className="cell-date num">{formatDate(client.last_contact_on)}</span>
                    <span className="cell-manager">{client.manager_name || client.owner_name}</span>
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
          {!list.data && !list.error && <p className="muted loading">{t.loading}</p>}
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
            list.reload();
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
      {buyers && (
        <Buyers
          onClose={(changed) => {
            setBuyers(false);
            if (changed) {
              list.reload();
              setRound((value) => value + 1);
            }
          }}
        />
      )}
      {filling && (
        <Unfilled
          onClose={(changed) => {
            setFilling(false);
            if (changed) {
              list.reload();
              setRound((value) => value + 1);
            }
          }}
        />
      )}
      {importing && (
        <ImportWizard
          canCompare={canAnswer}
          onClose={(changed, compare) => {
            setImporting(false);
            if (compare) setPairs(true);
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
