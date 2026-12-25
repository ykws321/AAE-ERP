import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Search } from "lucide-react";
import { getJson, postJson } from "../api";
import { dialogName, freshFacts, nameText } from "../dialogName";
import { DOT } from "../format";
import { problemText, useAgain, useDebounced } from "../hooks";
import { MAX_FORWARD_DIALOGS } from "../messages";
import { errorText, t } from "../strings";
import type { ChatDialog, ForwardResult } from "../types";
import { ErrorLine, Modal, Reading } from "../ui";

const API = "/api/v1/chat";

// Окно «Переслать» (S29): поиск диалога, до 5 диалогов, итог по каждому диалогу.
export default function ForwardWindow(props: {
  messages: number[];
  onClose: (sent: boolean) => void;
}) {
  const [text, setText] = useState("");
  const query = useDebounced(text);
  const [dialogs, setDialogs] = useState<ChatDialog[] | null>(null);
  // Диалогов больше, чем строк в ответе: окно молчало, и нужного клиента «не было» (T62, круг 121).
  const [cut, setCut] = useState(false);
  const [picked, setPicked] = useState<ChatDialog[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [result, setResult] = useState<ForwardResult[] | null>(null);

  useEffect(() => {
    let active = true;
    getJson<{ items: ChatDialog[]; total?: number }>(`${API}/dialogs`, { q: query })
      .then((data) => {
        if (!active) return;
        setDialogs(data.items.filter((row) => !row.is_personal));
        setCut((data.total ?? 0) > data.items.length);
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [query, again]);

  function toggle(dialog: ChatDialog) {
    if (picked.some((row) => row.id === dialog.id)) {
      setPicked(picked.filter((row) => row.id !== dialog.id));
      setError("");
    } else if (picked.length >= MAX_FORWARD_DIALOGS) {
      setError(t.chat.forwardLimit);
    } else {
      setPicked([...picked, dialog]);
      setError("");
    }
  }

  async function send(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const rows = await postJson<ForwardResult[]>(`${API}/messages/forward`, {
        messages: props.messages,
        dialogs: picked.map((row) => row.id),
      });
      setResult(rows);
      setError("");
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  const names = new Map([...(dialogs ?? []), ...picked].map((row) => [row.id, dialogName(row)]));
  // Список: сначала выбранные, потом найденные.
  const rows = [
    ...picked,
    ...(dialogs ?? []).filter((row) => !picked.some((item) => item.id === row.id)),
  ];
  return (
    <Modal title={t.chat.forwardTitle} onClose={() => props.onClose(result !== null)}>
      {result ? (
        <div className="form">
          <p role="status">{t.chat.forwardDone(result.filter((row) => row.sent > 0).length)}</p>
          {result
            .filter((row) => row.error)
            .map((row) => (
              <p key={row.dialog} className="error">
                {t.chat.forwardFailed(names.get(row.dialog) ?? "", errorText(row.error))}
              </p>
            ))}
          <div className="actions">
            <button className="primary" type="button" onClick={() => props.onClose(true)}>
              {t.close}
            </button>
          </div>
        </div>
      ) : (
        <form className="form" onSubmit={(event) => void send(event)}>
          <p className="form-hint">{t.chat.forwardHint(props.messages.length)}</p>
          <label className="search">
            <Search aria-hidden="true" />
            <input
              type="search"
              value={text}
              placeholder={t.chat.search}
              aria-label={t.search}
              onChange={(event) => setText(event.target.value)}
            />
          </label>
          {!dialogs && <Reading error={error} onRetry={retry} />}
          {/* Выбранные стоят в списке всегда: ответ поиска говорит о себе и при них. */}
          {dialogs?.length === 0 && <p className="muted">{t.chat.nothingFound}</p>}
          <fieldset className="checks forward-list" aria-label={t.chat.dialogs}>
            {rows.map((dialog) => (
              <label key={dialog.id}>
                <input
                  type="checkbox"
                  checked={picked.some((row) => row.id === dialog.id)}
                  onChange={() => toggle(dialog)}
                />
                {dialogName(dialog)}
                <small>
                  {[
                    ...freshFacts(dialogName(dialog), [dialog.client, dialog.contact ?? ""]).map(
                      nameText,
                    ),
                    dialog.channel,
                  ]
                    .filter(Boolean)
                    .join(DOT)}
                </small>
              </label>
            ))}
          </fieldset>
          {cut && <p className="muted search-cut">{t.lookup.cut}</p>}
          {dialogs && error && <ErrorLine text={error} />}
          <div className="actions">
            <button className="ghost" type="button" onClick={() => props.onClose(false)}>
              {t.chat.cancel}
            </button>
            <button className="primary" type="submit" disabled={busy || picked.length === 0}>
              {t.chat.forwardGo}
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}
