import { useCallback, useContext, useEffect, useState } from "react";
import type { CSSProperties } from "react";
import { FileDown, FileSpreadsheet, Save, Search, Send, X } from "lucide-react";
import { askFirst } from "../ask";
import { GoView, useViews, useStartView } from "../nav";
import { getJson, isChanged, postFile, postJson } from "../api";
import type { Me } from "../api";
import { DOT, formatCount, formatDate, says } from "../format";
import { problemText, SLOW_PULSE_MS, useAgain, useDebounced, usePulse } from "../hooks";
import {
  addProduct,
  discountValue,
  freshDraft,
  isTouched,
  previewFacts,
  priceText,
  pricesHint,
  reasonText,
  removeProduct,
  sections,
  specFrom,
  toggleColumn,
  toggleType,
  typeLocked,
  PRICE_COLUMNS,
  droppedText,
} from "../prices";
import type { PriceDraft } from "../prices";
import { keepWork, keptWork } from "../typed";
import { UndoRow } from "../UndoBar";
import { saveFile } from "../papers";
import { t } from "../strings";
import { toggleId } from "../messages";
import type { PricePreview, PriceSetup, PriceSpec, PriceTemplate } from "../types";
import {
  Empty,
  ErrorLine,
  FaultLine,
  HeadAction,
  LongText,
  NoteLine,
  OnecLate,
  SectionHead,
} from "../ui";
import type { Fault } from "../ui";
import PriceSendWindow from "./PriceSendWindow";
import PriceHistory from "./PriceHistory";
import PriceCards from "./PriceCards";
import PriceIndustries from "./PriceIndustries";
import PriceProductPicker from "./PriceProductPicker";

const API = "/api/v1/prices";
const p = t.prices;
type Tab = "build" | "lists" | "history" | "industries" | "cards";

// Рубрики 1С: список с поиском. Ничего не выбрано — все рубрики.
function GroupPicker(props: {
  groups: PriceSetup["groups"];
  chosen: string[];
  onChange: (groups: string[]) => void;
}) {
  const [text, setText] = useState("");
  const shown = props.groups.filter((group) => says(group.name, text));
  return (
    <details className="price-groups">
      <summary>{props.chosen.length ? p.groupsChosen(props.chosen.length) : p.allGroups}</summary>
      <label className="search">
        <Search aria-hidden="true" />
        <input
          type="search"
          value={text}
          placeholder={p.groupSearch}
          aria-label={p.groupSearch}
          onChange={(event) => setText(event.target.value)}
        />
      </label>
      {props.chosen.length > 0 && (
        <button className="link" type="button" onClick={() => props.onChange([])}>
          {p.allGroups}
        </button>
      )}
      <ul>
        {shown.map((group) => (
          <li key={group.name}>
            <label className="check">
              <input
                type="checkbox"
                checked={props.chosen.includes(group.name)}
                onChange={() =>
                  props.onChange(
                    props.chosen.includes(group.name)
                      ? props.chosen.filter((name) => name !== group.name)
                      : [...props.chosen, group.name],
                  )
                }
              />
              <span>{group.name || p.noGroup}</span>
              <small className="num">{formatCount(group.count)}</small>
            </label>
          </li>
        ))}
      </ul>
    </details>
  );
}

