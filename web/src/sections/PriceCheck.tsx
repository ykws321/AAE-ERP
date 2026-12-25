import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Search as SearchIcon, Upload } from "lucide-react";
import { getJson, postJson, upload } from "../api";
import { says } from "../find";
import { DOT, formatMoney, formatStamp } from "../format";
import { pickProducts, problemText, useAgain, usePhone, useSearch, PICK } from "../hooks";
import { useKept } from "../place";
import { countText, priceText } from "../pricecheck";
import { formatMetric } from "../reports";
import { t } from "../strings";
import type { CheckProduct, CheckRow, PriceCheck as Check, ProductRef } from "../types";
import {
  Empty,
  ErrorLine,
  FaultLine,
  HeadAction,
  PageHint,
  Reading,
  SearchNote,
  Tiles,
  SearchCut,
} from "../ui";
import type { Fault } from "../ui";
import { offerUndo } from "../undo";

const API = "/api/v1/products/price-check";
const c = t.priceCheck;
const STATUSES = ["question", "auto", "linked", "absent"] as const;
// Число строк каждого состояния стоит в самом отборе: 4 плитки повторяли его.
const COUNTS = ["rows", "no_price", "two_prices", "packs_from_price", "pack_share"] as const;
// Остальные счётчики видны, когда больше 0: плитка с нулём отодвигала вопросы за край экрана.
const ALWAYS: readonly string[] = ["rows"];

function ProductLine({ product }: { product: CheckProduct }) {
  const parts = [c.code(product.code)];
  if (product.pack) {
    parts.push(c.pack(product.pack) + (product.pack_from_price ? ` (${c.fromPrice})` : ""));
  }
  for (const price of product.prices) parts.push(`${price.type}: ${formatMoney(price.value)} ₸`);
  return (
    <div className="check-product">
      <b>{product.name}</b>
      <small className="muted">{parts.join(DOT)}</small>
    </div>
  );
}

// Поиск товара 1С для строки прайса: по названию, коду или артикулу.
function Search(props: { onPick: (id: number) => void; busy: boolean }) {
  const [text, setText] = useState("");
  const search = useSearch<ProductRef>(text, pickProducts);
  return (
    <div className="check-search">
      <label className="search">
        <SearchIcon aria-hidden="true" />
        <input
          type="search"
          placeholder={c.search}
          aria-label={c.search}
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
      </label>
      <SearchNote search={search} none={t.lookup.noProduct} />
      {search.rows.map((item) => (
        <div className="check-pick" key={item.id}>
          <span>
            {item.name} <small className="muted">{c.code(item.code)}</small>
          </span>
          <button
            type="button"
            className="ghost compact"
            disabled={props.busy}
            onClick={() => props.onPick(item.id)}
          >
            {c.match}
          </button>
        </div>
      ))}
      <SearchCut search={search} limit={PICK.few} />
    </div>
  );
}

function RowCard(props: {
  row: CheckRow;
  busy: boolean;
  refused: ReactNode;
  onDecide: (row: CheckRow, productId: number | null) => void;
}) {
  const { row } = props;
  const [change, setChange] = useState(false);
  const open = row.status === "question" || change;
  return (
    <li className="check-row">
      <div className="check-head">
        <div>
          {row.group && <small className="muted">{row.group}</small>}
          <b>{row.name}</b>
          <small className="muted">
            {[priceText(row), row.pack && c.pack(row.pack)].filter(Boolean).join(DOT)}
          </small>
        </div>
        <span className={`badge check-${row.status}`}>{c.status[row.status]}</span>
      </div>
      {row.product && <ProductLine product={row.product} />}
      {open && (
        <>
          <p className="muted">{row.candidates.length ? c.candidates : c.noCandidates}</p>
          {row.candidates.map((product) => (
            <div className="check-pick" key={product.id}>
              <ProductLine product={product} />
              <button
                type="button"
                className="ghost compact"
                disabled={props.busy}
                onClick={() => props.onDecide(row, product.id)}
              >
                {c.match}
              </button>
            </div>
          ))}
          <Search busy={props.busy} onPick={(id) => props.onDecide(row, id)} />
        </>
      )}
      <div className="bonus-actions">
        {row.status !== "absent" && (
          <button
            type="button"
            className="ghost compact"
            disabled={props.busy}
            onClick={() => props.onDecide(row, null)}
          >
            {c.absent}
          </button>
        )}
        {!open && (
          <button type="button" className="ghost compact" onClick={() => setChange(true)}>
            {c.change}
          </button>
        )}
      </div>
      {props.refused}
    </li>
  );
}

