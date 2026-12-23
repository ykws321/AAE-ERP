import { useEffect, useMemo, useState } from "react";
import { CloudOff } from "lucide-react";
import { browserStore as storage } from "../browser";
import { postJson } from "../api";
import {
  dismissRejected,
  dropOthers,
  flush,
  othersMarks,
  OUTBOX_EVENT,
  ownBox,
  readBox,
} from "../outbox";
import type { Box } from "../outbox";
import { errorText, t } from "../strings";

const API = "/api/v1/orders";
const s = t.stock.outbox;
// Повтор отправки, пока связи нет. Событие «online» браузера отправляет очередь сразу.
const RETRY_MS = 30_000;
const EMPTY: Box = { marks: [], rejected: [] };

// Строка состояния кладовщика (S64): отметки ждут связи, отправлены или не приняты.
export default function StockOutbox({ who }: { who: number }) {
  const store = useMemo(() => storage(), []);
  const [all, setBox] = useState<Box>(() => (store ? readBox(store) : EMPTY));
  const [sent, setSent] = useState(0);

  useEffect(() => {
    if (!store) return;
    const update = () => setBox(readBox(store));
    const send = () => {
      if (ownBox(readBox(store), who).marks.length === 0) return;
      void flush(store, who, (mark) =>
        postJson(`${API}/${mark.order}${mark.path}`, mark.body),
      ).then((result) => {
        if (result.sent > 0 && result.left === 0) setSent(result.sent);
      });
    };
    window.addEventListener(OUTBOX_EVENT, update);
    window.addEventListener("storage", update); // очередь изменила другая вкладка
    window.addEventListener("online", send);
    const timer = window.setInterval(send, RETRY_MS);
    send();
    return () => {
      window.removeEventListener(OUTBOX_EVENT, update);
      window.removeEventListener("storage", update);
      window.removeEventListener("online", send);
      window.clearInterval(timer);
    };
  }, [store, who]);

  const box = ownBox(all, who);
  const others = othersMarks(all, who);
  const total = box.marks.length + box.rejected.length + others.length + sent;
  if (!store || total === 0) return null;
  return (
    <div className="outbox" role="status">
      {box.marks.length > 0 && (
        <p className="outbox-wait">
          <CloudOff aria-hidden="true" />
          {s.pending(box.marks.length)}
        </p>
      )}
      {box.marks.length === 0 && sent > 0 && (
        <p className="outbox-sent">
          {s.sent(sent)}{" "}
          <button className="link" type="button" onClick={() => setSent(0)}>
            {s.dismiss}
          </button>
        </p>
      )}
      {others.length > 0 && (
        <p>
          {s.others(others.map((mark) => s.mark(mark.order, mark.label)).join("; "))}{" "}
          <button className="link" type="button" onClick={() => setBox(dropOthers(store, who))}>
            {s.dropOthers}
          </button>
        </p>
      )}
      {box.rejected.length > 0 && (
        <div className="outbox-rejected" role="alert">
          {box.rejected.map((item, index) => (
            <p key={`${item.order}-${index}`}>
              {s.rejected(item.order, item.label, errorText(item.code))}
            </p>
          ))}
          <button
            className="link"
            type="button"
            onClick={() => setBox(dismissRejected(store, who))}
          >
            {s.dismiss}
          </button>
        </div>
      )}
    </div>
  );
}
