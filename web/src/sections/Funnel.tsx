import { useEffect, useState } from "react";
import { SlidersHorizontal } from "lucide-react";
import { getJson } from "../api";
import type { Me } from "../api";
import { stageName, useDealsMeta } from "../deals";
import { formatMoment } from "../format";
import { problemText } from "../hooks";
import { t } from "../strings";
import type { Board, Deal } from "../types";
import { ErrorLine } from "../ui";
import DealWindow from "./DealWindow";
import FunnelSettings from "./FunnelSettings";

// Карточка сделки в списке этапа и в списках дня.
export function DealCard({
  deal,
  showOwner,
  onOpen,
}: {
  deal: Deal;
  showOwner: boolean;
  onOpen: () => void;
}) {
  return (
    <button className="deal-card" type="button" onClick={onOpen}>
      <b>{deal.client}</b>
      <small>
        {[deal.city, deal.title, showOwner ? deal.owner : ""].filter(Boolean).join(" · ")}
      </small>
      <span className="deal-marks">
        {deal.due_at && (
          <span className={deal.overdue ? "badge status-refused num" : "badge num"}>
            {deal.overdue ? t.deals.overdue : t.deals.due(formatMoment(deal.due_at))}
          </span>
        )}
        {deal.has_task === false && <span className="badge status-refused">{t.deals.noTask}</span>}
      </span>
    </button>
  );
}

export function ScopeSwitch({
  value,
  onChange,
}: {
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <span className="switch" role="group">
      {[
        ["mine", t.deals.scopeMine],
        ["all", t.deals.scopeAll],
      ].map(([code, label]) => (
        <button
          key={code}
          type="button"
          aria-pressed={value === code}
          onClick={() => onChange(code)}
        >
          {label}
        </button>
      ))}
    </span>
  );
}

// Воронка: открытые сделки по этапам.
export default function Funnel({ me, round }: { me: Me; round: number }) {
  const meta = useDealsMeta();
  const canAll = me.actions.includes("deals.all");
  const [funnel, setFunnel] = useState("new_client");
  const [scope, setScope] = useState(canAll ? "all" : "mine");
  const [board, setBoard] = useState<Board | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const [turn, setTurn] = useState(0);
  const [settings, setSettings] = useState(false);

  useEffect(() => {
    let active = true;
    getJson<Board>("/api/v1/deals/board", { funnel, scope })
      .then((data) => {
        if (active) {
          setBoard(data);
          setError("");
        }
      })
      .catch((problem) => {
        if (active) setError(problemText(problem));
      });
    return () => {
      active = false;
    };
  }, [funnel, scope, round, turn]);

  return (
    <>
      <div className="toolbar">
        <select
          value={funnel}
          aria-label={t.deals.funnel}
          onChange={(event) => setFunnel(event.target.value)}
        >
          {(meta?.funnels ?? [{ code: "new_client" }]).map((item) => (
            <option key={item.code} value={item.code}>
              {t.dealFunnels[item.code] ?? item.code}
            </option>
          ))}
        </select>
        {canAll && <ScopeSwitch value={scope} onChange={setScope} />}
        {board && <span className="count num">{t.deals.closed30(board.won, board.lost)}</span>}
        <button className="ghost with-icon" type="button" onClick={() => setSettings(true)}>
          <SlidersHorizontal aria-hidden="true" />
          {t.funnelSettings.open}
        </button>
      </div>
      {settings && (
        <FunnelSettings
          onClose={() => {
            setSettings(false);
            setTurn((value) => value + 1);
          }}
        />
      )}
      {error && <ErrorLine text={error} />}
      {!board && !error && <p className="muted">{t.loading}</p>}
      {board && (
        <div className="board">
          {board.stages.map((column) => (
            <section className="board-column" key={column.code}>
              <h3>
                {stageName(funnel, column.code)}
                <span className="num">{column.total}</span>
              </h3>
              {column.deals.length === 0 && <p className="muted">{t.deals.empty}</p>}
              {column.deals.map((deal) => (
                <DealCard
                  key={deal.id}
                  deal={deal}
                  showOwner={scope === "all"}
                  onOpen={() => setOpen(deal.id)}
                />
              ))}
            </section>
          ))}
        </div>
      )}
      {open !== null && (
        <DealWindow
          me={me}
          dealId={open}
          onClose={(changed) => {
            setOpen(null);
            if (changed) setTurn((value) => value + 1);
          }}
        />
      )}
    </>
  );
}