// Сверка товаров с прайсом Excel (T16, D-106): строки прайса и их товары 1С.
export default function PriceCheck({ onChanged }: { onChanged: () => void }) {
  const phone = usePhone();
  const [data, setData] = useState<Check | null>(null);
  const [status, setStatus] = useKept<string>("check.status", "question");
  const [text, setText] = useKept("check.text", "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [fault, setFault] = useState<Fault>(null);
  const input = useRef<HTMLInputElement>(null);

  const [turn, setTurn] = useState(0);

  // Новый ответ — после загрузки файла, решения по строке или смены фильтра.
  useEffect(() => {
    let active = true;
    getJson<Check>(API, status ? { status } : {})
      .then((next) => {
        if (!active) return;
        setData(next);
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [status, turn, again]);

  async function send(file: File) {
    setBusy(true);
    setFault(null);
    try {
      await upload<Check>(API, file);
      setTurn((value) => value + 1);
      onChanged();
    } catch (problem) {
      setFault({ at: "file", text: problemText(problem) });
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }

  async function decide(row: CheckRow, productId: number | null) {
    setBusy(true);
    setFault(null);
    const fresh = () => {
      setTurn((value) => value + 1);
      onChanged();
    };
    // Строка уходит из вопросов: «Вернуть» отдаёт прежний ответ человека или то, что нашла CRM.
    const human = row.status === "linked" || row.status === "absent";
    const back = () =>
      human
        ? postJson(`${API}/${row.id}`, { product_id: row.product?.id ?? null })
        : postJson(`${API}/${row.id}/reopen`);
    try {
      await postJson(`${API}/${row.id}`, { product_id: productId });
      const told = productId === null ? t.undo.priceAbsent : t.undo.priceLinked;
      offerUndo(told(row.name), back, fresh);
      fresh();
    } catch (problem) {
      setFault({ at: String(row.id), text: problemText(problem) });
    } finally {
      setBusy(false);
    }
  }

  const counts = data?.counts ?? {};
  // Строк в прайсе 176: нужную ищут по названию или рубрике, все они уже на экране.
  const rows = (data?.rows ?? []).filter((row) => says(`${row.group} ${row.name}`, text));
  const shown = COUNTS.filter((key) => ALWAYS.includes(key) || (counts[key] ?? 0) > 0);
  const value = (key: (typeof COUNTS)[number]) =>
    key === "pack_share" ? formatMetric("percent", String(counts[key])) : countText(counts[key]);

  return (
    <>
      <PageHint text={c.hint} />
      <div className="bonus-actions">
        <input
          ref={input}
          type="file"
          accept=".xlsx"
          hidden
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (file) void send(file);
          }}
        />
        <HeadAction>
          <button
            type="button"
            className="primary compact"
            disabled={busy}
            onClick={() => input.current?.click()}
          >
            <Upload aria-hidden="true" />
            {busy ? c.loading : c.load}
          </button>
        </HeadAction>
        {/* Выбирать строки не из чего, пока прайс не загружен. */}
        {data?.sheet && (
          <label className="search">
            <SearchIcon aria-hidden="true" />
            <input
              type="search"
              placeholder={c.find}
              aria-label={c.find}
              value={text}
              onChange={(event) => setText(event.target.value)}
            />
          </label>
        )}
        {data?.sheet && (
          <label className="field check-filter">
            <span>{c.filter}</span>
            <select value={status} onChange={(event) => setStatus(event.target.value)}>
              <option value="">{c.all}</option>
              {STATUSES.map((item) => (
                <option key={item} value={item}>
                  {c.option(c.counts[item], data.counts[item] ?? 0)}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {data?.sheet && (
        <p className="muted">
          {c.file(
            data.sheet.file_name,
            data.sheet.uploaded_by,
            formatStamp(data.sheet.uploaded_at),
          )}
        </p>
      )}
      {!data && <Reading error={error} onRetry={retry} />}
      {data && !data.sheet && <Empty title={c.none} hint={c.noneHint} />}
      {/* Телефон: числа 1 строкой. 6 плиток занимали весь первый экран, вопросы были под ними. */}
      {data?.sheet && phone && (
        <p className="muted num">
          {shown.map((key) => `${c.counts[key]}:\u00a0${value(key)}`).join(DOT)}
        </p>
      )}
      {data?.sheet && !phone && (
        <Tiles>
          {shown.map((key) => (
            <div className="stat-tile" key={key}>
              <span>{c.counts[key]}</span>
              <b className="num">{value(key)}</b>
            </div>
          ))}
        </Tiles>
      )}
      {data && error && <ErrorLine text={error} onRetry={retry} />}
      <FaultLine fault={fault} at="file" />
      {data?.sheet && data.rows.length === 0 && <p className="muted">{c.empty}</p>}
      {data && data.rows.length > 0 && rows.length === 0 && <p className="muted">{c.notFound}</p>}
      {rows.length > 0 && (
        <ul className="check-rows" aria-busy={busy}>
          {rows.map((row) => (
            <RowCard
              key={row.id}
              row={row}
              busy={busy}
              refused={<FaultLine fault={fault} at={String(row.id)} />}
              onDecide={decide}
            />
          ))}
        </ul>
      )}
    </>
  );
}
