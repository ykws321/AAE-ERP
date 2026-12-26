import { useId, useState } from "react";
import type { ReactNode } from "react";
import { Check, Truck } from "lucide-react";
import { DOT, shiftDay, today } from "../format";
import { placeHref } from "../links";
import { shipDay, shipLate, shipPlace } from "../orders";
import { t } from "../strings";
import type { Order } from "../types";
import { LongText } from "../ui";
import OutLink from "./OutLink";

const s = t.orders.shipping;
const WAYS = ["delivery", "pickup"] as const;

// Когда и куда везти заказ (T75): строка над товарами. Склад читает её раньше сборки.
// onEdit — у того, кто ведёт заказ, пока товар не уехал.
export function ShipLine({ order, onEdit }: { order: Order; onEdit?: () => void }) {
  const [day, place] = [shipDay(order), shipPlace(order)];
  if (!day && !place && !onEdit) return null;
  const text = [day || (onEdit && s.noDay), place || (day && s.noPlace)].filter(Boolean).join(DOT);
  // Адрес — последнее слово строки, и он открывает карту.
  const address = order.ship_way === "delivery" ? order.ship_to : "";
  return (
    <p className={shipLate(order) ? "order-note ship-line late" : "order-note ship-line"}>
      <Truck aria-hidden="true" />
      <span>
        {day || place ? text.slice(0, text.length - address.length) : s.none}
        <OutLink href={placeHref(order.client_city, address)}>{address}</OutLink>
      </span>
      {onEdit && (
        <button className="link" type="button" onClick={onEdit}>
          {day || place ? s.edit : s.set}
        </button>
      )}
    </p>
  );
}

// Форма дня и места. Способ и адрес CRM берёт из прошлого заказа, адрес — ещё из карточки клиента.
export function ShipForm(props: {
  order: Order;
  busy: boolean;
  failed: ReactNode;
  onSave: (body: object) => Promise<void>;
}) {
  const { order } = props;
  const [day, setDay] = useState(order.ship_on ?? "");
  const [way, setWay] = useState(order.ship_way || "delivery");
  const [place, setPlace] = useState(order.ship_to || order.places[0] || "");
  const list = useId();
  return (
    <form
      className="form"
      onSubmit={(event) => {
        event.preventDefault();
        void props.onSave({ ship_on: day || null, way, place });
      }}
    >
      <p className="muted">{s.hint}</p>
      <label className="field">
        <span>{s.day}</span>
        <input
          type="date"
          // Прежний день мог пройти: форма его показывает, а новый — от сегодня.
          min={order.ship_on && order.ship_on < today() ? order.ship_on : today()}
          max={shiftDay(today(), 180)}
          value={day}
          onChange={(event) => setDay(event.target.value)}
        />
      </label>
      <div className="field">
        <span id={`${list}-way`}>{s.way}</span>
        <span className="switch" role="group" aria-labelledby={`${list}-way`}>
          {WAYS.map((code) => (
            <button
              key={code}
              type="button"
              aria-pressed={way === code}
              onClick={() => setWay(code)}
            >
              {t.orderWays[code]}
            </button>
          ))}
        </span>
      </div>
      {way === "delivery" && (
        <label className="field">
          <span>{s.address}</span>
          <LongText
            line
            required
            limit={300}
            list={list}
            autoComplete="off"
            value={place}
            onChange={(event) => setPlace(event.target.value)}
          />
          <datalist id={list}>
            {order.places.map((item) => (
              <option key={item} value={item} />
            ))}
          </datalist>
        </label>
      )}
      {props.failed}
      <div className="actions">
        <button className="primary compact" type="submit" disabled={props.busy}>
          <Check aria-hidden="true" />
          {props.busy ? t.saving : t.save}
        </button>
      </div>
    </form>
  );
}
