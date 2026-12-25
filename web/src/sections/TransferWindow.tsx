import { useEffect, useState } from "react";
import { getJson, postJson } from "../api";
import { workSum } from "../deals";
import { DAY_LAST, today } from "../format";
import { problemText, useAgain } from "../hooks";
import { t } from "../strings";
import type { Moved, Spread, WorkOf } from "../types";
import { ErrorLine, Modal, Reading, SectionLink } from "../ui";
import { UndoRow } from "../UndoBar";

const r = t.roleDay;

// Вместо номера сотрудника: сделки без менеджера (T62, круг 74).
export const NOBODY = 0;

type Kind = keyof typeof r.leaveKinds;
type Done = { text: string; blind: string[]; back: number[] };

// Передача работы сотрудника (S48): окно показывает, что уйдёт, и спрашивает кому. Насовсем или на
// время отпуска (D-302). Сделки без менеджера уходят нескольким людям поровну (D-303).
export function TransferWindow(props: {
  from: number;
  name: string;
  onClose: (moved: boolean) => void;
}) {
  const { from, onClose } = props;
  const [work, setWork] = useState<WorkOf | null>(null);
  const [picked, setPicked] = useState<number[]>([]);
  const [kind, setKind] = useState<Kind>("forever");
  const [until, setUntil] = useState("");
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<Done | null>(null);

  useEffect(() => {
    let active = true;
    getJson<WorkOf>(`/api/v1/deals/work/${from}`)
      .then((data) => active && setWork(data))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [from, again]);

  const spreads = from === NOBODY;
  const empty = work !== null && workSum(work) === 0;
  // Работы нет, но человек уходит в отпуск: лиды всё равно должны идти другому.
  const mayLeave = !spreads && work?.active === true;
  const leaves = mayLeave && (empty || kind === "leave");

  async function run(step: () => Promise<Done>) {
    setBusy(true);
    setError("");
    try {
      setDone(await step());
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  const send = () =>
    run(async () => {
      if (spreads) {
        const given = await postJson<Spread>("/api/v1/deals/free/spread", { to_ids: picked });
        const blind = given.people.filter((one) => one.closed > 0);
        return {
          text: r.spreadDone(given.people),
          blind: blind.map((one) => r.spreadClosed(one.name, one.closed)),
          back: given.handovers,
        };
      }
      const moved = await postJson<Moved>(`/api/v1/deals/work/${from}/transfer`, {
        to_id: picked[0],
        ...(leaves ? { on_leave: true, until: until || null } : {}),
      });
      return {
        text: r.transferDone(moved),
        blind: moved.closed > 0 ? [r.transferClosed(moved.closed)] : [],
        back: moved.handover ? [moved.handover] : [],
      };
    });

  // Раздача — несколько записей. Связь пропала посередине — кнопка возвращает остальные.
  const undo = () =>
    run(async () => {
      const left = [...(done?.back ?? [])];
      while (left.length > 0) {
        await postJson(`/api/v1/deals/handovers/${left[0]}/return`);
        left.shift();
        setDone((was) => was && { ...was, back: [...left] });
      }
      return { text: r.transferUndone, blind: [], back: [] };
    });

  const people = work?.people ?? [];
  const least = picked.length > 0 ? Math.floor((work?.deals ?? 0) / picked.length) : 0;
  const most = picked.length > 0 ? Math.ceil((work?.deals ?? 0) / picked.length) : 0;
  const toggle = (id: number) =>
    setPicked((was) => (was.includes(id) ? was.filter((one) => one !== id) : [...was, id]));
  return (
    <Modal
      title={spreads ? r.spread : r.transferTitle(props.name)}
      onClose={() => onClose(done !== null)}
    >
      {!work && <Reading error={error} onRetry={retry} />}
      {work && (
        <form
          className="form"
          onSubmit={(event) => {
            event.preventDefault();
            void send();
          }}
        >
          {!done && !empty && (
            <p className="num">
              {r.transferWhat(work)}
              {spreads && picked.length > 0 && <b> {r.spreadEach(least, most)}</b>}
            </p>
          )}
          {!done && empty && (
            <p className="muted">
              {mayLeave ? r.leaveOnly : spreads ? r.spreadNothing : r.transferNothing}
            </p>
          )}
          {!done && spreads && !empty && (
            <>
              <p className="form-hint">{r.spreadHint}</p>
              <fieldset className="checks">
                <legend>{r.spreadTo}</legend>
                {people.map((one) => (
                  <label key={one.id} className="choice">
                    <input
                      type="checkbox"
                      checked={picked.includes(one.id)}
                      disabled={one.away}
                      onChange={() => toggle(one.id)}
                    />
                    <span>
                      {r.taker(one.name, one.deals, one.away)}
                      {(one.closed ?? 0) > 0 && !one.away && (
                        <small className="late num">{r.takerBlind(one.closed ?? 0)}</small>
                      )}
                    </span>
                  </label>
                ))}
              </fieldset>
            </>
          )}
          {!done && !spreads && (!empty || mayLeave) && (
            <>
              <label className="field">
                {r.transferTo}
                <select
                  value={picked[0] ?? ""}
                  onChange={(event) =>
                    setPicked(event.target.value ? [Number(event.target.value)] : [])
                  }
                >
                  <option value="">{r.transferPick}</option>
                  {people.map((one) => (
                    <option key={one.id} value={one.id} disabled={one.away}>
                      {r.taker(one.name, one.deals, one.away)}
                    </option>
                  ))}
                </select>
              </label>
              {mayLeave && !empty && (
                <fieldset className="checks">
                  <legend>{r.leaveKind}</legend>
                  {(Object.keys(r.leaveKinds) as Kind[]).map((key) => (
                    <label key={key} className="choice">
                      <input
                        type="radio"
                        name="transfer-kind"
                        checked={kind === key}
                        onChange={() => setKind(key)}
                      />
                      <span>
                        <b>{r.leaveKinds[key]}</b>
                        <small>{r.leaveKindHints[key]}</small>
                      </span>
                    </label>
                  ))}
                </fieldset>
              )}
              {leaves && (
                <label className="field">
                  {r.leaveUntil}
                  <input
                    type="date"
                    min={today()}
                    max={DAY_LAST}
                    value={until}
                    onChange={(event) => setUntil(event.target.value)}
                  />
                  <small className="form-hint">{r.leaveUntilHint}</small>
                </label>
              )}
              {!empty && <p className="form-hint">{r.transferHint}</p>}
              {!empty && leaves && <p className="form-hint">{r.leaveMoney}</p>}
            </>
          )}
          {error && <ErrorLine text={error} />}
          {!done && (!empty || mayLeave) && (
            <div className="actions">
              <button className="primary" type="submit" disabled={busy || picked.length === 0}>
                {spreads ? r.spreadDo : r.transferDo}
              </button>
            </div>
          )}
          {done && (
            <UndoRow
              text={done.text}
              busy={busy}
              onBack={done.back.length > 0 ? () => void undo() : undefined}
            />
          )}
          {done && done.blind.length > 0 && (
            <p className="alert-line num" role="status">
              {done.blind.map((line) => (
                <span className="line" key={line}>
                  {line}{" "}
                </span>
              ))}
              <SectionLink section="chat" view="numbers" name={t.chat.numbers} />
            </p>
          )}
        </form>
      )}
    </Modal>
  );
}
