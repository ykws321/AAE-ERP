import { useEffect, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { Plus, Search, X } from "lucide-react";
import { askFirst } from "../ask";
import { getJson, postJson } from "../api";
import { DOT, formatCount, formatMoment, says } from "../format";
import { problemText, useAgain } from "../hooks";
import { toggleId } from "../messages";
import { t } from "../strings";
import { same } from "../typed";
import { offerUndo } from "../undo";
import type { PriceHint, PriceHints, PriceIndustry, PriceProduct, PriceSetup } from "../types";
import { ErrorLine, FaultLine, HeadAction, LongText, Modal, Reading, TextField } from "../ui";
import type { Fault } from "../ui";
import PriceProductPicker from "./PriceProductPicker";

const API = "/api/v1/prices";
const p = t.prices;

// Рубрика или товар, которых в прайсе больше нет.
function GoneMark() {
  return <span className="badge status-refused">{p.goneMark}</span>;
}

// Список товаров по номерам: «товары вручную» и «товары убраны». Поиск добавляет товар.
function ProductList(props: {
  label: string;
  ids: number[];
  names: Record<number, string>;
  gone?: number[];
  onChange: (ids: number[]) => void;
  onName: (product: PriceProduct) => void;
}) {
  return (
    <fieldset className="price-part">
      <legend>{props.label}</legend>
      {props.ids.length > 0 && (
        <ul className="chips">
          {props.ids.map((id) => (
            <li key={id}>
              {props.names[id] ?? `№\u00a0${id}`}
              {props.gone?.includes(id) && <GoneMark />}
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
      <PriceProductPicker
        label={props.label}
        onPick={(product) => {
          props.onName(product);
          if (!props.ids.includes(product.id)) props.onChange([...props.ids, product.id]);
        }}
      />
    </fieldset>
  );
}

function goneText(row: PriceIndustry): string {
  const [groups, products] = [row.gone_groups.length, row.gone_products.length];
  return groups + products > 0 ? p.industryGone(groups, products) : "";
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
  const lists = { groups, related, products, excluded };
  const [opened] = useState(lists);
  const [names, setNames] = useState<Record<number, string>>(props.setup.names);
  const [filter, setFilter] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // Рубрики больше нет в 1С: строка остаётся, пока человек её не снимет и не сохранит.
  const gone = (start?.gone_groups ?? []).map((group) => ({ name: group, count: 0 }));
  const lost = start ? goneText(start) : "";

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const path = start ? `${API}/industries/${start.id}` : `${API}/industries`;
      const body = { name, keywords, ...lists };
      props.onClose(await postJson<PriceSetup>(path, body, start?.updated_at));
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  async function archive() {
    if (!start || !(await askFirst(p.industryArchiveAsk(start.name)))) return;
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
      unsaved={!same(lists, opened)}
      onClose={() => props.onClose(null)}
    >
      <form className="form card-form price-industry" onSubmit={save}>
        <TextField label={p.industryName} value={name} onChange={setName} required />
        <label className="field">
          {p.keywords}
          <LongText
            rows={3}
            limit={2000}
            value={keywords}
            onChange={(event) => setKeywords(event.target.value)}
          />
        </label>
        <p className="form-hint">{p.keywordsHint}</p>
        {lost && (
          <p className="notice-warn">
            {lost}. {p.industryGoneHint}
          </p>
        )}
        <fieldset className="price-part">
          <legend>{p.groups}</legend>
          <label className="search">
            <Search aria-hidden="true" />
            <input
              type="search"
              value={filter}
              placeholder={p.groupSearch}
              aria-label={p.groupSearch}
              onChange={(event) => setFilter(event.target.value)}
            />
          </label>
          <ul className="price-group-list">
            {[...gone, ...props.setup.groups]
              .filter((group) => says(group.name, filter))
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
                    {group.count > 0 ? (
                      <small className="num">{formatCount(group.count)}</small>
                    ) : (
                      <GoneMark />
                    )}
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
          gone={start?.gone_products}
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

// Карточка подсказки: человек снимает лишние индустрии и решает.
function HintCard(props: {
  hint: PriceHint;
  industries: PriceIndustry[];
  refused: ReactNode;
  onDecide: (accept: boolean, industries: number[]) => void;
}) {
  const [chosen, setChosen] = useState<number[]>(props.hint.industries);
  return (
    <li className="price-hint">
      <div>
        <b>{props.hint.group}</b>
        <small className="num">
          {[p.hintCount(props.hint.count), props.hint.why].filter(Boolean).join(DOT)}
        </small>
      </div>
      <div className="price-pills">
        {props.industries.map((industry) => (
          <button
            key={industry.id}
            type="button"
            className="price-chip"
            aria-pressed={chosen.includes(industry.id)}
            onClick={() => setChosen((current) => toggleId(current, industry.id))}
          >
            {industry.name}
          </button>
        ))}
      </div>
      {props.refused}
      <div className="actions">
        <button className="ghost" type="button" onClick={() => props.onDecide(false, [])}>
          {p.decline}
        </button>
        <button
          className="primary"
          type="button"
          disabled={chosen.length === 0}
          onClick={() => props.onDecide(true, chosen)}
        >
          {p.accept}
        </button>
      </div>
    </li>
  );
}

// Подсказка ИИ по рубрикам 1С. Пока подбор идёт, блок спрашивает состояние каждые 5 секунд.
function Hints(props: { setup: PriceSetup; onChanged: () => void }) {
  const [view, setView] = useState<PriceHints | null>(null);
  const [fault, setFault] = useState<Fault>(null);
  // Чтение идёт по таймеру: своя ошибка уходит с первым ответом, ошибка кнопки остаётся.
  const [lost, setLost] = useState("");
  const [again, retry] = useAgain(setLost);

  useEffect(() => {
    let active = true;
    const load = () =>
      getJson<PriceHints>(`${API}/hints`)
        .then((data) => {
          if (!active) return;
          setView(data);
          setLost("");
        })
        .catch((problem) => active && setLost(problemText(problem)));
    void load();
    const timer = window.setInterval(() => void load(), 5000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [again]);

  // at — чья строка покажет отказ: рубрика 1С или кнопка подбора. Имя рубрики бывает любым.
  async function act(path: string, body: { group?: string; accept?: boolean } = {}) {
    try {
      setView(await postJson<PriceHints>(`${API}/hints/${path}`, body));
      setFault(null);
      if (path === "decide") props.onChanged();
      if (path === "decide" && !body.accept && body.group) {
        const { group } = body;
        const back = () => postJson(`${API}/hints/reopen`, { group });
        offerUndo(t.undo.hint(group), back, retry);
      }
    } catch (problem) {
      setFault({ at: `${path}/${body.group ?? ""}`, text: problemText(problem) });
    }
  }

  return (
    <section className="console-block price-hints">
      <h2>{p.hints}</h2>
      <p className="muted">{p.hintsHint}</p>
      <div className="toolbar">
        <button
          className="ghost"
          type="button"
          disabled={!view || view.running}
          onClick={() => void act("run")}
        >
          {p.hintsRun}
        </button>
        {view?.running && <span className="muted">{p.hintsRunning}</span>}
        {view && !view.running && view.finished_at && !view.error && (
          <span className="muted num">
            {p.hintsDone(formatMoment(view.finished_at), view.made)}
          </span>
        )}
      </div>
      {view && !view.running && view.error && (
        <ErrorLine text={p.hintsFailed(t.errors[view.error] ?? view.error)} />
      )}
      <FaultLine fault={fault} at="run/" />
      {(lost || !view) && <Reading error={lost} onRetry={retry} />}
      {view && !view.running && view.items.length === 0 && view.finished_at && !view.error && (
        <p className="muted">{p.hintsEmpty}</p>
      )}
      {view && view.items.length > 0 && (
        <ul className="price-hint-list">
          {view.items.map((hint) => (
            <HintCard
              key={hint.group}
              hint={hint}
              industries={props.setup.industries}
              refused={<FaultLine fault={fault} at={`decide/${hint.group}`} />}
              onDecide={(accept, industries) => {
                const body = { group: hint.group, accept, industries };
                void act("decide", body);
              }}
            />
          ))}
        </ul>
      )}
    </section>
  );
}

// Вкладка «Индустрии»: какие товары подходят какой индустрии и какие индустрии смежные.
export default function PriceIndustries(props: {
  setup: PriceSetup;
  onChanged: (setup: PriceSetup) => void;
  onReload: () => void;
}) {
  const [open, setOpen] = useState<PriceIndustry | "new" | null>(null);
  const names = Object.fromEntries(props.setup.industries.map((row) => [row.id, row.name]));
  const words = (row: PriceIndustry) =>
    row.keywords.split(",").filter((word) => word.trim()).length;

  return (
    <>
      <p className="form-hint">{props.setup.can_edit ? p.draftNote : p.readOnly}</p>
      {props.setup.can_edit && (
        <HeadAction>
          <button className="primary with-icon" type="button" onClick={() => setOpen("new")}>
            <Plus aria-hidden="true" />
            {p.industryNew}
          </button>
        </HeadAction>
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
                    .join(DOT)}
                </small>
                {goneText(row) && <small className="industry-gone">{goneText(row)}</small>}
              </span>
              <span className="file-side num">
                <small>{p.industryCount(row.count)}</small>
              </span>
            </button>
          </li>
        ))}
      </ul>
      {props.setup.can_edit && <Hints setup={props.setup} onChanged={props.onReload} />}
      {open && (
        <IndustryEditor
          setup={props.setup}
          industry={open === "new" ? null : open}
          onClose={(setup) => {
            setOpen(null);
            if (setup) props.onChanged(setup);
            else props.onReload();
          }}
        />
      )}
    </>
  );
}
