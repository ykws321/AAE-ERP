import { useEffect, useState } from "react";
import { getJson, postJson } from "../api";
import { useDealsMeta, workSum } from "../deals";
import { problemText, useAgain } from "../hooks";
import { t } from "../strings";
import type { Moved, WorkOf } from "../types";
import { ErrorLine, Modal, Reading, SectionLink } from "../ui";

const r = t.roleDay;

// Вместо номера сотрудника: сделки без менеджера (T62, круг 74).
export const NOBODY = 0;

// Передача работы сотрудника (S48): окно показывает, что уйдёт, и спрашивает кому.
export function TransferWindow(props: {
  from: number;
  name: string;
  onClose: (moved: boolean) => void;
}) {
  const { from, onClose } = props;
  const meta = useDealsMeta();
  const [work, setWork] = useState<WorkOf | null>(null);
  const [to, setTo] = useState("");
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");
  const [closed, setClosed] = useState(0);

  useEffect(() => {
    let active = true;
    getJson<WorkOf>(`/api/v1/deals/work/${from}`)
      .then((data) => active && setWork(data))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [from, again]);

  async function send() {
    setBusy(true);
    setError("");
    try {
      const moved = await postJson<Moved>(`/api/v1/deals/work/${from}/transfer`, {
        to_id: Number(to),
      });
      setDone(r.transferDone(moved));
      setClosed(moved.closed);
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  const empty = work !== null && workSum(work) === 0;
  const people = (meta?.people ?? []).filter((person) => person.id !== from);
  return (
    <Modal
      title={from === NOBODY ? r.transferFree : r.transferTitle(props.name)}
      onClose={() => onClose(done !== "")}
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
          {!done && !empty && <p className="num">{r.transferWhat(work)}</p>}
          {empty && <p className="muted">{r.transferNothing}</p>}
          {!empty && !done && (
            <>
              <p className="muted">{from === NOBODY ? r.transferFreeHint : r.transferHint}</p>
              <label className="field">
                {r.transferTo}
                <select value={to} onChange={(event) => setTo(event.target.value)}>
                  <option value="">{r.transferPick}</option>
                  {people.map((person) => (
                    <option key={person.id} value={person.id}>
                      {person.name}
                    </option>
                  ))}
                </select>
              </label>
              {error && <ErrorLine text={error} />}
              <div className="actions">
                <button className="primary" type="submit" disabled={busy || to === ""}>
                  {r.transferDo}
                </button>
              </div>
            </>
          )}
          {done && (
            <p className="ok-line num" role="status">
              {done}
            </p>
          )}
          {closed > 0 && (
            <p className="alert-line num" role="status">
              {r.transferClosed(closed)}{" "}
              <SectionLink section="chat" view="numbers" name={t.chat.numbers} />
            </p>
          )}
        </form>
      )}
    </Modal>
  );
}
