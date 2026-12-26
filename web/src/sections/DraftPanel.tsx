import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Bot, Mic, Square } from "lucide-react";
import { ApiError, getJson, postJson, upload } from "../api";
import { problemText } from "../hooks";
import { quoted } from "../format";
import { copyText } from "../messages";
import { t } from "../strings";
import type { AgentDraft, FileRef } from "../types";
import { MAX_SECONDS, canRecord, clockText, useRecorder, voiceFileName } from "../voice";
import type { Recorded } from "../voice";
import { ErrorLine, LongText } from "../ui";

type Box = { draft: AgentDraft | null };
type Spoken = Box & { instruction: string };

// Черновик агента под лентой диалога. Клиенту текст отправляет только сотрудник.
export default function DraftPanel(props: {
  dialogId: number;
  // Номер последнего сообщения клиента, которое ждёт ответа. 0 — клиент не ждёт ответа.
  waitingId: number;
  canSend: boolean;
  onUse: (text: string) => void;
  // Файлы базы из черновика уходят клиенту только по кнопке сотрудника (S30).
  onAttach: (files: FileRef[]) => void;
}) {
  const { dialogId, waitingId } = props;
  // Итог для 1 сообщения клиента: черновик или ошибка. id — номер этого сообщения.
  const [result, setResult] = useState({ id: 0, draft: null as AgentDraft | null, error: "" });
  const [working, setWorking] = useState(false);
  const [redo, setRedo] = useState(false);
  const [instruction, setInstruction] = useState("");
  const [copied, setCopied] = useState(false);
  const [uncopied, setUncopied] = useState(false);
  // Номер черновика, файлы которого сотрудник уже приложил.
  const [attached, setAttached] = useState(0);
  // Правка голосом: текст, который система услышала в записи. id — сообщение клиента.
  const [heard, setHeard] = useState({ id: 0, text: "" });
  const [hearing, setHearing] = useState(false);
  const [micError, setMicError] = useState("");
  const recorder = useRecorder(
    (voice) => void speak(voice),
    (problem) => setMicError(t.chat.mic[problem]),
  );
  const url = `/api/v1/agent/dialogs/${dialogId}/draft`;
  const busy = working || hearing || (waitingId !== 0 && result.id !== waitingId);

  // Новое сообщение клиента: экран берёт готовый черновик или просит агента написать его.
  useEffect(() => {
    if (!waitingId) return;
    let active = true;
    getJson<Box>(url)
      .then((box) =>
        box.draft && box.draft.message_id === waitingId ? box : postJson<Box>(url, {}),
      )
      .then((box) => active && setResult({ id: waitingId, draft: box.draft, error: "" }))
      .catch((problem) => {
        // Просмотр чужого экрана: черновика ещё нет, а просить агента смотрящий не может.
        const quiet = problem instanceof ApiError && problem.code === "view_only";
        if (active)
          setResult({ id: waitingId, draft: null, error: quiet ? "" : problemText(problem) });
      });
    return () => {
      active = false;
    };
  }, [waitingId, url]);

  async function ask(text: string) {
    setWorking(true);
    try {
      const box = await postJson<Box>(url, { instruction: text });
      setResult({ id: waitingId, draft: box.draft, error: "" });
      setHeard({ id: 0, text: "" });
      setRedo(false);
      setInstruction("");
    } catch (problem) {
      setResult({ id: waitingId, draft: null, error: problemText(problem) });
    } finally {
      setWorking(false);
    }
  }

  // Запись правки идёт на сервер. Сервер делает из неё текст и просит новый черновик.
  async function speak(voice: Recorded) {
    URL.revokeObjectURL(voice.url);
    setHearing(true);
    setMicError("");
    try {
      const file = new File([voice.blob], voiceFileName(voice.type), { type: voice.type });
      const answer = await upload<Spoken>(`${url}/voice`, file);
      setResult({ id: waitingId, draft: answer.draft, error: "" });
      setHeard({ id: waitingId, text: answer.instruction });
      setRedo(false);
      setInstruction("");
    } catch (problem) {
      setMicError(problemText(problem));
    } finally {
      setHearing(false);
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
    const done = await copyText(text);
    setCopied(done);
    setUncopied(!done);
    if (done) window.setTimeout(() => setCopied(false), 2000);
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
      {busy && <p className="muted">{hearing ? t.agent.hearing : t.agent.writing}</p>}
      {!busy && error && (
        <ErrorLine text={error} onRetry={() => void ask("")} retryText={t.agent.retry} />
      )}
      {!busy && live?.status === "handoff" && (
        <p className="draft-note">
          {t.agent.handoff} {t.draftReasons[live.reason] ?? ""} {live.note}
        </p>
      )}
      {!busy && live?.status === "ready" && (
        <>
          {heard.id === waitingId && heard.text && (
            <p className="draft-note">{t.agent.heard(heard.text)}</p>
          )}
          <p className="draft-text">{live.text}</p>
          {live.note && <p className="draft-note">{live.note}</p>}
          {live.files.length > 0 && (
            <p className="draft-note">
              {t.agent.files(live.files.map((file) => quoted(file.title)).join(", "))}
            </p>
          )}
          {uncopied && <ErrorLine text={t.chat.copyFailed} />}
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
            {props.canSend && live.files.length > 0 && (
              <button
                className="ghost compact"
                type="button"
                disabled={attached === live.id}
                onClick={() => {
                  setAttached(live.id);
                  props.onAttach(live.files);
                }}
              >
                {attached === live.id ? t.agent.attached : t.agent.attach}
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
                <LongText
                  line
                  value={instruction}
                  limit={3000}
                  placeholder={t.agent.instructionHint}
                  onChange={(event) => setInstruction(event.target.value)}
                />
              </label>
              <div className="actions">
                {canRecord() && recorder.seconds === null && (
                  <button
                    className="ghost compact with-icon"
                    type="button"
                    onClick={() => void recorder.start()}
                  >
                    <Mic aria-hidden="true" />
                    {t.agent.speak}
                  </button>
                )}
                {recorder.seconds !== null && (
                  <>
                    <span className="draft-rec num" role="status">
                      <span className="rec-dot" aria-hidden="true" />
                      {t.chat.recording(clockText(recorder.seconds), clockText(MAX_SECONDS))}
                    </span>
                    <button
                      className="ghost compact with-icon"
                      type="button"
                      onClick={recorder.stop}
                    >
                      <Square aria-hidden="true" />
                      {t.agent.stopSpeak}
                    </button>
                  </>
                )}
                <button
                  className="primary compact"
                  type="submit"
                  disabled={!instruction.trim() || recorder.seconds !== null}
                >
                  {t.agent.send}
                </button>
              </div>
            </form>
          )}
          {micError && <ErrorLine text={micError} />}
        </>
      )}
    </aside>
  );
}
