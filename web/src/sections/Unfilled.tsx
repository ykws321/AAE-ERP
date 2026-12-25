import { Fragment, useId, useRef, useState } from "react";
import type { ReactNode } from "react";
import { getJson, postJson } from "../api";
import { DOT } from "../format";
import { refusal, useCardClosed, useLeft, useList } from "../hooks";
import { t } from "../strings";
import { windowSaved } from "../typed";
import type { Client, UnfilledPage } from "../types";
import { ErrorLine, FaultLine, Modal, NoteLine, TextField, WordList } from "../ui";
import type { Fault } from "../ui";
import ClientName from "./ClientName";
import PhoneLink from "./PhoneLink";

const u = t.unfilled;

type Facts = Pick<Client, "city" | "activity">;
const lacks = (facts: Facts) => !facts.city || !facts.activity;

// Карточки без города или деятельности (T62, круг 115): строка — клиент, 2 поля и «Сохранить».
// Записанная строка стоит на месте: опечатку правят тут же.
export default function Unfilled({ onClose }: { onClose: (changed: boolean) => void }) {
  const list = useList<Client, UnfilledPage>(
    (offset) => getJson<UnfilledPage>("/api/v1/clients/unfilled", { offset, limit: 20 }),
    "open",
  );
  const [left, count] = useLeft(list.data);
  const [changed, setChanged] = useState(false);
  const cities = useId();
  const activities = useId();
  useCardClosed(list.reload);

  return (
    <Modal title={u.title} wide sticky onClose={() => onClose(changed)}>
      <p className="muted hint">{u.hint}</p>
      <div className="pairs-bar">
        <span className="num">{list.data ? u.left(left) : list.error ? "" : t.loading}</span>
      </div>
      {list.error && <ErrorLine text={list.error} onRetry={list.reload} />}
      {list.data && list.items.length === 0 && <p className="muted">{u.empty}</p>}
      <WordList id={cities} words={list.data?.cities ?? []} />
      <WordList id={activities} words={list.data?.activities ?? []} />
      <ul className="pairs" aria-busy={list.busy}>
        {list.items.map((client) => (
          <Row
            key={client.id}
            client={client}
            cities={cities}
            activities={activities}
            onSaved={(by) => {
              setChanged(true);
              count(by);
            }}
          />
        ))}
      </ul>
      {list.items.length > 0 && list.items.length < (list.data?.total ?? 0) && (
        <button className="ghost more" type="button" disabled={list.busy} onClick={list.more}>
          {list.busy ? t.loading : t.more}
        </button>
      )}
    </Modal>
  );
}

function Row(props: {
  client: Client;
  cities: string;
  activities: string;
  // На сколько изменилось число незаполненных: −1, 0 или 1.
  onSaved: (by: number) => void;
}) {
  const { client } = props;
  const [kept, setKept] = useState<Facts>({ city: client.city, activity: client.activity });
  const [city, setCity] = useState(kept.city);
  const [activity, setActivity] = useState(kept.activity);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [fault, setFault] = useState<Fault>(null);
  const row = useRef<HTMLLIElement>(null);
  // Карточку открыли из строки и дополнили там: строка берёт новое, набранное здесь цело.
  const [seen, setSeen] = useState(client);
  if (seen !== client) {
    setSeen(client);
    setKept({ city: client.city, activity: client.activity });
    if (city.trim() === kept.city) setCity(client.city);
    if (activity.trim() === kept.activity) setActivity(client.activity);
  }
  // Правка шлёт только изменённое поле: соседнее мог заполнить другой человек (D-236).
  const edits: Partial<Facts> = {
    ...(city.trim() !== kept.city ? { city: city.trim() } : {}),
    ...(activity.trim() !== kept.activity ? { activity: activity.trim() } : {}),
  };
  const dirty = Object.keys(edits).length > 0;
  const phone = client.contacts[0]?.phone;
  // Кто пишет с этого номера: по имени клиента вспоминают.
  const about: ReactNode[] = [
    client.contact_person === client.name ? "" : client.contact_person,
    phone && <PhoneLink phone={phone} />,
    client.manager_name || client.owner_name,
  ].filter(Boolean);

  async function save() {
    setBusy(true);
    setFault(null);
    try {
      const next = await postJson<Client>(`/api/v1/clients/${client.id}`, edits);
      setKept({ city: next.city, activity: next.activity });
      setCity(next.city);
      setActivity(next.activity);
      setSaved(true);
      windowSaved(row.current);
      props.onSaved(Number(lacks(next)) - Number(lacks(kept)));
    } catch (problem) {
      setFault(refusal("save", problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <li ref={row}>
      <form
        className="form unfilled"
        onSubmit={(event) => {
          event.preventDefault();
          if (dirty && !busy) void save();
        }}
      >
        <div className="buyer-head">
          <b>
            <ClientName id={client.id} name={client.name} />
          </b>
          {/* Чего не помнят, то спрашивают: номер — ссылка, с телефона по нажатию звонят. */}
          <small>
            {about.map((part, at) => (
              <Fragment key={at}>
                {at > 0 && DOT}
                {part}
              </Fragment>
            ))}
          </small>
        </div>
        <div className="pair">
          <TextField
            label={t.clients.columns.city}
            value={city}
            onChange={setCity}
            list={props.cities}
          />
          <TextField
            label={t.clients.card.activity}
            value={activity}
            onChange={setActivity}
            list={props.activities}
          />
        </div>
        <FaultLine fault={fault} at="save" />
        {(dirty || busy) && (
          <div className="buyer-actions">
            <button className="ghost" type="submit" disabled={busy}>
              {u.save}
            </button>
          </div>
        )}
        {saved && !dirty && !busy && <NoteLine note={{ ok: true, text: u.saved }} />}
      </form>
    </li>
  );
}
