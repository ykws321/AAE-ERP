import { useEffect, useState } from "react";
import type { CSSProperties } from "react";
import { FileDown, FileSpreadsheet, Plus, Save, Search, Send, X } from "lucide-react";
import { getJson, postFile, postJson } from "../api";
import type { Me } from "../api";
import { formatDate } from "../format";
import { problemText, useDebounced } from "../hooks";
import {
  addProduct,
  discountValue,
  emptySpec,
  priceText,
  reasonText,
  removeProduct,
  saveFile,
  sections,
  specFrom,
  toggleColumn,
  toggleType,
  PRICE_COLUMNS,
} from "../prices";
import { t } from "../strings";
import { toggleId } from "../messages";
import type { PricePreview, PriceProduct, PriceSetup, PriceSpec, PriceTemplate } from "../types";
import { Empty, ErrorLine } from "../ui";
import PriceSendWindow from "./PriceSendWindow";
import PriceHistory from "./PriceHistory";
import PriceIndustries from "./PriceIndustries";

const API = "/api/v1/prices";
const p = t.prices;
type Tab = "build" | "lists" | "history" | "industries";

// Поиск товара для кнопки «Добавить товар».
function ProductPicker(props: { onPick: (product: PriceProduct) => void }) {
  const [text, setText] = useState("");
  const query = useDebounced(text.trim());
  const [found, setFound] = useState<PriceProduct[]>([]);

  useEffect(() => {
    if (query.length < 2) return;
    let active = true;
    getJson<PriceProduct[]>(`${API}/products`, { q: query })
      .then((rows) => active && setFound(rows))
      .catch(() => active && setFound([]));
    return () => {
      active = false;
    };
  }, [query]);

  return (
    <div className="price-picker">
      <label className="search">
        <Search aria-hidden="true" />
        <input
          type="search"
          value={text}
          placeholder={p.productSearch}
          aria-label={p.addProduct}
          onChange={(event) => setText(event.target.value)}
        />
      </label>
      {query.length >= 2 && found.length > 0 && (
        <ul className="price-found">
          {found.map((product) => (
            <li key={product.id}>
              <button
                type="button"
                onClick={() => {
                  props.onPick(product);
                  setText("");
                  setFound([]);
                }}
              >
                <Plus aria-hidden="true" />
                <span>
                  <b>{product.name}</b>
                  <small className="num">
                    {[product.code, product.group].filter(Boolean).join(" · ")}
                  </small>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// Рубрики 1С: список с поиском. Ничего не выбрано — все рубрики.
function GroupPicker(props: {
  groups: PriceSetup["groups"];
  chosen: string[];
  onChange: (groups: string[]) => void;
}) {
  const [text, setText] = useState("");
  const needle = text.trim().toLowerCase();
  const shown = props.groups.filter((group) => group.name.toLowerCase().includes(needle));
  return (
    <details className="price-groups">
      <summary>{props.chosen.length ? p.groupsChosen(props.chosen.length) : p.allGroups}</summary>
      <input
        type="search"
        value={text}
        placeholder={p.groupSearch}
        aria-label={p.groupSearch}
        onChange={(event) => setText(event.target.value)}
      />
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
              <small className="num">{group.count}</small>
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
  onList: (id: number | null) => void;
  onSaved: (row: PriceTemplate) => void;
}) {
  const { setup } = props;
  const template = props.templates.find((row) => row.id === props.listId) ?? null;
  const [spec, setSpec] = useState<PriceSpec>(() =>
    template ? specFrom(template.spec, setup) : emptySpec(setup),
  );
  const [title, setTitle] = useState(template?.title ?? p.defaultTitle);
  const [discount, setDiscount] = useState(spec.discount === "0" ? "" : spec.discount);
  const [doc, setDoc] = useState<PricePreview | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [sending, setSending] = useState(false);
  const [short, setShort] = useState(true);
  const wanted = useDebounced(JSON.stringify({ ...spec, discount: discountValue(discount) }), 250);

  useEffect(() => {
    let active = true;
    const query = props.listId ? `?list_id=${props.listId}` : "";
    postJson<PricePreview>(`${API}/preview${query}`, JSON.parse(wanted) as PriceSpec)
      .then((data) => {
        if (!active) return;
        setDoc(data);
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [wanted, props.listId]);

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
      const path = template && !asNew ? `${API}/lists/${template.id}` : `${API}/lists`;
      const row = await postJson<PriceTemplate>(path, { title, spec: body() });
      props.onSaved(row);
      setNotice(p.saved);
      setError("");
    } catch (problem) {
      setError(problemText(problem));
    }
    setBusy(false);
  }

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
                <small className="num">{industry.count}</small>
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
            <textarea
              rows={2}
              maxLength={500}
              value={spec.note}
              placeholder={p.notePlaceholder}
              onChange={(event) => change({ note: event.target.value })}
            />
          </label>
          <fieldset className="price-part">
            <legend>{p.addProduct}</legend>
            <ProductPicker
              onPick={(product) => setSpec((current) => addProduct(current, product.id))}
            />
          </fieldset>
        </div>
      </form>

      <section className="price-sheet" aria-busy={!doc}>
        <div className="price-actions">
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
          {setup.can_send && (
            <button
              className="primary with-icon"
              type="button"
              disabled={busy || !doc?.total || !title.trim()}
              onClick={() => setSending(true)}
            >
              <Send aria-hidden="true" />
              {p.send}
            </button>
          )}
        </div>
        {notice && (
          <p className="ok-line" role="status">
            {notice}
          </p>
        )}
        {error && <ErrorLine text={error} />}
        {!doc && !error && <p className="muted">{p.loading}</p>}
        {doc && (
          <>
            <p className="muted num price-summary">
              {[
                p.summary(doc.total, doc.hidden),
                doc.price_date ? p.priceDate(formatDate(doc.price_date)) : "",
                doc.industries.length ? p.forIndustries(doc.industries) : "",
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
            {doc.total === 0 && <Empty title={p.empty} hint={p.emptyHint} />}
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
                  <span role="columnheader" aria-label={p.remove} />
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
                            {[row.code, row.pack, reasonText(row)].filter(Boolean).join(" · ")}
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
          priceDate={doc.price_date}
          onIndustries={(industries) => change({ industries })}
          onClose={(sent) => {
            setSending(false);
            if (sent) setNotice(sent);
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
  const [error, setError] = useState("");
  async function archive(id: number) {
    try {
      await postJson(`${API}/lists/${id}/archive`);
      props.onArchived();
    } catch (problem) {
      setError(problemText(problem));
    }
  }
  if (props.templates.length === 0) return <Empty title={p.listsEmpty} hint={p.listsHint} />;
  return (
    <>
      {error && <ErrorLine text={error} />}
      <ul className="file-list">
        {props.templates.map((row) => (
          <li key={row.id} className="file-row price-list-row">
            <span className="file-main">
              <b>{row.title}</b>
              <small className="num">
                {p.author(row.created_by, formatDate(row.updated_at))}
                {row.mine ? ` · ${p.mine}` : ""}
              </small>
            </span>
            <span className="price-list-actions">
              <button className="ghost" type="button" onClick={() => props.onOpen(row.id)}>
                {p.open}
              </button>
              {(row.mine || props.setup.can_edit) && (
                <button className="ghost" type="button" onClick={() => void archive(row.id)}>
                  {p.archive}
                </button>
              )}
            </span>
          </li>
        ))}
      </ul>
    </>
  );
}

// Раздел «Прайс» (S34, D-069): сборка под индустрию, шаблоны, история, индустрии.
export default function Prices({ me }: { me: Me }) {
  const [tab, setTab] = useState<Tab>("build");
  const [setup, setSetup] = useState<PriceSetup | null>(null);
  const [templates, setTemplates] = useState<PriceTemplate[]>([]);
  const [listId, setListId] = useState<number | null>(null);
  // Сборка начинается заново, когда человек выбирает шаблон. Сохранение её не сбрасывает.
  const [loadKey, setLoadKey] = useState(0);
  const [error, setError] = useState("");
  const [round, setRound] = useState(0);

  function openList(id: number | null) {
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
  ];
  return (
    <>
      <div className="section-head">
        <h1>{t.menu.prices}</h1>
        <span className="switch price-tabs" role="group" aria-label={t.menu.prices}>
          {tabs.map((key) => (
            <button key={key} type="button" aria-pressed={tab === key} onClick={() => setTab(key)}>
              {p.tabs[key]}
            </button>
          ))}
        </span>
      </div>
      <p className="muted">{p.hint}</p>
      {error && <ErrorLine text={error} onRetry={() => setRound((value) => value + 1)} />}
      {!setup && !error && <p className="muted">{t.loading}</p>}
      {setup && setup.price_types.length === 0 && <Empty title={p.noTypes} hint={p.noTypesHint} />}
      {setup && setup.price_types.length > 0 && tab === "build" && (
        <Builder
          key={loadKey}
          setup={setup}
          templates={templates}
          listId={listId}
          onList={openList}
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
            openList(id);
            setTab("build");
          }}
          onArchived={() => {
            openList(null);
            setRound((value) => value + 1);
          }}
        />
      )}
      {setup && tab === "history" && <PriceHistory me={me} />}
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
