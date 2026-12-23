import { useEffect, useState } from "react";
import { getJson, postJson } from "../api";
import { useDealsMeta } from "../deals";
import { problemText, useAgain } from "../hooks";
import { t } from "../strings";
import type { WorkOf } from "../types";
import { ErrorLine, Modal, Reading } from "../ui";

const r = t.roleDay;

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
      const moved = await postJson<WorkOf>(`/api/v1/deals/work/${from}/transfer`, {
        to_id: Number(to),
      });
      setDone(r.transferDone(moved.deals, moved.tasks, moved.orders));
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  const empty = work !== null && work.deals + work.tasks + work.rhythm + work.orders === 0;
  const people = (meta?.people ?? []).filter((person) => person.id !== from);
  return (
    <Modal title={r.transferTitle(props.name)} onClose={() => onClose(done !== "")}>
      {!work && <Reading error={error} onRetry={retry} />}
      {work && (
        <form
          className="form"
          onSubmit={(event) => {
            event.preventDefault();
            void send();
          }}
        >
          {!done && (
            <p className="num">
              {r.transferWhat(work.deals, work.tasks, work.rhythm, work.orders)}
            </p>
          )}
          {empty && <p className="muted">{r.transferNothing}</p>}
          {!empty && !done && (
            <>
              <p className="muted">{r.transferHint}</p>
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
        </form>
      )}
    </Modal>
  );
}
