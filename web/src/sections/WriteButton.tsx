import { useContext, useState } from "react";
import type { FormEvent } from "react";
import { MessageCircle } from "lucide-react";
import { ApiError, getJson, postJson } from "../api";
import { problemText } from "../hooks";
import { OpenDialog } from "../nav";
import { t } from "../strings";
import type { ChatChannel, ChatChannels } from "../types";
import { ErrorLine, Modal } from "../ui";

const API = "/api/v1/chat";

// «Написать клиенту» из карточки. Телефон система берёт из карточки клиента.
// С клиентом уже переписывались — открывается тот диалог. Иначе — новый контакт.
// text — черновик сообщения в поле ввода: менеджер правит его и отправляет сам.
export default function WriteButton(props: {
  clientId: number;
  contactId?: number;
  text?: string;
  // Кнопка с готовым текстом называет, о чём он: рядом стоит и простое «Написать в WhatsApp».
  label?: string;
}) {
  const openDialog = useContext(OpenDialog);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [numbers, setNumbers] = useState<ChatChannel[] | null>(null);
  const [number, setNumber] = useState("");

  async function start(channelId?: number) {
    setBusy(true);
    try {
      const body = {
        client_id: props.clientId,
        contact_id: props.contactId,
        channel_id: channelId,
      };
      const answer = await postJson<{ dialog_id: number }>(`${API}/dialogs`, body);
      openDialog?.(answer.dialog_id, props.text);
    } catch (problem) {
      // Сотрудник ведёт несколько номеров: новый контакт идёт с номера, который он назовёт.
      if (problem instanceof ApiError && problem.code === "choose_number" && !channelId) {
        await choose();
      } else {
        setError(problemText(problem));
      }
      setBusy(false);
    }
  }

  async function choose() {
    try {
      const data = await getJson<ChatChannels>(`${API}/channels`);
      const rows = data.items.filter((row) => row.kind === "whatsapp" && row.mode === "send");
      setNumbers(rows);
      setNumber(rows[0] ? String(rows[0].id) : "");
      setError("");
    } catch (problem) {
      setError(problemText(problem));
    }
  }

  function pick(event: FormEvent) {
    event.preventDefault();
    if (number) void start(Number(number));
  }

  return (
    <>
      <button className="link with-icon" type="button" disabled={busy} onClick={() => void start()}>
        <MessageCircle aria-hidden="true" />
        {props.label ?? t.chat.write}
      </button>
      {error && !numbers && <ErrorLine text={error} />}
      {numbers && (
        <Modal title={t.chat.writeFrom} onClose={() => setNumbers(null)}>
          <form className="form card-form" onSubmit={pick}>
            <p className="form-hint">{t.chat.writeFromHint}</p>
            <label className="field">
              {t.chat.writeNumber}
              <select value={number} onChange={(event) => setNumber(event.target.value)}>
                {numbers.map((row) => (
                  <option key={row.id} value={row.id}>
                    {row.title}
                  </option>
                ))}
              </select>
            </label>
            {error && <ErrorLine text={error} />}
            <div className="actions">
              <button className="primary compact" type="submit" disabled={busy || !number}>
                {t.chat.write}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}
