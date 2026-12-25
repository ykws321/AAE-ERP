import { useEffect, useState } from "react";
import { getJson } from "../api";
import type { Me } from "../api";
import { nameText } from "../dialogName";
import { DOT, formatCount, formatMoment } from "../format";
import { problemText, useAgain, useSize } from "../hooks";
import { t } from "../strings";
import type { LostDeals as Lost } from "../types";
import { Empty, ErrorLine, ListMore, Modal, Reading } from "../ui";
import DealWindow from "./DealWindow";

// Отказы воронки за 30 дней: почему и кто (T62, круг 94). Число «отказ 5» никуда не вело, и РОП
// не знал ни причин, ни клиентов. Ошибочный отказ снимают в окне сделки.
export default function LostDeals(props: {
  me: Me;
  funnel: string;
  scope: string;
  onClose: (changed: boolean) => void;
}) {
  const { funnel, scope } = props;
  const [data, setData] = useState<Lost | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [open, setOpen] = useState<number | null>(null);
  const [turn, setTurn] = useState(0);
  const [size, more] = useSize(`${funnel}|${scope}`);

  useEffect(() => {
    let active = true;
    getJson<Lost>("/api/v1/deals/lost", { funnel, scope, limit: size })
      .then((found) => {
        if (!active) return;
        setData(found);
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [funnel, scope, size, turn, again]);

  return (
    <Modal
      title={t.deals.lostTitle(t.dealFunnels[funnel] ?? funnel)}
      wide
      onClose={() => props.onClose(turn > 0)}
    >
      {!data && <Reading error={error} onRetry={retry} />}
      {data && error && <ErrorLine text={error} onRetry={retry} />}
      {data?.total === 0 && <Empty title={t.deals.lostNone} />}
      {data && data.total > 0 && (
        <>
          <section className="card-part">
            <h3>{t.deals.lostWhy}</h3>
            <ul className="task-list">
              {data.reasons.map((row) => (
                <li key={row.code}>
                  <span>{t.dealReasons[row.code] ?? row.code}</span>
                  <b className="num">{formatCount(row.total)}</b>
                </li>
              ))}
            </ul>
          </section>
          <section className="card-part">
            <h3>{t.deals.lostWho}</h3>
            <ul className="merges">
              {data.deals.map((deal) => (
                <li key={deal.id}>
                  <span>
                    <b>{nameText(deal.client)}</b>
                    <small>
                      {[t.dealReasons[deal.lost_reason] ?? deal.lost_reason, deal.lost_note]
                        .filter(Boolean)
                        .join(". ")}
                    </small>
                    <small className="num">
                      {[formatMoment(deal.closed_at), deal.owner].filter(Boolean).join(DOT)}
                    </small>
                  </span>
                  <button className="link" type="button" onClick={() => setOpen(deal.id)}>
                    {t.open}
                  </button>
                </li>
              ))}
            </ul>
            <ListMore
              {...{ size, error }}
              shown={data.deals.length}
              total={data.total}
              onMore={more}
              onRetry={retry}
            />
          </section>
        </>
      )}
      {open !== null && (
        <DealWindow
          me={props.me}
          dealId={open}
          onClose={(changed) => {
            setOpen(null);
            if (changed) setTurn((value) => value + 1);
          }}
        />
      )}
    </Modal>
  );
}
