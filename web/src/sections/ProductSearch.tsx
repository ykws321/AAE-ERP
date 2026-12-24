import { useState } from "react";
import { Plus, Search } from "lucide-react";
import { getJson } from "../api";
import { useSearch, PICK } from "../hooks";
import { t } from "../strings";
import type { Product, ProductPage } from "../types";
import { SearchCut, SearchNote } from "../ui";

const c = t.claims;

// Выбор 1 товара каталога: претензия и запись в лист ожидания.
export default function ProductSearch(props: {
  nested?: boolean;
  value: { name: string } | null | undefined;
  onPick: (row: Product | null) => void;
}) {
  const [text, setText] = useState("");
  const search = useSearch<Product>(text, (q) =>
    getJson<ProductPage>("/api/v1/products", { q, limit: PICK.few }).then((page) => page.items),
  );

  return (
    <div className="field">
      {!props.nested && c.product}
      <b>{props.value?.name ?? c.noProduct}</b>
      <label className="search">
        <Search aria-hidden="true" />
        <input
          type="search"
          value={text}
          placeholder={c.findProduct}
          aria-label={c.findProduct}
          onChange={(event) => setText(event.target.value)}
        />
      </label>
      <SearchNote search={search} none={t.lookup.noProduct} />
      {search.rows.length > 0 && (
        <div className="product-picks">
          {search.rows.map((row) => (
            <button
              key={row.id}
              type="button"
              className="ghost with-icon"
              onClick={() => {
                props.onPick(row);
                setText("");
              }}
            >
              <Plus aria-hidden="true" />
              {row.name}
            </button>
          ))}
        </div>
      )}
      <SearchCut search={search} limit={PICK.few} />
    </div>
  );
}
