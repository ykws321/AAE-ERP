import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Plus, Search, X } from "lucide-react";
import { askFirst } from "../ask";
import { getJson, postJson } from "../api";
import type { Me } from "../api";
import { DOT, cleanNumber, formatPack, momentFact } from "../format";
import {
  afterMove,
  freshText,
  problemText,
  useAgain,
  usePulse,
  useSearch,
  useSize,
  PICK,
} from "../hooks";
import { useViews, useStartView } from "../nav";
import { t } from "../strings";
import { windowSaved } from "../typed";
import type { Product, ProductPage, SamplePage, SampleRequest } from "../types";
import {
  Empty,
  ErrorLine,
  FaultLine,
  ListMore,
  Modal,
  NoteLine,
  Reading,
  SearchNote,
  SectionHead,
  TextField,
  SearchCut,
} from "../ui";
import { ofView } from "../viewPage";
import type { OfView } from "../viewPage";
import type { Fault, Note } from "../ui";
import ClientName from "./ClientName";
import { nameText } from "../dialogName";

const API = "/api/v1/samples";
const s = t.samples;
const VIEWS = ["requested", "issued", "done", "cancelled"] as const;
type View = (typeof VIEWS)[number];
// Виды, где заявка ждёт человека: число цветное.
const WAITING = ["requested", "issued"];

// Карточка заявки в списке: клиент, номер, состояние, товары. Цен нет.
// В окне сделки клиент один и тот же: карточка называет только заявку.
export function SampleCard(props: { row: SampleRequest; onOpen: () => void; inDeal?: boolean }) {
  const { row } = props;
  return (
    <button className="deal-card order-card" type="button" onClick={props.onOpen}>
      <span className="order-card-top">
        {props.inDeal ? (
          <b className="num">{s.title(row.id)}</b>
        ) : (
          <b>{nameText(row.client.name)}</b>
        )}
        {!props.inDeal && <span className="num">{s.short(row.id)}</span>}
      </span>
      <span className="badge">{s.status[row.status]}</span>
      <small>
        {row.lines
          .map((line) => `${line.name}\u00a0—\u00a0${formatPack(line.quantity, line.unit)}`)
          .join("; ")}
      </small>
      <small>
        {[row.owner, momentFact(s.issuedAt, row.issued_at) || momentFact(s.created, row.created_at)]
          .filter(Boolean)
          .join(DOT)}
      </small>
    </button>
  );
}

