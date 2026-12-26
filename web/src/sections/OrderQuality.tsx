import { Fragment, useState } from "react";
import type { ReactNode } from "react";
import { FileText, Send } from "lucide-react";
import { MAX_FILES } from "../compose";
import { DOT, formatMoment } from "../format";
import { validLine } from "../library";
import { fileLook } from "../links";
import { t } from "../strings";
import type { Addressee, Order, QualityFile } from "../types";
import { LongText } from "../ui";
import RecipientField from "./RecipientField";

const q = t.orders.quality;

// Чей документ, до какого дня действует и ушёл ли клиенту. Красным — только истёкший срок.
function Facts({ file }: { file: QualityFile }) {
  const parts = [
    q.names(file.products),
    file.valid_until && (
      <span className={file.expired ? "late-line" : undefined}>{validLine(file)}</span>
    ),
    file.sent_at && q.sent(formatMoment(file.sent_at)),
  ].filter(Boolean);
  return (
    <small className="num">
      {parts.map((part, index) => (
        <Fragment key={index}>
          {index > 0 && DOT}
          {part}
        </Fragment>
      ))}
    </small>
  );
}

// Документы о качестве товаров заказа (D-310): какие есть, когда ушли клиенту, каких нет и что
// ответил технолог. Менеджер ходил за этим в «Документы» и искал по 1 товару.
export default function OrderQuality(props: {
  order: Pick<Order, "id" | "quality">;
  busy: boolean;
  // Заказ ведёт этот сотрудник: он шлёт документы и просит недостающие.
  canWork: boolean;
  onRun: (path: string, body?: object) => void;
  onSend: () => void;
  refused?: ReactNode;
}) {
  const { order, busy, canWork, onRun } = props;
  const seen = order.quality;
  if (!seen) return null;
  const of = (state: string) => seen.none.filter((row) => row.state === state);
  const [missing, waiting, refused] = [of(""), of("new"), of("refused")];
  const ask = (rows: { product_id: number }[]) =>
    onRun("/quality/ask", { product_ids: rows.map((row) => row.product_id) });
  return (
    <section className="card-part order-quality">
      <h3>{q.title}</h3>
      {seen.files.length > 0 && (
        <ul className="merges">
          {seen.files.map((file) => (
            <li key={file.id}>
              <span>
                <b>{file.title}</b>
                <Facts file={file} />
              </span>
              <a
                className="link"
                {...fileLook(`/api/v1/orders/${order.id}/quality-file/${file.id}`, ".pdf")}
              >
                {t.open}
              </a>
            </li>
          ))}
        </ul>
      )}
      {waiting.length > 0 && (
        <p className="quality-line">
          {q.waiting(
            q.names(waiting.map((row) => row.name)),
            formatMoment(waiting[0].asked_at ?? ""),
          )}{" "}
          {canWork && (
            <button
              className="link"
              type="button"
              disabled={busy}
              onClick={() => onRun("/quality/drop")}
            >
              {q.drop}
            </button>
          )}
        </p>
      )}
      {refused.map((row) => (
        <p className="quality-line" key={row.product_id}>
          {q.refused(row.name, row.note)}{" "}
          {canWork && (
            <button className="link" type="button" disabled={busy} onClick={() => ask([row])}>
              {q.again}
            </button>
          )}
        </p>
      ))}
      {missing.length > 0 && (
        <p className="quality-line muted">{q.missing(q.names(missing.map((r) => r.name)))}</p>
      )}
      {props.refused}
      {canWork && (missing.length > 0 || seen.files.some((file) => !file.expired)) && (
        <div className="quality-steps">
          {missing.length > 0 && (
            <button
              className="link with-icon"
              type="button"
              disabled={busy}
              onClick={() => ask(missing)}
            >
              <FileText aria-hidden="true" />
              {q.ask}
            </button>
          )}
          {seen.files.some((file) => !file.expired) && (
            <button className="link with-icon" type="button" onClick={props.onSend}>
              <Send aria-hidden="true" />
              {q.send}
            </button>
          )}
        </div>
      )}
    </section>
  );
}

// Отправка документов о качестве: какие, кому и с какими словами.
export function QualityForm(props: {
  order: Order;
  busy: boolean;
  failed: ReactNode;
  onSend: (body: object) => void;
}) {
  const files = (props.order.quality?.files ?? []).filter((file) => !file.expired);
  // Что клиент уже получил, второй раз само не уходит.
  const [picked, setPicked] = useState(() => {
    const fresh = files.filter((file) => !file.sent_at);
    return new Set((fresh.length > 0 ? fresh : files).slice(0, MAX_FILES).map((file) => file.id));
  });
  const [person, setPerson] = useState<Addressee>({ contact_id: null });
  const [note, setNote] = useState("");
  const toggle = (id: number) => {
    const next = new Set(picked);
    if (!next.delete(id)) next.add(id);
    setPicked(next);
  };
  return (
    <>
      <p className="muted">{t.orders.sendHint}</p>
      <RecipientField clientId={props.order.client_id} value={person} onChange={setPerson} />
      <fieldset className="checks price-list" aria-label={q.title}>
        {files.map((file) => (
          <label key={file.id}>
            <input
              type="checkbox"
              checked={picked.has(file.id)}
              disabled={!picked.has(file.id) && picked.size >= MAX_FILES}
              onChange={() => toggle(file.id)}
            />
            <span className="price-name">
              {file.title}
              <Facts file={file} />
            </span>
          </label>
        ))}
      </fieldset>
      {files.length > MAX_FILES && <p className="form-hint">{q.limit(MAX_FILES)}</p>}
      <label className="field">
        <span>{t.orders.sendCaption}</span>
        <LongText
          rows={3}
          limit={1000}
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
      </label>
      {props.failed}
      <div className="actions">
        <button
          className="primary compact"
          type="button"
          disabled={props.busy || picked.size === 0}
          onClick={() => props.onSend({ file_ids: [...picked], caption: note, ...person })}
        >
          <Send aria-hidden="true" />
          {q.send}
        </button>
      </div>
    </>
  );
}
