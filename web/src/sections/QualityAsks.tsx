import { useCallback, useEffect, useRef, useState } from "react";
import { Ban, Upload } from "lucide-react";
import { getJson, postJson, upload } from "../api";
import { DOT, formatMoment } from "../format";
import { filesMoved, problemText, useAgain, usePulse } from "../hooks";
import { FILE_TYPES } from "../library";
import { t } from "../strings";
import type { LibraryFile, WantedPaper } from "../types";
import { Empty, ErrorLine, FaultLine, LongText, Modal, Reading } from "../ui";
import type { Fault } from "../ui";

const API = "/api/v1/library/wanted";
const a = t.library.asks;

// «Ждут клиенты» (D-310): менеджер просит документ о качестве из заказа, а отвечает тот, кто ведёт
// базу: загружает файл или пишет, почему документа не будет.
export default function QualityAsks(props: {
  // Документ загружен: осталось внести его срок.
  onGiven: (file: LibraryFile) => void;
}) {
  const [rows, setRows] = useState<WantedPaper[] | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [busy, setBusy] = useState(false);
  const [fault, setFault] = useState<Fault>(null);
  const [refusing, setRefusing] = useState<WantedPaper | null>(null);
  const target = useRef(0);
  const picker = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let active = true;
    getJson<WantedPaper[]>(API)
      .then((found) => {
        if (!active) return;
        setRows(found);
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [again]);
  // Менеджер просит документ из заказа: просьба встаёт в очередь без повторного входа.
  usePulse(retry);
  const moved = useCallback(() => {
    retry();
    filesMoved();
  }, [retry]);

  async function give(productId: number, file: File) {
    setBusy(true);
    setFault(null);
    try {
      props.onGiven(await upload<LibraryFile>(`${API}/${productId}/file`, file));
      moved();
    } catch (problem) {
      setFault({ at: String(productId), text: problemText(problem) });
    } finally {
      setBusy(false);
    }
  }

  if (!rows) return <Reading error={error} onRetry={retry} />;
  if (rows.length === 0) return <Empty title={a.empty} hint={a.emptyHint} />;
  return (
    <>
      {error && <ErrorLine text={error} onRetry={retry} />}
      <ul className="quality-asks">
        {rows.map((row) => (
          <li key={row.product.id}>
            <span>
              <b>{row.product.name}</b>
              <small className="num">{row.code}</small>
              {row.asks.map((ask) => (
                <small className="num" key={ask.order_id}>
                  {[t.orders.title(ask.order_id), ask.asked_by, formatMoment(ask.asked_at)]
                    .filter(Boolean)
                    .join(DOT)}
                </small>
              ))}
            </span>
            <span className="quality-asks-steps">
              <button
                className="ghost compact with-icon"
                type="button"
                disabled={busy}
                onClick={() => {
                  target.current = row.product.id;
                  picker.current?.click();
                }}
              >
                <Upload aria-hidden="true" />
                {a.give}
              </button>
              <button
                className="ghost compact with-icon"
                type="button"
                disabled={busy}
                onClick={() => setRefusing(row)}
              >
                <Ban aria-hidden="true" />
                {a.refuse}
              </button>
            </span>
            <FaultLine fault={fault} at={String(row.product.id)} />
          </li>
        ))}
      </ul>
      <input
        ref={picker}
        type="file"
        hidden
        accept={FILE_TYPES}
        onChange={(event) => {
          const [file] = event.target.files ?? [];
          if (file) void give(target.current, file);
          event.target.value = "";
        }}
      />
      {refusing && (
        <RefuseWindow
          row={refusing}
          onClose={() => setRefusing(null)}
          onDone={() => {
            setRefusing(null);
            moved();
          }}
        />
      )}
    </>
  );
}

function RefuseWindow(props: { row: WantedPaper; onClose: () => void; onDone: () => void }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function save() {
    setBusy(true);
    setError("");
    try {
      await postJson(`${API}/${props.row.product.id}/refuse`, { note });
      props.onDone();
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }
  return (
    <Modal title={a.refuse} onClose={props.onClose}>
      <form
        className="form"
        onSubmit={(event) => {
          event.preventDefault();
          void save();
        }}
      >
        <p>
          <b>{props.row.product.name}</b>
        </p>
        <label className="field">
          <span>{a.reason}</span>
          <LongText
            rows={3}
            limit={300}
            value={note}
            onChange={(event) => setNote(event.target.value)}
          />
          <small>{a.reasonHint}</small>
        </label>
        {error && <ErrorLine text={error} acted />}
        <div className="actions">
          <button className="ghost" type="button" onClick={props.onClose}>
            {t.library.cancel}
          </button>
          <button className="primary" type="submit" disabled={busy || !note.trim()}>
            {a.tell}
          </button>
        </div>
      </form>
    </Modal>
  );
}
