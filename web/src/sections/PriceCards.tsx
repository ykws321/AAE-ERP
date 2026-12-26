import { askFirst } from "../ask";
import { DOT, formatQty } from "../format";
import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Plus, X } from "lucide-react";
import { getJson, postJson } from "../api";
import { problemText } from "../hooks";
import {
  addLine,
  cardBody,
  cardDraft,
  cardFigures,
  emptyDraft,
  perItem,
  smallQty,
} from "../pricecards";
import { inTenge } from "../prices";
import { formatMetric } from "../reports";
import { t } from "../strings";
import type { CardDraft, PriceCard, PriceCards as Cards, PriceSetup } from "../types";
import {
  Empty,
  ErrorLine,
  ForeignTypes,
  GoneProduct,
  HeadAction,
  KeptOption,
  Modal,
  MoneyInput,
  PageHint,
  TextField,
  Tiles,
} from "../ui";
import PriceProductPicker from "./PriceProductPicker";

const API = "/api/v1/prices/cards";
const c = t.priceCards;

function NumberField(props: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  required?: boolean;
  hint?: string;
}) {
  return (
    <label className="field">
      {props.label}
      <input
        inputMode="decimal"
        autoComplete="off"
        required={props.required}
        value={props.value}
        onChange={(event) => props.onChange(event.target.value)}
      />
      {props.hint && <small className="form-hint">{props.hint}</small>}
    </label>
  );
}

