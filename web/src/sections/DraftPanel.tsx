import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Bot } from "lucide-react";
import { getJson, postJson } from "../api";
import { problemText } from "../hooks";
import { t } from "../strings";
import type { AgentDraft } from "../types";

type Box = { draft: AgentDraft | null };

// Черновик агента под лентой диалога. Клиенту текст отправляет только сотрудник.
export default function DraftPanel(props: {
  dialogId: number;
  // Номер последнего сообщения клиента, которое ждёт ответа. 0 — клиент не ждёт ответа.
  waitingId: number;
  canSend: boolean;
  onUse: (text: string) => void;
}) {
  const { dialogId, waitingId } = props;
  // Итог для 1 сообщения клиента: черновик или ошибка. id — номер этого сообщения.
  const [result, setResult] = useState({ id: 0, draft: null as AgentDraft | null, error: "" });
  const [working, setWorking] = useState(false);
  const [redo, setRedo] = useState(false);
  const [instruction, setInstruction] = useState("");
  const [copied, setCopied] = useState(false);
  const url = `/api/v1/agent/dialogs/${dialogId}/draft`;
  const busy = working || (waitingId !== 0 && result.id !== waitingId);

  // Новое сообщение клиента: экран берёт готовый черновик или просит агента написать его.
  useEffect(() => {
    if (!waitingId) return;
    let active = true;
    getJson<Box>(url)
      .then((box) =>
        box.draft && box.draft.message_id === waitingId ? box : postJson<Box>(url, {}),
      )
      .then((box) => active && setResult({ id: waitingId, draft: box.draft, error: "" }))
      .catch(
        (problem) =>
          active && setResult({ id: waitingId, draft: null, error: problemText(problem) }),
      );
    return () => {
      active = false;
    };
  }, [waitingId, url]);

  async function ask(text: string) {
    setWorking(true);
    try {
      const box = await postJson<Box>(url, { instruction: text });
      setResult({ id: waitingId, draft: box.draft, error: "" });
      setRedo(false);
      setInstruction("");
    } catch (problem) {
      setResult({ id: waitingId, draft: null, error: problemText(problem) });
    } finally {
      setWorking(false);
    }
  }

  async function drop() {
    try {
      await postJson<Box>(`${url}/drop`);
      setResult({ id: waitingId, draft: null, error: "" });
    } catch (problem) {
      setResult({ id: waitingId, draft: null, error: problemText(problem) });
    }
  }

  async function copy(text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }

  function sendRedo(event: FormEvent) {
    event.preventDefault();
    void ask(instruction);
  }

  const error = result.id === waitingId ? result.error : "";
  const live = result.id === waitingId ? result.draft : null;
  if (!waitingId || (!live && !busy && !error)) return null;
  return (
    <aside className="draft" aria-label={t.agent.title}>
      <header>
        <Bot aria-hidden="true" />
        <b>{t.agent.title}</b>
      </header>
      {busy && <p className="muted">{t.agent.writing}</p>}
      {!busy && error && (
        <p className="draft-note">
          {error}{" "}
          <button className="link" type="button" onClick={() => void ask("")}>
            {t.agent.retry}
          </button>
        </p>
      )}
      {!busy && live?.status === "handoff" && (
        <p className="draft-note">
          {t.agent.handoff} {t.draftReasons[live.reason] ?? ""} {live.note}
        </p>
      )}
      {!busy && live?.status === "ready" && (
        <>
          <p className="draft-text">{live.text}</p>
          {live.note && <p className="draft-note">{live.note}</p>}
          <div className="actions">
            {props.canSend && (
              <button
                className="primary compact"
                type="button"
                onClick={() => props.onUse(live.text)}
              >
                {t.agent.use}
              </button>
            )}
            <button className="ghost compact" type="button" onClick={() => void copy(live.text)}>
              {copied ? t.agent.copied : t.agent.copy}
            </button>
            <button
              className="ghost compact"
              type="button"
              aria-expanded={redo}
              onClick={() => setRedo(!redo)}
            >
              {t.agent.redo}
            </button>
            <button className="ghost compact" type="button" onClick={() => void drop()}>
              {t.agent.drop}
            </button>
          </div>
          {redo && (
            <form className="draft-redo" onSubmit={sendRedo}>
              <label className="field">
                {t.agent.instruction}
                <input
                  type="text"
                  value={instruction}
                  maxLength={500}
                  placeholder={t.agent.instructionHint}
                  onChange={(event) => setInstruction(event.target.value)}
                />
              </label>
              <button className="primary compact" type="submit" disabled={!instruction.trim()}>
                {t.agent.send}
              </button>
            </form>
          )}
        </>
      )}
    </aside>
  );
}
