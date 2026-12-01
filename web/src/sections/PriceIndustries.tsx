import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Plus, Search, X } from "lucide-react";
import { getJson, postJson } from "../api";
import { problemText, useDebounced } from "../hooks";
import { toggleId } from "../messages";
import { t } from "../strings";
import type { PriceIndustry, PriceProduct, PriceSetup } from "../types";
import { ErrorLine, Modal, TextField } from "../ui";

const API = "/api/v1/prices";
const p = t.prices;

// Список товаров по номерам: «товары вручную» и «товары убраны». Поиск добавляет товар.
function ProductList(props: {
  label: string;
  ids: number[];
  names: Record<number, string>;
  onChange: (ids: number[]) => void;
  onName: (product: PriceProduct) => void;
}) {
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
    <fieldset className="price-part">
      <legend>{props.label}</legend>
      {props.ids.length > 0 && (
        <ul className="chips">
          {props.ids.map((id) => (
            <li key={id}>
              {props.names[id] ?? `№ ${id}`}
              <button
                type="button"
                aria-label={p.remove}
                title={p.remove}
                onClick={() => props.onChange(props.ids.filter((item) => item !== id))}
              >
                <X aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}
      <label className="search">
        <Search aria-hidden="true" />
        <input
          type="search"
          value={text}
          placeholder={p.productSearch}
          aria-label={props.label}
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
                  props.onName(product);
                  if (!props.ids.includes(product.id)) props.onChange([...props.ids, product.id]);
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
    </fieldset>
  );
}

function IndustryEditor(props: {
  setup: PriceSetup;
  industry: PriceIndustry | null;
  onClose: (setup: PriceSetup | null) => void;
}) {
  const start = props.industry;
  const [name, setName] = useState(start?.name ?? "");
  const [keywords, setKeywords] = useState(start?.keywords ?? "");
  const [groups, setGroups] = useState<string[]>(start?.groups ?? []);
  const [related, setRelated] = useState<number[]>(start?.related ?? []);
  const [products, setProducts] = useState<number[]>(start?.products ?? []);
  const [excluded, setExcluded] = useState<number[]>(start?.excluded ?? []);
  const [names, setNames] = useState<Record<number, string>>(props.setup.names);
  const [filter, setFilter] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const needle = filter.trim().toLowerCase();

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const path = start ? `${API}/industries/${start.id}` : `${API}/industries`;
      const body = { name, keywords, groups, related, products, excluded };
      props.onClose(await postJson<PriceSetup>(path, body));
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  async function archive() {
    if (!start) return;
    setBusy(true);
    try {
      props.onClose(await postJson<PriceSetup>(`${API}/industries/${start.id}/archive`));
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  function named(product: PriceProduct) {
    setNames((current) => ({ ...current, [product.id]: product.name }));
  }

  return (
    <Modal
      title={start ? p.industryEdit : p.industryNew}
      wide
      sticky
      onClose={() => props.onClose(null)}
    >
      <form className="form card-form price-industry" onSubmit={save}>
        <TextField label={p.industryName} value={name} onChange={setName} required />
        <label className="field">
          {p.keywords}
          <textarea
            rows={3}
            value={keywords}
            onChange={(event) => setKeywords(event.target.value)}
          />
        </label>
        <p className="form-hint">{p.keywordsHint}</p>
        <fieldset className="price-part">
          <legend>{p.groups}</legend>
          <input
            type="search"
            value={filter}
            placeholder={p.groupSearch}
            aria-label={p.groupSearch}
            onChange={(event) => setFilter(event.target.value)}
          />
          <ul className="price-group-list">
            {props.setup.groups
              .filter((group) => group.name.toLowerCase().includes(needle))
              .map((group) => (
                <li key={group.name}>
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={groups.includes(group.name)}
                      onChange={() =>
                        setGroups((current) =>
                          current.includes(group.name)
                            ? current.filter((item) => item !== group.name)
                            : [...current, group.name],
                        )
                      }
                    />
                    <span>{group.name || p.noGroup}</span>
                    <small className="num">{group.count}</small>
                  </label>
                </li>
              ))}
          </ul>
        </fieldset>
        <fieldset className="price-part">
          <legend>{p.related}</legend>
          <div className="price-pills">
            {props.setup.industries
              .filter((industry) => industry.id !== start?.id)
              .map((industry) => (
                <button
                  key={industry.id}
                  type="button"
                  className="price-chip"
                  aria-pressed={related.includes(industry.id)}
                  onClick={() => setRelated((current) => toggleId(current, industry.id))}
                >
                  {industry.name}
                </button>
              ))}
          </div>
        </fieldset>
        <ProductList
          label={p.industryProducts}
          ids={products}
          names={names}
          onName={named}
          onChange={setProducts}
        />
        <ProductList
          label={p.industryExcluded}
          ids={excluded}
          names={names}
          onName={named}
          onChange={setExcluded}
        />
        {error && <ErrorLine text={error} />}
        <div className="actions">
          {start && (
            <button className="ghost" type="button" disabled={busy} onClick={() => void archive()}>
              {p.archive}
            </button>
          )}
          <button className="primary" type="submit" disabled={busy || !name.trim()}>
            {t.save}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// Вкладка «Индустрии»: какие товары подходят какой индустрии и какие индустрии смежные.
export default function PriceIndustries(props: {
  setup: PriceSetup;
  onChanged: (setup: PriceSetup) => void;
}) {
  const [open, setOpen] = useState<PriceIndustry | "new" | null>(null);
  const names = Object.fromEntries(props.setup.industries.map((row) => [row.id, row.name]));
  const words = (row: PriceIndustry) =>
    row.keywords.split(",").filter((word) => word.trim()).length;

  return (
    <>
      <p className="form-hint">{props.setup.can_edit ? p.draftNote : p.readOnly}</p>
      {props.setup.can_edit && (
        <div className="toolbar">
          <button className="primary with-icon" type="button" onClick={() => setOpen("new")}>
            <Plus aria-hidden="true" />
            {p.industryNew}
          </button>
        </div>
      )}
      <ul className="file-list">
        {props.setup.industries.map((row) => (
          <li key={row.id}>
            <button
              type="button"
              className="file-row"
              disabled={!props.setup.can_edit}
              onClick={() => setOpen(row)}
            >
              <span className="file-main">
                <b>{row.name}</b>
                <small>
                  {[
                    p.industryRules(words(row), row.groups.length),
                    row.related
                      .map((id) => names[id])
                      .filter(Boolean)
                      .join(", "),
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              </span>
              <span className="file-side num">
                <small>{p.industryCount(row.count)}</small>
              </span>
            </button>
          </li>
        ))}
      </ul>
      {open && (
        <IndustryEditor
          setup={props.setup}
          industry={open === "new" ? null : open}
          onClose={(setup) => {
            setOpen(null);
            if (setup) props.onChanged(setup);
          }}
        />
      )}
    </>
  );
}
