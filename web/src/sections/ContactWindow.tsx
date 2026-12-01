import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { getJson, postJson } from "../api";
import { formatPhone } from "../format";
import { problemText } from "../hooks";
import { t } from "../strings";
import type { ChatChannels } from "../types";
import { Modal, TextField } from "../ui";

const API = "/api/v1/chat";

// «+» → Контакт (S29): имя и мобильный телефон. Номера компании — готовые карточки.
export default function ContactWindow(props: {
  dialogId: number;
  onClose: (sent: boolean) => void;
}) {
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [company, setCompany] = useState("");
  const [numbers, setNumbers] = useState<{ title: string; phone: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    getJson<ChatChannels>(`${API}/channels`)
      .then((data) => {
        if (active) setNumbers(data.items.filter((item) => item.phone));
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);

  async function send(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      await postJson(`${API}/dialogs/${props.dialogId}/send-contact`, { name, phone, company });
      props.onClose(true);
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title={t.chat.contactTitle} onClose={() => props.onClose(false)}>
      <form className="form" onSubmit={(event) => void send(event)}>
        <p className="form-hint">{t.chat.contactHint}</p>
        {numbers.length > 0 && (
          <div className="contact-picks" role="group" aria-label={t.chat.contactNumbers}>
            <small>{t.chat.contactNumbers}</small>
            {numbers.map((item) => (
              <button
                key={item.phone}
                className="ghost compact"
                type="button"
                aria-pressed={phone === item.phone && name === item.title}
                onClick={() => {
                  setName(item.title);
                  setPhone(item.phone);
                }}
              >
                {item.title} · <span className="num">{formatPhone(item.phone)}</span>
              </button>
            ))}
          </div>
        )}
        <TextField label={t.chat.contactName} value={name} onChange={setName} required />
        <TextField
          label={t.chat.contactPhone}
          value={phone}
          onChange={setPhone}
          type="tel"
          required
        />
        <TextField label={t.chat.contactCompany} value={company} onChange={setCompany} />
        {error && (
          <p className="form-hint msg-problem" role="alert">
            {error}
          </p>
        )}
        <div className="actions">
          <button className="ghost" type="button" onClick={() => props.onClose(false)}>
            {t.chat.cancel}
          </button>
          <button
            className="primary"
            type="submit"
            disabled={busy || !name.trim() || !phone.trim()}
          >
            {t.chat.contactSend}
          </button>
        </div>
      </form>
    </Modal>
  );
}
