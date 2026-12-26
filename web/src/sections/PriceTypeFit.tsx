import { t } from "../strings";
import type { PriceKindName, PriceSetup } from "../types";

const p = t.prices;

// Цены прайса и цены клиента по его условиям (D-345). CRM считает заказ клиента по типу из условий:
// в прайсе с другим типом клиент увидел бы чужие цены. Совпали или условий нет — строки нет.
export default function PriceTypeFit(props: {
  setup: PriceSetup;
  // Тип цен из условий клиента и типы этого прайса.
  own: PriceKindName | null | undefined;
  chosen: number[];
  onTake: (id: number) => void;
}) {
  const { own, chosen } = props;
  if (!own || chosen.includes(own.id)) return null;
  const names = props.setup.price_types
    .filter((kind) => chosen.includes(kind.id))
    .map((kind) => kind.name);
  return (
    <div className="price-fits" role="status">
      <p className="notice-warn">{p.otherType(own.name, names)}</p>
      <button className="ghost" type="button" onClick={() => props.onTake(own.id)}>
        {p.takeType}
      </button>
    </div>
  );
}
