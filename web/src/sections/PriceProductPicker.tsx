import { DOT } from "../format";
import { useState } from "react";
import { Plus, Search } from "lucide-react";
import { getJson } from "../api";
import { useSearch, PICK } from "../hooks";
import { t } from "../strings";
import type { PriceProduct } from "../types";
import { SearchNote, SearchCut } from "../ui";

const p = t.prices;

// Поиск товара каталога: сборка прайса, товары индустрии и строки техкарты.
export default function PriceProductPicker(props: {
  label: string;
  onPick: (product: PriceProduct) => void;
}) {
  const [text, setText] = useState("");
  const search = useSearch(text, (q) => getJson<PriceProduct[]>("/api/v1/prices/products", { q }));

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
      <SearchNote search={search} none={t.lookup.noProduct} />
      {search.rows.length > 0 && (
        <ul className="price-found">
          {search.rows.map((product) => (
            <li key={product.id}>
              <button
                type="button"
                onClick={() => {
                  props.onPick(product);
                  setText("");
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
      <SearchCut search={search} limit={PICK.products} />
    </div>
  );
}