// Вкладка «Собрать»: настройки слева, прайс справа. На телефоне — 1 колонка.
function Builder(props: {
  setup: PriceSetup;
  templates: PriceTemplate[];
  listId: number | null;
  // Под этим именем вкладка держит несохранённую сборку (D-345).
  hold: string;
  // Прошлая сборка, которую закрыл выбор другого шаблона: её можно вернуть.
  last: PriceDraft | null;
  onLast: () => void;
  onList: (id: number | null) => void;
  onSaved: (row: PriceTemplate) => void;
  // Шаблон изменил кто-то другой: список шаблонов перечитать.
  onStale: () => void;
}) {
  const { setup } = props;
  const template = props.templates.find((row) => row.id === props.listId) ?? null;
  const { hold } = props;
  const [first] = useState<PriceDraft>(() => {
    const kept = keptWork<PriceDraft>(hold);
    // Пока человека не было, индустрию или тип цен могли убрать: у них нет кнопки.
    return kept ? { ...kept, spec: specFrom(kept.spec, setup) } : freshDraft(setup, template);
  });
  const [spec, setSpec] = useState<PriceSpec>(first.spec);
  const [title, setTitle] = useState(first.title);
  // Версия шаблона, с которой человек начал сборку (D-236): свежий список её не подменяет.
  const [seen, setSeen] = useState(first.seen);
  const [discount, setDiscount] = useState(first.discount);
  // Прайс, который уже ушёл клиенту: пока его не меняли, терять нечего.
  const [sent, setSent] = useState(first.sent);
  const draft: PriceDraft = { listId: props.listId, title, spec, discount, seen, sent };
  const touched = isTouched(draft, freshDraft(setup, template));
  useEffect(() => {
    keepWork(hold, draft, touched && !(sent && !isTouched(draft, sent)));
  });
  const [doc, setDoc] = useState<PricePreview | null>(null);
  // Просмотр и кнопки ошибаются отдельно: «Повторить» собирает просмотр, а не сохраняет прайс.
  const [lost, setLost] = useState("");
  const [again, retry] = useAgain(setLost);
  // Клиенту уйдут цены на миг отправки: на экране стоят они же, а не утренние.
  usePulse(retry, SLOW_PULSE_MS);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [sending, setSending] = useState(false);
  const [short, setShort] = useState(true);
  // Товар, который только что добавили: в длинном прайсе его строку не видно.
  const [added, setAdded] = useState("");
  const wanted = useDebounced(JSON.stringify({ ...spec, discount: discountValue(discount) }), 250);

  useEffect(() => {
    let active = true;
    const query = props.listId ? `?list_id=${props.listId}` : "";
    postJson<PricePreview>(`${API}/preview${query}`, JSON.parse(wanted) as PriceSpec)
      .then((data) => {
        if (!active) return;
        setDoc(data);
        setLost("");
        setError("");
      })
      .catch((problem) => active && setLost(problemText(problem)));
    return () => {
      active = false;
    };
  }, [wanted, props.listId, again]);

  function change(next: Partial<PriceSpec>) {
    setSpec((current) => ({ ...current, ...next }));
    setNotice("");
  }

  function body() {
    return { ...spec, discount: discountValue(discount) };
  }

  async function download(format: "pdf" | "xlsx") {
    setBusy(true);
    try {
      const file = await postFile(`${API}/file`, {
        spec: body(),
        title,
        format,
        list_id: props.listId,
      });
      saveFile(file.blob, file.name);
      setError("");
    } catch (problem) {
      setError(problemText(problem));
    }
    setBusy(false);
  }

  async function save(asNew: boolean) {
    setBusy(true);
    try {
      const old = template && !asNew;
      const path = old ? `${API}/lists/${template.id}` : `${API}/lists`;
      const row = await postJson<PriceTemplate>(
        path,
        { title, spec: body() },
        old ? seen : undefined,
      );
      setSeen(row.updated_at);
      props.onSaved(row);
      setNotice(p.saved);
      setError("");
    } catch (problem) {
      setError(problemText(problem));
      if (isChanged(problem)) props.onStale();
    }
    setBusy(false);
  }

  const dropped = template ? droppedText(template.spec, setup, template.gone_products) : "";
  const kinds = doc?.price_types ?? [];
  const canSave = template ? template.mine || setup.can_edit : true;
  return (
    <div className="price-build">
      <form className="price-setup" onSubmit={(event) => event.preventDefault()}>
        <label className="field">
          {p.template}
          <select
            value={props.listId ?? ""}
            onChange={(event) =>
              props.onList(event.target.value ? Number(event.target.value) : null)
            }
          >
            <option value="">{p.noTemplate}</option>
            {props.templates.map((row) => (
              <option key={row.id} value={row.id}>
                {row.title}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          {p.title}
          <input value={title} maxLength={160} onChange={(event) => setTitle(event.target.value)} />
        </label>
        {touched && (
          <button className="link" type="button" onClick={() => props.onList(props.listId)}>
            {p.startOver}
          </button>
        )}
        {props.last && (
          <UndoRow text={p.lastDraft(props.last.title)} busy={busy} onBack={props.onLast} />
        )}
        {dropped && <p className="notice-warn">{dropped}</p>}
        <fieldset className="price-part">
          <legend>{p.industries}</legend>
          <p className="form-hint">{p.industriesHint}</p>
          <div className="price-pills">
            {setup.industries.map((industry) => (
              <button
                key={industry.id}
                type="button"
                className="price-chip"
                aria-pressed={spec.industries.includes(industry.id)}
                onClick={() => change({ industries: toggleId(spec.industries, industry.id) })}
              >
                {industry.name}
                <small className="num">{formatCount(industry.count)}</small>
              </button>
            ))}
          </div>
          <label className="check">
            <input
              type="checkbox"
              checked={spec.with_related}
              onChange={(event) => change({ with_related: event.target.checked })}
            />
            <span>{p.withRelated}</span>
          </label>
        </fieldset>
        {/* На телефоне редкие настройки свёрнуты: первым идёт прайс. */}
        <button
          className="ghost price-toggle"
          type="button"
          aria-expanded={!short}
          onClick={() => setShort((value) => !value)}
        >
          {short ? p.moreSettings : p.lessSettings}
        </button>
        <div className={short ? "price-extra short" : "price-extra"}>
          <fieldset className="price-part">
            <legend>{p.groups}</legend>
            <GroupPicker
              groups={setup.groups}
              chosen={spec.groups}
              onChange={(groups) => change({ groups })}
            />
          </fieldset>
          <fieldset className="price-part">
            <legend>{p.priceTypes}</legend>
            <p className="form-hint">{p.priceTypesHint}</p>
            {setup.price_types.map((kind) => (
              <label className="check" key={kind.id}>
                <input
                  type="checkbox"
                  checked={spec.price_types.includes(kind.id)}
                  disabled={typeLocked(spec.price_types, kind.id)}
                  onChange={() => change({ price_types: toggleType(spec.price_types, kind.id) })}
                />
                <span>{kind.name}</span>
              </label>
            ))}
          </fieldset>
          <fieldset className="price-part">
            <legend>{p.columns}</legend>
            <div className="price-checks">
              {PRICE_COLUMNS.map((name) => (
                <label className="check" key={name}>
                  <input
                    type="checkbox"
                    checked={spec.columns.includes(name)}
                    onChange={() => change({ columns: toggleColumn(spec.columns, name) })}
                  />
                  <span>{p.columnNames[name]}</span>
                </label>
              ))}
            </div>
            <label className="check">
              <input
                type="checkbox"
                checked={spec.hide_empty}
                onChange={(event) => change({ hide_empty: event.target.checked })}
              />
              <span>{p.hideEmpty}</span>
            </label>
            <label className="field">
              {p.sort}
              <select
                value={spec.sort}
                onChange={(event) => change({ sort: event.target.value as PriceSpec["sort"] })}
              >
                <option value="group">{p.sortGroup}</option>
                <option value="name">{p.sortName}</option>
              </select>
            </label>
          </fieldset>
          {setup.can_discount ? (
            <label className="field">
              {p.discount}
              <input
                inputMode="decimal"
                value={discount}
                placeholder="0"
                onChange={(event) => setDiscount(event.target.value)}
              />
            </label>
          ) : (
            Number(spec.discount) > 0 && (
              <p className="form-hint">{p.discountFixed(spec.discount)}</p>
            )
          )}
          <label className="field">
            {p.note}
            <LongText
              rows={2}
              limit={500}
              value={spec.note}
              placeholder={p.notePlaceholder}
              onChange={(event) => change({ note: event.target.value })}
            />
          </label>
          <fieldset className="price-part">
            <legend>{p.addProduct}</legend>
            <PriceProductPicker
              label={p.addProduct}
              onPick={(product) => {
                setSpec((current) => addProduct(current, product.id));
                setAdded(product.name);
              }}
            />
            <NoteLine note={added ? { ok: true, text: p.addedNote(added) } : null} />
          </fieldset>
        </div>
      </form>

      <section className="price-sheet" aria-busy={!doc}>
        <div className="price-actions">
          {setup.can_send && (
            <HeadAction>
              <button
                className="primary with-icon"
                type="button"
                disabled={busy || !doc?.total || !title.trim()}
                onClick={() => setSending(true)}
              >
                <Send aria-hidden="true" />
                {p.send}
              </button>
            </HeadAction>
          )}
          <button
            className="ghost with-icon"
            type="button"
            disabled={busy || !doc?.total}
            onClick={() => void download("pdf")}
          >
            <FileDown aria-hidden="true" />
            {p.pdf}
          </button>
          <button
            className="ghost with-icon"
            type="button"
            disabled={busy || !doc?.total}
            onClick={() => void download("xlsx")}
          >
            <FileSpreadsheet aria-hidden="true" />
            {p.excel}
          </button>
          {canSave && (
            <button
              className="ghost with-icon"
              type="button"
              disabled={busy || !title.trim()}
              onClick={() => void save(false)}
            >
              <Save aria-hidden="true" />
              {p.saveList}
            </button>
          )}
          {template && (
            <button
              className="ghost"
              type="button"
              disabled={busy || !title.trim()}
              onClick={() => void save(true)}
            >
              {p.saveAsNew}
            </button>
          )}
        </div>
        <NoteLine note={notice ? { ok: true, text: notice } : null} />
        {error && <ErrorLine text={error} />}
        {lost && <ErrorLine text={lost} onRetry={retry} />}
        {!doc && !lost && <p className="muted">{p.loading}</p>}
        {doc && (
          <>
            <p className="muted num price-summary">
              {[
                ...previewFacts(doc),
                ...(doc.industries.length ? [p.forIndustries(doc.industries)] : []),
              ].join(DOT)}
            </p>
            {doc.total === 0 &&
              (doc.hidden > 0 ? (
                <Empty title={p.emptyNoPrice} hint={p.emptyNoPriceHint(doc.hidden)} />
              ) : (
                <Empty title={p.empty} hint={p.emptyHint} />
              ))}
            {doc.total > 0 && (
              <div
                className="rows price-rows"
                role="table"
                aria-label={title}
                style={{ "--price-columns": kinds.length } as CSSProperties}
              >
                <div className="rows-head" role="row">
                  <span role="columnheader">{t.products.columns.name}</span>
                  {kinds.map((kind) => (
                    <span role="columnheader" key={kind.id}>
                      {kind.name}
                    </span>
                  ))}
                  <span role="columnheader">
                    <span className="only-heard">{p.remove}</span>
                  </span>
                </div>
                {sections(doc.items, spec.sort).map((part) => (
                  <div role="rowgroup" key={part.name || "all"}>
                    {part.name && (
                      <div className="price-group" role="row">
                        <span role="cell">{part.name}</span>
                      </div>
                    )}
                    {part.rows.map((row) => (
                      <div className="row" role="row" key={row.id}>
                        <span className="cell-name" role="cell">
                          <b>{row.name}</b>
                          <small className="num">
                            {[row.code, row.pack, reasonText(row)].filter(Boolean).join(DOT)}
                          </small>
                        </span>
                        {kinds.map((kind, index) => (
                          <span
                            className="cell-price num"
                            role="cell"
                            data-title={kind.name}
                            key={kind.id}
                          >
                            {priceText(row.prices[index], kind)}
                          </span>
                        ))}
                        <span role="cell">
                          <button
                            className="icon-button"
                            type="button"
                            aria-label={p.remove}
                            title={p.remove}
                            onClick={() => setSpec((current) => removeProduct(current, row.id))}
                          >
                            <X aria-hidden="true" />
                          </button>
                        </span>
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            )}
            {spec.removed.length > 0 && (
              <p className="muted price-removed">
                {p.removed(spec.removed.length)}{" "}
                <button className="link" type="button" onClick={() => change({ removed: [] })}>
                  {p.restore}
                </button>
              </p>
            )}
          </>
        )}
      </section>
      {sending && doc && (
        <PriceSendWindow
          setup={setup}
          title={title}
          spec={body()}
          listId={props.listId}
          doc={doc}
          onIndustries={(industries) => change({ industries })}
          onType={(kind) => change({ price_types: [kind] })}
          onClose={(note) => {
            setSending(false);
            if (!note) return;
            setNotice(note);
            setSent({ title, spec, discount });
          }}
        />
      )}
    </div>
  );
}

// Вкладка «Шаблоны»: сохранённые сборки прайса.
function Templates(props: {
  setup: PriceSetup;
  templates: PriceTemplate[];
  onOpen: (id: number) => void;
  onArchived: () => void;
}) {
  const [fault, setFault] = useState<Fault>(null);
  const [busy, setBusy] = useState(false);
  async function archive({ id, title }: PriceTemplate) {
    if (!(await askFirst(p.listArchiveAsk(title)))) return;
    setBusy(true);
    setFault(null);
    try {
      await postJson(`${API}/lists/${id}/archive`);
      props.onArchived();
    } catch (problem) {
      setFault({ at: String(id), text: problemText(problem) });
    }
    setBusy(false);
  }
  // Шаблоны с одним именем не различались: индустрии говорят, для кого собран прайс.
  const names = (row: PriceTemplate) => {
    const { industries } = specFrom(row.spec, props.setup);
    return props.setup.industries
      .filter((item) => industries.includes(item.id))
      .map((item) => item.name);
  };
  if (props.templates.length === 0) return <Empty title={p.listsEmpty} hint={p.listsHint} />;
  return (
    <>
      <ul className="file-list">
        {props.templates.map((row) => (
          <li key={row.id} className="file-row price-list-row">
            <span className="file-main">
              <b>{row.title}</b>
              {names(row).length > 0 && <small>{p.forIndustries(names(row))}</small>}
              <small className="num">
                {p.author(row.created_by, formatDate(row.updated_at))}
                {row.mine ? `\u00a0· ${p.mine}` : ""}
              </small>
            </span>
            <span className="price-list-actions">
              <button className="ghost" type="button" onClick={() => props.onOpen(row.id)}>
                {p.open}
              </button>
              {(row.mine || props.setup.can_edit) && (
                <button
                  className="ghost"
                  type="button"
                  disabled={busy}
                  onClick={() => void archive(row)}
                >
                  {p.archive}
                </button>
              )}
            </span>
            <FaultLine fault={fault} at={String(row.id)} />
          </li>
        ))}
      </ul>
    </>
  );
}

// Раздел «Прайс» (S34, D-069): сборка под индустрию, шаблоны, история, индустрии.
export default function Prices({ me }: { me: Me }) {
  const [tab, setTab] = useStartView<Tab>("build");
  const goView = useContext(GoView);
  const [setup, setSetup] = useState<PriceSetup | null>(null);
  const [templates, setTemplates] = useState<PriceTemplate[]>([]);
  // Несохранённая сборка: человек ушёл в другой раздел и вернулся к ней, а не к пустому прайсу.
  const hold = `prices.build:${me.id}`;
  const [listId, setListId] = useState<number | null>(
    () => keptWork<PriceDraft>(hold)?.listId ?? null,
  );
  const [last, setLast] = useState<PriceDraft | null>(null);
  // Сборка начинается заново, когда человек выбирает шаблон. Сохранение её не сбрасывает.
  const [loadKey, setLoadKey] = useState(0);
  const [error, setError] = useState("");
  const [round, setRound] = useState(0);

  // Сборка с начала или прошлая сборка (draft). Та, что на экране, если её правили, ждёт под шаблоном.
  function start(id: number | null, draft?: PriceDraft) {
    const kept = keptWork<PriceDraft>(hold);
    const from = templates.find((row) => row.id === kept?.listId) ?? null;
    const lost = kept && setup && isTouched(kept, freshDraft(setup, from)) ? kept : null;
    setLast(lost ?? (draft ? null : last));
    keepWork(hold, draft, Boolean(draft));
    setListId(id);
    setLoadKey((value) => value + 1);
  }

  useEffect(() => {
    let active = true;
    Promise.all([getJson<PriceSetup>(`${API}/setup`), getJson<PriceTemplate[]>(`${API}/lists`)])
      .then(([data, rows]) => {
        if (!active) return;
        setSetup(data);
        setTemplates(rows);
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [round]);

  const tabs: Tab[] = [
    "build",
    "lists",
    ...(setup?.can_history ? ["history" as Tab] : []),
    "industries",
    "cards",
  ];
  const pick = useCallback((key: string) => setTab(key as Tab), [setTab]);
  // «Историю» разрешает сервер: до его ответа список представлений неполный.
  useViews(setup || error ? tabs.map((key) => ({ key, label: p.tabs[key] })) : null, tab, pick);
  return (
    <>
      {/* «Индустрии» и «Экономика клиента» объясняют себя сами: вторая подсказка там лишняя. */}
      <SectionHead hint={tab === "cards" || tab === "industries" ? undefined : pricesHint(setup)} />
      {(tab === "build" || tab === "lists") && <OnecLate what="prices" />}
      {error && <ErrorLine text={error} onRetry={() => setRound((value) => value + 1)} />}
      {!setup && !error && <p className="muted loading">{t.loading}</p>}
      {/* Нет цен мешает только сборке: у остальных представлений своё «пока нет» (T62). */}
      {setup && setup.price_types.length === 0 && tab === "build" && (
        <Empty title={p.noTypes} hint={p.noTypesHint} />
      )}
      {setup && setup.price_types.length > 0 && tab === "build" && (
        <Builder
          key={loadKey}
          setup={setup}
          templates={templates}
          listId={templates.some((row) => row.id === listId) ? listId : null}
          hold={hold}
          last={last}
          onLast={() => last && start(last.listId, last)}
          onList={start}
          onStale={() => setRound((value) => value + 1)}
          onSaved={(row) => {
            setTemplates((rows) =>
              [...rows.filter((item) => item.id !== row.id), row].sort((a, b) =>
                a.title.localeCompare(b.title, "ru"),
              ),
            );
            setListId(row.id);
          }}
        />
      )}
      {setup && tab === "lists" && (
        <Templates
          setup={setup}
          templates={templates}
          onOpen={(id) => {
            start(id);
            goView("build");
          }}
          onArchived={() => {
            start(null);
            setRound((value) => value + 1);
          }}
        />
      )}
      {setup && tab === "history" && <PriceHistory me={me} />}
      {setup && tab === "cards" && <PriceCards setup={setup} />}
      {setup && tab === "industries" && (
        <PriceIndustries
          setup={setup}
          onChanged={(data) => setSetup(data)}
          onReload={() => setRound((value) => value + 1)}
        />
      )}
    </>
  );
}
