import { DOT } from "../format";
import { useEffect, useState } from "react";
import { Plus, Search } from "lucide-react";
import { getJson } from "../api";
import { useDebounced } from "../hooks";
import { t } from "../strings";
import type { PriceProduct } from "../types";

const p = t.prices;

// Поиск товара каталога: сборка прайса, товары индустрии и строки техкарты.
export default function PriceProductPicker(props: {
  label: string;
  onPick: (product: PriceProduct) => void;
}) {
  const [text, setText] = useState("");
  const query = useDebounced(text.trim());
  const [found, setFound] = useState<PriceProduct[]>([]);

  useEffect(() => {
    if (query.length < 2) return;
    let active = true;
    getJson<PriceProduct[]>("/api/v1/prices/products", { q: query })
      .then((rows) => active && setFound(rows))
      .catch(() => active && setFound([]));
    return () => {
      active = false;
    };
  }, [query]);

  return (
    <div className="price-picker">
      <label className="search">
        <Search aria-hidden="true" />
        <input
          type="search"
          value={text}
          placeholder={p.productSearch}
          aria-label={props.label}
          onChange={(event) => setText(event.target.value)}
        />
      </label>
      {query.length >= 2 && found.length > 0 && (
        <ul className="price-found">
          {found.map((product) => (
            <li key={product.id}>
              <button
                type="button"
                onClick={() => {
                  props.onPick(product);
                  setText("");
                  setFound([]);
                }}
              >
                <Plus aria-hidden="true" />
                <span>
                  <b>{product.name}</b>
                  <small className="num">
                    {[product.code, product.group].filter(Boolean).join(DOT)}
                  </small>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
