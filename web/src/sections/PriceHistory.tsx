import { Download, FileSpreadsheet, FileText } from "lucide-react";
import { getJson } from "../api";
import type { Me } from "../api";
import { DOT, formatMoment } from "../format";
import { useList, usePulse } from "../hooks";
import { fileLook } from "../links";
import { useKept } from "../place";
import { stateBadge } from "../prices";
import { t } from "../strings";
import type { PriceHistory as Page, PriceSending } from "../types";
import { Empty, ErrorLine } from "../ui";
import ClientName from "./ClientName";

const API = "/api/v1/prices";
const p = t.prices;

// Вкладка «История»: кому, кто, когда и какой прайс отправил. Файл — тот, что получил клиент.
export default function PriceHistory({ me }: { me: Me }) {
  const [mine, setMine] = useKept("sendings.mine", me.role === "manager");
  const list = useList<PriceSending, Page>(
    (offset) => getJson<Page>(`${API}/history`, { mine: mine ? "true" : undefined, offset }),
    String(mine),
  );
  // «В очереди» сменяется на «отправлен» или «ошибка» без повторного входа (T62, круг 102).
  usePulse(list.reload);
  const total = list.data?.total ?? 0;

  return (
    <>
      <div className="toolbar">
        <label className="check">
          <input
            type="checkbox"
            checked={mine}
            onChange={(event) => setMine(event.target.checked)}
          />
          <span>{p.mineOnly}</span>
        </label>
        {list.data && <span className="count num">{p.historyCount(total)}</span>}
      </div>
      {list.error && <ErrorLine text={list.error} onRetry={list.reload} />}
      {list.data && total === 0 && <Empty title={mine ? p.historyMineEmpty : p.historyEmpty} />}
      {list.items.length > 0 && (
        <ul className="file-list" aria-busy={list.busy}>
          {list.items.map((row) => {
            const Icon = row.format === "xlsx" ? FileSpreadsheet : FileText;
            return (
              <li key={row.id} className="file-row price-sent">
                <Icon aria-hidden="true" />
                <span className="file-main">
                  <b>
                    <ClientName id={row.client_id} name={row.client_name} />
                  </b>
                  <small>
                    {[
                      row.title,
                      p.historyLine(row.rows, row.format, row.sent_by),
                      Number(row.discount) > 0 ? p.withDiscount(row.discount) : "",
                    ]
                      .filter(Boolean)
                      .join(DOT)}
                  </small>
                </span>
                <span className="file-side num">
                  <span className={`badge ${stateBadge(row.state)}`}>
                    {t.priceStates[row.state] ?? row.state}
                  </span>
                  <small>{formatMoment(row.sent_at)}</small>
                </span>
                <a
                  className="icon-button"
                  {...fileLook(`${API}/history/${row.id}/file`, `.${row.format}`)}
                  aria-label={row.format === "pdf" ? p.openSent : p.download}
                  title={row.format === "pdf" ? p.openSent : p.download}
                >
                  {row.format === "pdf" ? (
                    <FileText aria-hidden="true" />
                  ) : (
                    <Download aria-hidden="true" />
                  )}
                </a>
              </li>
            );
          })}
        </ul>
      )}
      {list.items.length < total && (
        <button className="ghost more" type="button" disabled={list.busy} onClick={list.more}>
          {list.busy ? t.loading : t.more}
        </button>
      )}
      {!list.data && !list.error && <p className="muted loading">{t.loading}</p>}
    </>
  );
}
