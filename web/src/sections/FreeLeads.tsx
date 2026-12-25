import { useState } from "react";
import { postJson } from "../api";
import { useDealsMeta } from "../deals";
import { nameText } from "../dialogName";
import { formatCount, formatMoment } from "../format";
import { refusal } from "../hooks";
import { useKept } from "../place";
import { t } from "../strings";
import type { Day, DealFull } from "../types";
import { FaultLine, ListMore, PeopleOptions, SectionLink } from "../ui";
import type { Fault } from "../ui";
import { NOBODY, TransferWindow } from "./TransferWindow";

// Сразу видно 5: старые лиды номера стояли бы длинной лентой над делами дня.
const SHOWN = 5;

// Лиды без менеджера (T62, круг 74). Номер с правилом «назначает руководитель» отдавал нового
// клиента никому: РОП видел его, только нажав «Все».
export function FreeLeads(props: {
  day: Day;
  size: number;
  onMore: () => void;
  // Отказ чтения дня: следующие лиды не пришли.
  error: string;
  onRetry: () => void;
  onOpen: (deal: number) => void;
  onChanged: () => void;
  // Кому отдали последнюю сделку и чью переписку он не видит: строка сделки уже ушла.
  blind: string;
  onBlind: (note: string) => void;
}) {
  const { day, blind } = props;
  const meta = useDealsMeta(day);
  const [every, setEvery] = useKept("day.free", false);
  const [handing, setHanding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [fault, setFault] = useState<Fault>(null);
  const total = day.totals.free;
  const rows = every ? day.free : day.free.slice(0, SHOWN);

  async function give(deal: number, owner: number) {
    setBusy(true);
    setFault(null);
    try {
      const given = await postJson<DealFull>(`/api/v1/deals/${deal}/owner`, { owner_id: owner });
      props.onBlind(
        given.closed_chat === null
          ? ""
          : t.day.freeBlind(nameText(given.client), given.owner, given.closed_chat),
      );
      props.onChanged();
    } catch (problem) {
      setFault(refusal(String(deal), problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="day-block free-leads">
      <h2>
        {t.day.free}
        <span className="num">{formatCount(total)}</span>
      </h2>
      <p className="muted">
        {t.day.freeHint} <SectionLink section="chat" view="numbers" name={t.chat.numbers} />
      </p>
      {blind && (
        <p className="alert-line" role="status">
          {blind} <SectionLink section="chat" view="numbers" name={t.chat.numbers} />
        </p>
      )}
      <ul className="task-list">
        {rows.map((deal) => (
          <li key={deal.id}>
            <button className="task-open" type="button" onClick={() => props.onOpen(deal.id)}>
              <b>{nameText(deal.client)}</b>
              <small className="num">
                {t.day.freeSince(
                  t.dealSources[deal.source] ?? "",
                  deal.waits
                    ? t.deals.waits
                    : (t.dealStages[`${deal.funnel}_${deal.stage}`] ?? deal.stage),
                  formatMoment(deal.stage_at),
                )}
              </small>
            </button>
            <select
              className="give-to"
              aria-label={t.day.freeWho(nameText(deal.client))}
              value=""
              disabled={busy}
              onChange={(event) => void give(deal.id, Number(event.target.value))}
            >
              <option value="">{t.day.freeTo}</option>
              <PeopleOptions people={meta?.people ?? []} />
            </select>
            <FaultLine fault={fault} at={String(deal.id)} onFresh={props.onChanged} />
          </li>
        ))}
      </ul>
      {!every && total > SHOWN && (
        <button className="link num day-more" type="button" onClick={() => setEvery(true)}>
          {t.day.freeMore(total - SHOWN)}
        </button>
      )}
      {every && (
        <ListMore
          shown={day.free.length}
          total={total}
          size={props.size}
          onMore={props.onMore}
          error={props.error}
          onRetry={props.onRetry}
        />
      )}
      {total > 1 && (
        <button className="ghost compact" type="button" onClick={() => setHanding(true)}>
          {t.day.freeAll}
        </button>
      )}
      {handing && (
        <TransferWindow
          from={NOBODY}
          name={t.day.free}
          onClose={(moved) => {
            setHanding(false);
            if (moved) props.onChanged();
          }}
        />
      )}
    </section>
  );
}