// Окно заявки: товары, заметки, отзыв клиента. Кнопки — по правам сотрудника.
export function SampleWindow(props: {
  me: Me;
  sampleId: number;
  // Склад не видит раздел «Образцы»: окно склада получает заявку из своей очереди
  // и выдаёт образцы по своему адресу /api/v1/stock/samples/{id}/issue.
  sample?: SampleRequest;
  issuePath?: string;
  onClose: (changed: boolean) => void;
}) {
  const can = (action: string) => props.me.actions.includes(action);
  const [item, setItem] = useState<SampleRequest | null>(props.sample ?? null);
  // Отменённую заявку технолог не дополняет: без заметки части «Заметка технолога» нет.
  const writesTech = can("samples.tech") && item?.status !== "cancelled";
  const [tech, setTech] = useState(props.sample?.tech_note ?? "");
  const [result, setResult] = useState("");
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [fault, setFault] = useState<Fault>(null);
  const [again, retry] = useAgain(setError);
  const [note, setNote] = useState<Note>(null);
  const [changed, setChanged] = useState(false);

  useEffect(() => {
    if (props.sample) return;
    let active = true;
    getJson<SampleRequest>(`${API}/${props.sampleId}`)
      .then((data) => {
        if (!active) return;
        setItem(data);
        setTech(data.tech_note);
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [props.sampleId, props.sample, again]);

  async function run(at: string, path: string, body: object, done: string, form?: Element) {
    setBusy(true);
    setFault(null);
    setNote(null);
    try {
      const next = await postJson<SampleRequest>(path, body);
      setItem(next);
      // Итог и выдача не стирают набранную заметку технолога (D-210).
      if (at === "tech") setTech(next.tech_note);
      if (form) windowSaved(form);
      setChanged(true);
      setNote({ ok: true, text: done });
    } catch (problem) {
      const fresh = await afterMove(problem, () =>
        getJson<SampleRequest>(`${API}/${props.sampleId}`),
      );
      if (fresh) {
        setItem(fresh);
        setTech(fresh.tech_note);
        setChanged(true);
        setNote({ ok: false, text: freshText(problem) });
      } else setFault({ at, text: problemText(problem) });
    } finally {
      setBusy(false);
    }
  }

  function saveResult(event: FormEvent) {
    event.preventDefault();
    if (!result) {
      setNote(null);
      setFault({ at: "result", text: t.errors.bad_result });
      return;
    }
    void run("result", `${API}/${props.sampleId}/answer`, { result, note: answer }, t.saved);
  }

  return (
    <Modal title={s.title(props.sampleId)} onClose={() => props.onClose(changed)} wide>
      {!item && <Reading error={error} onRetry={retry} />}
      {item && (
        <>
          <section className="card-part">
            <p className="card-line">
              <b>
                <ClientName id={item.client.id} name={item.client.name} />
              </b>
              <span className="badge">{s.status[item.status]}</span>
            </p>
            <ul className="sample-lines">
              {item.lines.map((line) => (
                <li key={line.product_id}>
                  <span>{line.name}</span>
                  <b className="num">{formatPack(line.quantity, line.unit)}</b>
                </li>
              ))}
            </ul>
            {item.note && (
              <p className="lines">
                {s.note}: {item.note}
              </p>
            )}
            <p className="muted num">
              {[
                `${s.owner}: ${item.owner}`,
                momentFact(s.created, item.created_at),
                momentFact(s.issuedAt, item.issued_at),
                momentFact(s.doneAt, item.done_at),
              ]
                .filter(Boolean)
                .join(DOT)}
            </p>
          </section>
          {/* Перед шагом: под полосой кнопок у края окна строку не видно (T62, круг 74). */}
          <NoteLine note={note} />
          {props.issuePath && item.status === "requested" && (
            <>
              <FaultLine fault={fault} at="issue" />
              <div className="actions">
                <button
                  className="primary"
                  type="button"
                  disabled={busy}
                  onClick={async () => {
                    if (!(await askFirst(s.issueAsk(nameText(item.client.name))))) return;
                    void run("issue", props.issuePath ?? "", {}, s.status.issued);
                  }}
                >
                  {s.issue}
                </button>
              </div>
            </>
          )}
          {item.status === "done" && (
            <section className="card-part">
              <h3>{s.result}</h3>
              <p>
                <b>{s.results[item.result]}</b>
              </p>
              {item.result_note && <p className="lines">{item.result_note}</p>}
            </section>
          )}
          {!props.issuePath && (item.tech_note || writesTech) && (
            <section className="card-part">
              <h3>{s.techNote}</h3>
              {writesTech ? (
                <form
                  className="form"
                  onSubmit={(event) => {
                    event.preventDefault();
                    const path = `${API}/${item.id}/tech-note`;
                    void run("tech", path, { note: tech }, t.saved, event.currentTarget);
                  }}
                >
                  <label className="field">
                    {s.techHint}
                    <textarea rows={3} value={tech} onChange={(e) => setTech(e.target.value)} />
                  </label>
                  <FaultLine fault={fault} at="tech" />
                  <div className="actions">
                    <button className="ghost" type="submit" disabled={busy}>
                      {s.saveTech}
                    </button>
                  </div>
                </form>
              ) : (
                <p className="lines">{item.tech_note}</p>
              )}
            </section>
          )}
          {!props.issuePath && item.status === "issued" && can("samples.result") && (
            <section className="card-part step">
              <form className="form" onSubmit={saveResult}>
                <fieldset className="checks">
                  <legend>{s.result}</legend>
                  {Object.entries(s.results).map(([key, label]) => (
                    <label key={key}>
                      <input
                        type="radio"
                        name="sample-result"
                        value={key}
                        checked={result === key}
                        onChange={() => setResult(key)}
                      />
                      {label}
                    </label>
                  ))}
                </fieldset>
                <TextField label={s.resultNote} value={answer} onChange={setAnswer} />
                <FaultLine fault={fault} at="result" />
                <div className="actions">
                  <button className="primary" type="submit" disabled={busy}>
                    {s.saveResult}
                  </button>
                </div>
              </form>
            </section>
          )}
          {!props.issuePath && item.status === "requested" && can("samples.request") && (
            <>
              <FaultLine fault={fault} at="cancel" />
              <div className="actions">
                <button
                  className="ghost danger"
                  type="button"
                  disabled={busy}
                  onClick={async () => {
                    if (await askFirst(s.cancelAsk)) {
                      void run("cancel", `${API}/${item.id}/cancel`, {}, s.status.cancelled);
                    }
                  }}
                >
                  {s.cancel}
                </button>
              </div>
            </>
          )}
        </>
      )}
    </Modal>
  );
}

type Line = { product: Product; quantity: string };

// Новая заявка на образцы из сделки: товары, количество, заметка для склада.
export function SampleForm(props: { dealId: number; onClose: (changed: boolean) => void }) {
  const [lines, setLines] = useState<Line[]>([]);
  const [text, setText] = useState("");
  const search = useSearch<Product>(text, (q) =>
    getJson<ProductPage>("/api/v1/products", { q, limit: PICK.few }).then((page) => page.items),
  );
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function send(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await postJson(API, {
        deal_id: props.dealId,
        note,
        lines: lines.map((line) => ({
          product_id: line.product.id,
          quantity: cleanNumber(line.quantity),
        })),
      });
      props.onClose(true);
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  const picked = new Set(lines.map((line) => line.product.id));
  const offer = search.rows.filter((row) => !picked.has(row.id));
  return (
    <Modal title={s.newTitle} onClose={() => props.onClose(false)} wide sticky>
      <form className="form" onSubmit={send}>
        <b>{s.goods}</b>
        {lines.length > 0 && (
          <ul className="sample-lines">
            {lines.map((line, index) => (
              <li key={line.product.id}>
                <span>{line.product.name}</span>
                <input
                  className="num sample-qty"
                  inputMode="decimal"
                  aria-label={`${s.quantity}: ${line.product.name}`}
                  value={line.quantity}
                  onChange={(event) =>
                    setLines(
                      lines.map((row, at) =>
                        at === index ? { ...row, quantity: event.target.value } : row,
                      ),
                    )
                  }
                />
                <span className="muted">{line.product.unit}</span>
                <button
                  className="icon-button"
                  type="button"
                  aria-label={`${s.remove}: ${line.product.name}`}
                  title={s.remove}
                  onClick={() => setLines(lines.filter((_, at) => at !== index))}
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
            placeholder={s.findProduct}
            aria-label={s.findProduct}
            onChange={(event) => setText(event.target.value)}
          />
        </label>
        <SearchNote search={search} none={t.lookup.noProduct} left={offer.length} />
        {offer.length > 0 && (
          <div className="product-picks">
            {offer.map((row) => (
              <button
                key={row.id}
                type="button"
                className="ghost with-icon"
                onClick={() => {
                  setLines([...lines, { product: row, quantity: "1" }]);
                  setText("");
                }}
              >
                <Plus aria-hidden="true" />
                {row.name}
              </button>
            ))}
          </div>
        )}
        <SearchCut search={search} limit={PICK.few} />
        <TextField label={s.note} value={note} onChange={setNote} />
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary" type="submit" disabled={busy || lines.length === 0}>
            {s.send}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// Раздел «Образцы»: заявки по состоянию. Технолог видит все заявки, менеджер — свои.
export default function Samples({ me }: { me: Me }) {
  const [view, setView] = useStartView<View>("requested");
  const [data, setData] = useState<OfView<SamplePage> | null>(null);
  const shown = ofView(data, view);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const [turn, setTurn] = useState(0);
  usePulse(() => setTurn((value) => value + 1));
  const ask = useRef(0);

  useViews(
    VIEWS.map((key) => ({
      key,
      label: s.views[key],
      count: data ? data.counts[key] : null,
      alarm: WAITING.includes(key),
    })),
    view,
    (key) => setView(key as View),
  );

  const [size, more] = useSize(view);
  const load = useCallback(() => getJson<SamplePage>(API, { view, limit: size }), [view, size]);

  // Ответ старого запроса не перекрывает новый: номер запроса растёт.
  useEffect(() => {
    const mine = ++ask.current;
    load()
      .then((page) => {
        if (mine !== ask.current) return;
        setData({ ...page, view });
        setError("");
      })
      .catch((problem) => mine === ask.current && setError(problemText(problem)));
  }, [load, turn, view]);

  return (
    <>
      <SectionHead hint={s.hints[view]} />
      {error && <ErrorLine text={error} onRetry={() => setTurn((value) => value + 1)} />}
      {!shown && !error && <p className="muted loading">{t.loading}</p>}
      {shown && shown.items.length === 0 && <Empty title={s.empty[view]} />}
      {shown && shown.items.length > 0 && (
        <div className="order-attention">
          {shown.items.map((row) => (
            <SampleCard key={row.id} row={row} onOpen={() => setOpen(row.id)} />
          ))}
        </div>
      )}
      {shown && (
        <ListMore shown={shown.items.length} total={shown.total} size={size} onMore={more} />
      )}
      {open !== null && (
        <SampleWindow
          key={open}
          me={me}
          sampleId={open}
          onClose={(changed) => {
            setOpen(null);
            if (changed) setTurn((value) => value + 1);
          }}
        />
      )}
    </>
  );
}

// Часть окна сделки: заявки на образцы этой сделки и кнопка «Заказать образцы».
export function DealSamples(props: {
  me: Me;
  dealId: number;
  turn: number;
  open: boolean;
  // Заявка и отзыв меняют этап и задачи сделки: окно сделки читает себя заново (T62, круг 73).
  onChanged: () => void;
}) {
  const [rows, setRows] = useState<SampleRequest[] | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [form, setForm] = useState(false);
  const [view, setView] = useState<number | null>(null);

  useEffect(() => {
    let active = true;
    getJson<SamplePage>(API, { deal_id: props.dealId })
      .then((page) => active && setRows(page.items))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [props.dealId, props.turn, again]);

  return (
    <section className="card-part">
      <h3>{s.inDeal}</h3>
      {(error || !rows) && <Reading error={error} onRetry={retry} />}
      {rows && rows.length === 0 && <p className="muted">{s.noRequests}</p>}
      {rows && rows.length > 0 && (
        <div className="order-attention">
          {rows.map((row) => (
            <SampleCard key={row.id} row={row} inDeal onOpen={() => setView(row.id)} />
          ))}
        </div>
      )}
      {props.open && props.me.actions.includes("samples.request") && (
        <div className="deal-ends">
          <button className="link with-icon" type="button" onClick={() => setForm(true)}>
            <Plus aria-hidden="true" />
            {s.ask}
          </button>
        </div>
      )}
      {form && (
        <SampleForm
          dealId={props.dealId}
          onClose={(changed) => {
            setForm(false);
            if (changed) props.onChanged();
          }}
        />
      )}
      {view !== null && (
        <SampleWindow
          key={view}
          me={props.me}
          sampleId={view}
          onClose={(changed) => {
            setView(null);
            if (changed) props.onChanged();
          }}
        />
      )}
    </section>
  );
}
