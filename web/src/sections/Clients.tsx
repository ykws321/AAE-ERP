import { useEffect, useState } from "react";
import { useViews } from "../nav";
import { CopyCheck, Plus, Search, Upload } from "lucide-react";
import { getJson } from "../api";
import type { Me } from "../api";
import { formatDate, formatPhone } from "../format";
import { t } from "../strings";
import type { Client, ClientPage, PairPage } from "../types";
import { useDebounced, useList } from "../hooks";
import { Empty, ErrorLine, PageTitle } from "../ui";
import ClientForm from "./ClientForm";
import DealWindow from "./DealWindow";
import Funnel from "./Funnel";
import LeadForm from "./LeadForm";
import ImportWizard from "./ImportWizard";
import Pairs from "./Pairs";
import Prospects from "./Prospects";
import ClientCard, { Status } from "./ClientCard";

const STATUSES = ["in_progress", "waiting", "active", "refused"];

export default function Clients({ me, startView }: { me: Me; startView?: string | null }) {
  const [text, setText] = useState("");
  const [city, setCity] = useState("");
  const [status, setStatus] = useState("");
  const [open, setOpen] = useState<Client | null>(null);
  const [importing, setImporting] = useState(false);
  const query = useDebounced(text.trim());
  const canDeal = me.actions.includes("deals.work");
  const [view, setView] = useState(startView === "board" && canDeal ? "board" : "list");
  // Вкладки «Клиенты» и «Лиды» — тот же список с фильтром (S70).
  const kind = view === "clients" || view === "leads" ? view : "";
  const list = useList<Client, ClientPage>(
    (offset) =>
      getJson<ClientPage>("/api/v1/clients", { q: query, city, status, kind, offset, limit: 50 }),
    `${query}|${city}|${status}|${kind}`,
  );
  const canImport = me.actions.includes("clients.import");
  const canEdit = me.actions.includes("clients.edit");
  // Представления: все клиенты, клиенты, лиды и воронка сделок. Воронка — с правом на сделки.
  useViews(
    [
      { key: "list", label: t.clients.views.list },
      { key: "clients", label: t.clients.views.clients },
      { key: "leads", label: t.clients.views.leads },
      ...(canDeal ? [{ key: "board", label: t.clients.views.board }] : []),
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
        <PageTitle />
        {/* Поиск компаний (S78) — свои кнопки: кнопки карточек клиентов там не нужны. */}
        {view !== "search" && (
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
        )}
      </div>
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
            {list.data && (
              <span className="count num">
                {kind === "leads" ? t.clients.leadCount(total) : t.clients.count(total)}
              </span>
            )}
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
                      <b>
                        {client.lead && <em className="row-lead">{t.clients.lead}</em>}
                        {client.name}
                      </b>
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
