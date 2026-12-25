import { useContext, useEffect, useState } from "react";
import { getJson } from "../api";
import { nameText } from "../dialogName";
import { DOT, formatPhone } from "../format";
import { problemText, useAgain } from "../hooks";
import { OpenClient } from "../nav";
import { t } from "../strings";
import type { Addressee, Recipient } from "../types";
import { Reading } from "../ui";

const r = t.recipient;
const title = (row: Recipient) =>
  [row.name && nameText(row.name), formatPhone(row.phone)].filter(Boolean).join(DOT);

// Кому уйдёт файл (T62, круг 87). Окна отправки молчали об этом: у клиента директор и бухгалтер,
// а счёт уходил на основной телефон. 1 человек — строка, несколько — выбор. С человеком ещё не
// переписывались, а номеров у сотрудника несколько — здесь же выбирают номер: сервер отвечал
// «Выберите номер», а выбрать было негде (круг 107). Сам номер окно не подставляет.
export default function RecipientField(props: {
  clientId: number;
  value: Addressee;
  onChange: (value: Addressee) => void;
}) {
  const [people, setPeople] = useState<{ client: number; rows: Recipient[] } | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const openClient = useContext(OpenClient);
  const { clientId } = props;

  useEffect(() => {
    let active = true;
    getJson<Recipient[]>("/api/v1/chat/recipients", { client_id: clientId })
      .then((rows) => active && setPeople({ client: clientId, rows }))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [clientId, again]);

  if (people?.client !== clientId) return <Reading error={error} onRetry={retry} />;
  const { rows } = people;
  if (rows.length === 0)
    return (
      <p className="notice-warn">
        {t.errors.no_mobile_phone}{" "}
        {openClient && (
          <button className="link" type="button" onClick={() => openClient(clientId)}>
            {r.openCard}
          </button>
        )}
      </p>
    );
  const { contact_id: picked, channel_id: number } = props.value;
  const numbers = (rows.find((row) => row.id === picked) ?? rows[0]).numbers ?? [];
  return (
    <>
      {rows.length === 1 ? (
        <p className="recipient">
          {r.one} <b>{title(rows[0])}</b>
        </p>
      ) : (
        <label className="field">
          <span>{r.many}</span>
          <select
            value={picked ?? rows[0].id}
            onChange={(event) => props.onChange({ contact_id: Number(event.target.value) })}
          >
            {rows.map((row) => (
              <option key={row.id} value={row.id}>
                {row.is_primary ? r.main(title(row)) : title(row)}
              </option>
            ))}
          </select>
        </label>
      )}
      {numbers.length > 0 && (
        <label className="field">
          <span>{r.number}</span>
          <select
            required
            value={number ?? ""}
            onChange={(event) =>
              props.onChange({ contact_id: picked, channel_id: Number(event.target.value) })
            }
          >
            <option value="" disabled>
              {r.pickNumber}
            </option>
            {numbers.map((row) => (
              <option key={row.id} value={row.id}>
                {row.title}
              </option>
            ))}
          </select>
          <small className="form-hint">{r.numberHint}</small>
        </label>
      )}
    </>
  );
}
