import { useEffect, useState } from "react";
import { Settings } from "lucide-react";
import { getJson } from "../api";
import type { Me } from "../api";
import { filledFunnels, stageName, useDealsMeta } from "../deals";
import { nameText } from "../dialogName";
import { DOT, formatMoment } from "../format";
import { problemText, useAgain, usePulse, useSize } from "../hooks";
import { useKept } from "../place";
import { t } from "../strings";
import type { Board, Deal } from "../types";
import { ListMore, Reading, StageBoard } from "../ui";
import DealWindow from "./DealWindow";
import FunnelSettings from "./FunnelSettings";
import LostDeals from "./LostDeals";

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
      <b>{nameText(deal.client)}</b>
      <small>
        {[deal.city, deal.title, showOwner ? deal.owner : ""].filter(Boolean).join(DOT)}
      </small>
      <span className="deal-marks">
        {deal.due_at && !deal.waits && (
          <span className={deal.overdue ? "badge status-refused num" : "badge num"}>
            {deal.overdue ? t.deals.overdue : t.deals.due(formatMoment(deal.due_at))}
          </span>
        )}
        {deal.back && <span className="badge status-active">{t.deals.back}</span>}
        {deal.waits ? (
          <span className="badge">{t.deals.waits}</span>
        ) : (
          deal.has_task === false && <span className="badge status-refused">{t.deals.noTask}</span>
        )}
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
  const [funnel, setFunnel] = useKept("funnel.kind", "new_client");
  const [scope, setScope] = useKept("funnel.scope", canAll ? "all" : "mine");
  // Доска помнит свою воронку: пока грузится другая, этапы не теряют названий.
  const [board, setBoard] = useState<(Board & { funnel: string }) | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [open, setOpen] = useState<number | null>(null);
  const [turn, setTurn] = useState(0);
  const [settings, setSettings] = useState(false);
  const [lost, setLost] = useState(false);
  usePulse(() => setTurn((value) => value + 1));
  const [size, more] = useSize(`${funnel}|${scope}`);

  useEffect(() => {
    let active = true;
    getJson<Board>("/api/v1/deals/board", { funnel, scope, limit: size })
      .then((data) => {
        if (active) {
          setBoard({ ...data, funnel });
          setError("");
        }
      })
      .catch((problem) => {
        if (active) setError(problemText(problem));
      });
    return () => {
      active = false;
    };
  }, [funnel, scope, size, round, turn, again]);

  const funnels = (meta?.funnels ?? [{ code: "new_client" }]).map((item) => item.code);
  const title = (code: string) => {
    const name = t.dealFunnels[code] ?? code;
    // Число открытых сделок: видно, в какой воронке они лежат.
    return board ? t.deals.funnelOption(name, board.funnels[code] ?? 0) : name;
  };
  const elsewhere =
    board && board.funnel === funnel ? filledFunnels(funnel, board.funnels, funnels) : [];
  return (
    <>
      <div className="toolbar">
        <select
          value={funnel}
          aria-label={t.deals.funnel}
          onChange={(event) => setFunnel(event.target.value)}
        >
          {funnels.map((code) => (
            <option key={code} value={code}>
              {title(code)}
            </option>
          ))}
        </select>
        {canAll && <ScopeSwitch value={scope} onChange={setScope} />}
        {/* Итог и настройки переходят на новую строку вместе. */}
        <div className="tool-end">
          {board && <span className="count num">{t.deals.closed30(board.won, board.lost)}</span>}
          {board && board.lost > 0 && board.funnel === funnel && (
            <button className="link" type="button" onClick={() => setLost(true)}>
              {t.deals.lostOpen}
            </button>
          )}
          <button
            className="ghost with-icon tight"
            type="button"
            title={t.funnelSettings.open}
            onClick={() => setSettings(true)}
          >
            <Settings aria-hidden="true" />
            <span>{t.funnelSettings.open}</span>
          </button>
        </div>
      </div>
      {settings && (
        <FunnelSettings
          onClose={() => {
            setSettings(false);
            setTurn((value) => value + 1);
          }}
        />
      )}
      {lost && (
        <LostDeals
          me={me}
          funnel={funnel}
          scope={scope}
          onClose={(changed) => {
            setLost(false);
            if (changed) setTurn((value) => value + 1);
          }}
        />
      )}
      {(error || !board) && <Reading error={error} onRetry={retry} />}
      {elsewhere.length > 0 && (
        <p className="muted funnel-elsewhere">
          {t.deals.funnelElsewhere}
          {elsewhere.map(({ code }) => (
            <button key={code} className="link num" type="button" onClick={() => setFunnel(code)}>
              {title(code)}
            </button>
          ))}
        </p>
      )}
      {board && (
        <StageBoard
          label={t.deals.stage}
          columns={board.stages.map((column) => ({
            key: column.code,
            title: stageName(board.funnel, column.code),
            total: column.total,
            body:
              column.deals.length === 0 ? (
                <p className="muted">{t.deals.empty}</p>
              ) : (
                <>
                  {column.deals.map((deal) => (
                    <DealCard
                      key={deal.id}
                      deal={deal}
                      showOwner={scope === "all"}
                      onOpen={() => setOpen(deal.id)}
                    />
                  ))}
                  <ListMore
                    shown={column.deals.length}
                    total={column.total}
                    size={size}
                    onMore={more}
                    error={error}
                    onRetry={retry}
                  />
                </>
              ),
          }))}
        />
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