function CardEditor(props: {
  setup: PriceSetup;
  card: PriceCard | null;
  onClose: (view: Cards | null) => void;
}) {
  const start = props.card;
  const [draft, setDraft] = useState<CardDraft>(() => (start ? cardDraft(start) : emptyDraft()));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const change = (next: Partial<CardDraft>) => setDraft((current) => ({ ...current, ...next }));
  const industries = props.setup.industries;
  const kinds = props.setup.price_types.filter(inTenge); // себестоимость — в тенге (D-353)
  const lost = new Set(start?.lines.filter((line) => line.gone).map((line) => line.product_id));

  async function send(path: string, body: object, seen?: string) {
    setBusy(true);
    try {
      props.onClose(await postJson<Cards>(path, body, seen));
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  function save(event: FormEvent) {
    event.preventDefault();
    void send(start ? `${API}/${start.id}` : API, cardBody(draft), start?.updated_at);
  }

  return (
    <Modal title={start ? c.edit : c.add} wide sticky onClose={() => props.onClose(null)}>
      <form className="form card-form price-card-form" onSubmit={save}>
        <TextField
          label={c.name}
          value={draft.name}
          onChange={(name) => change({ name })}
          required
        />
        <div className="price-card-grid">
          <label className="field">
            {c.industry}
            <select
              value={draft.industry_id ?? ""}
              onChange={(event) =>
                change({ industry_id: event.target.value ? Number(event.target.value) : null })
              }
            >
              <option value="">{c.noIndustry}</option>
              <KeptOption value={draft.industry_id} among={industries} name={start?.industry} />
              {industries.map((industry) => (
                <option key={industry.id} value={industry.id}>
                  {industry.name}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            {c.priceType}
            <select
              value={draft.price_type_id ?? ""}
              onChange={(event) =>
                change({ price_type_id: event.target.value ? Number(event.target.value) : null })
              }
            >
              <option value="">{c.firstType}</option>
              <KeptOption value={draft.price_type_id} among={kinds} name={start?.price_type} />
              {kinds.map((kind) => (
                <option key={kind.id} value={kind.id}>
                  {kind.name}
                </option>
              ))}
            </select>
            <ForeignTypes rows={props.setup.foreign_types} />
          </label>
          <label className="field">
            {c.salePrice}
            <MoneyInput
              required
              value={draft.sale_price}
              onChange={(sale_price) => change({ sale_price })}
            />
          </label>
          <NumberField
            label={c.perDay}
            value={draft.units_per_day}
            onChange={(units_per_day) => change({ units_per_day })}
            required
          />
          <NumberField
            label={c.otherShare}
            value={draft.other_share}
            onChange={(other_share) => change({ other_share })}
            hint={c.otherHint}
          />
        </div>
        <fieldset className="price-part">
          <legend>{c.products}</legend>
          <div className="price-card-grid">
            <label className="field">
              {c.batch}
              <input
                type="number"
                required
                min={1}
                max={100000}
                value={draft.batch}
                onChange={(event) => change({ batch: event.target.value })}
              />
              <small className="form-hint">{c.batchHint}</small>
            </label>
            <NumberField
              label={c.extraCost}
              value={draft.extra_cost}
              onChange={(extra_cost) => change({ extra_cost })}
            />
          </div>
          {draft.lines.length === 0 && <p className="muted">{c.noLines}</p>}
          <ul className="price-card-lines">
            {draft.lines.map((line) => (
              <li key={line.product_id}>
                <span className="price-card-name">
                  {line.name || `№\u00a0${line.product_id}`}
                  {lost.has(line.product_id) && <GoneProduct />}
                  {line.was && <small className="late-line">{c.was(line.was)}</small>}
                  {perItem(line, draft.batch) && (
                    <small className="muted num">{c.perItem(perItem(line, draft.batch))}</small>
                  )}
                </span>
                <input
                  inputMode="decimal"
                  autoComplete="off"
                  required
                  aria-label={c.qty(line.name, line.unit)}
                  value={line.qty}
                  onChange={(event) =>
                    change({
                      lines: draft.lines.map((item) =>
                        item.product_id === line.product_id
                          ? { ...item, qty: event.target.value, was: undefined }
                          : item,
                      ),
                    })
                  }
                />
                <small className="muted">{line.unit}</small>
                <button
                  type="button"
                  className="icon-button"
                  aria-label={c.remove}
                  title={c.remove}
                  onClick={() =>
                    change({
                      lines: draft.lines.filter((item) => item.product_id !== line.product_id),
                    })
                  }
                >
                  <X aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
          <PriceProductPicker
            label={c.addProduct}
            onPick={(product) => setDraft((current) => addLine(current, product))}
          />
        </fieldset>
        {error && <ErrorLine text={error} />}
        <div className="actions">
          {start && (
            <button
              className="ghost"
              type="button"
              disabled={busy}
              onClick={async () => {
                if (await askFirst(c.archiveAsk(start.name))) {
                  void send(`${API}/${start.id}/archive`, {});
                }
              }}
            >
              {c.archive}
            </button>
          )}
          <button
            className="primary"
            type="submit"
            disabled={busy || !draft.name.trim() || draft.lines.length === 0}
          >
            {t.save}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function CardBlock(props: { card: PriceCard; canEdit: boolean; onEdit: () => void }) {
  const card = props.card;
  const cols = c.columns;
  const meta = [
    card.industry || c.noIndustry,
    card.industry ? c.clients(card.clients) : "",
    c.perDayText(formatMetric("qty", card.units_per_day)),
    (card.batch ?? 1) > 1 ? c.batchText(card.batch ?? 1) : "",
    formatMetric("money", card.sale_price),
    card.price_type ? c.priceTypeText(card.price_type) : "",
  ].filter(Boolean);
  const moved = card.lines.filter((line) => line.unit_now).length;
  const costs = [
    Number(card.other_share) > 0
      ? c.otherText(
          formatMetric("money", card.unit_other),
          formatMetric("percent", card.other_share),
        )
      : "",
    Number(card.extra_cost) > 0
      ? c.extraText(formatMetric("money", card.unit_extra ?? card.extra_cost))
      : "",
  ].filter(Boolean);
  return (
    <li className="price-card">
      <div className="price-card-head">
        <div>
          <h2>{card.name}</h2>
          <small className="muted">{meta.join(DOT)}</small>
          {/* Цена минус себестоимость не равна марже: в ней ещё прочие расходы (T62, круг 76). */}
          {costs.length > 0 && <p className="form-hint">{costs.join(" ")}</p>}
        </div>
        {props.canEdit && (
          <button className="ghost" type="button" onClick={props.onEdit}>
            {c.change}
          </button>
        )}
      </div>
      {card.missing > moved && <p className="notice-warn">{c.missing(card.missing - moved)}</p>}
      {moved > 0 && <p className="notice-warn">{c.moved(moved)}</p>}
      <Tiles>
        {cardFigures(card).map((figure) => (
          <div className="stat-tile" key={figure.key}>
            <span>{c.figures[figure.key]}</span>
            <b className="num">{formatMetric(figure.kind, figure.value)}</b>
          </div>
        ))}
      </Tiles>
      <div className="report-table-wrap">
        <table className="report-table card-lines">
          <thead>
            <tr>
              <th>{cols.product}</th>
              <th className="num">{cols.qty}</th>
              <th className="num">{cols.price}</th>
              <th className="num">{cols.cost}</th>
              <th className="num">{cols.monthQty}</th>
              <th className="num">{cols.monthSum}</th>
            </tr>
          </thead>
          <tbody>
            {card.lines.map((line) => (
              <tr key={line.product_id}>
                <td>{line.name || `№\u00a0${line.product_id}`}</td>
                <td className="num" data-label={cols.qty}>
                  {smallQty(line.unit_qty ?? line.qty, line.unit)}
                </td>
                <td className="num" data-label={cols.price}>
                  {line.unit_now
                    ? c.unitNow(line.unit_now)
                    : line.price === null
                      ? c.noPrice
                      : formatMetric("money", line.price)}
                </td>
                <td className="num" data-label={cols.cost}>
                  {formatMetric("money", line.cost)}
                </td>
                <td className="num" data-label={cols.monthQty}>
                  {formatQty(line.month_qty, line.unit)}
                </td>
                <td className="num" data-label={cols.monthSum}>
                  {formatMetric("money", line.month_sum)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </li>
  );
}

// Вкладка «Экономика клиента»: техкарты изделий клиента и закуп у нас в месяц.
export default function PriceCards(props: { setup: PriceSetup }) {
  const [view, setView] = useState<Cards | null>(null);
  const [error, setError] = useState("");
  const [round, setRound] = useState(0);
  const [open, setOpen] = useState<PriceCard | "new" | null>(null);

  useEffect(() => {
    let active = true;
    getJson<Cards>(API)
      .then((data) => {
        if (!active) return;
        setView(data);
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [round]);

  const segment = view?.items.some((card) => card.industry_id !== null);
  return (
    <>
      <PageHint text={view && !view.can_edit ? [c.hint, c.readOnly] : c.hint} />
      {view?.can_edit && (
        <HeadAction>
          <button className="primary with-icon" type="button" onClick={() => setOpen("new")}>
            <Plus aria-hidden="true" />
            {c.add}
          </button>
        </HeadAction>
      )}
      {error && <ErrorLine text={error} onRetry={() => setRound((value) => value + 1)} />}
      {!view && !error && <p className="muted loading">{t.loading}</p>}
      {view && view.items.length === 0 && (
        <Empty title={c.empty} hint={view.can_edit ? c.emptyHint : undefined} />
      )}
      {view && view.items.length > 0 && (
        <ul className="price-cards">
          {view.items.map((card) => (
            <CardBlock
              key={card.id}
              card={card}
              canEdit={view.can_edit}
              onEdit={() => setOpen(card)}
            />
          ))}
        </ul>
      )}
      {segment && <p className="form-hint">{c.segmentNote}</p>}
      {open && (
        <CardEditor
          setup={props.setup}
          card={open === "new" ? null : open}
          onClose={(data) => {
            setOpen(null);
            if (data) setView(data);
            else setRound((value) => value + 1);
          }}
        />
      )}
    </>
  );
}
