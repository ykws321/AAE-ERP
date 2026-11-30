import { useState } from "react";
import type { CSSProperties } from "react";
import { Search } from "lucide-react";
import { getJson } from "../api";
import { formatDate, formatMoney, formatPack } from "../format";
import { t } from "../strings";
import type { Product, ProductPage } from "../types";
import { useDebounced, useList } from "../hooks";
import { Empty, ErrorLine } from "../ui";

// Товары и цены приходят из 1С. Экран их показывает и не меняет.
export default function Products() {
  const [text, setText] = useState("");
  const query = useDebounced(text.trim());
  const list = useList<Product, ProductPage>(
    (offset) => getJson<ProductPage>("/api/v1/products", { q: query, offset, limit: 50 }),
    query,
  );
  const total = list.data?.total ?? 0;
  const types = list.data?.price_types ?? [];
  const columns = t.products.columns;

  return (
    <>
      <div className="section-head">
        <h1>{t.menu.products}</h1>
      </div>
      <div className="toolbar">
        <label className="search">
          <Search aria-hidden="true" />
          <input
            type="search"
            value={text}
            placeholder={t.products.searchHint}
            aria-label={t.search}
            onChange={(event) => setText(event.target.value)}
          />
        </label>
        {list.data && <span className="count num">{t.products.count(total)}</span>}
      </div>
      {list.data?.synced_at && (
        <p className="muted num">{t.products.synced(formatDate(list.data.synced_at))}</p>
      )}
      {list.error && <ErrorLine text={list.error} onRetry={list.reload} />}
      {list.data && total === 0 && !query && (
        <Empty title={t.products.empty} hint={t.products.emptyHint} />
      )}
      {list.data && total === 0 && query && <Empty title={t.products.nothingFound} />}
      {list.items.length > 0 && (
        <div
          className="rows products"
          role="table"
          aria-label={t.menu.products}
          aria-busy={list.busy}
          style={{ "--price-columns": types.length } as CSSProperties}
        >
          <div className="rows-head" role="row">
            {[columns.name, columns.code, columns.unit, columns.pack, ...types].map((title) => (
              <span role="columnheader" key={title}>
                {title}
              </span>
            ))}
          </div>
          {list.items.map((product) => (
            <div className="row" role="row" key={product.id}>
              <span className="cell-name" role="cell">
                <b>{product.name}</b>
                <small>
                  {[
                    product.article,
                    product.other_codes.length > 0
                      ? t.products.otherCodes(product.other_codes)
                      : product.group_name,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              </span>
              <span className="cell-code num" role="cell">
                {product.code}
              </span>
              <span className="cell-unit" role="cell">
                {product.unit}
              </span>
              <span className="cell-pack num" role="cell">
                {formatPack(product.pack_size, product.pack_unit)}
              </span>
              {types.map((type) => {
                const price = product.prices.find((item) => item.type === type);
                return (
                  <span className="cell-price num" role="cell" data-title={type} key={type}>
                    {price ? `${formatMoney(price.value)} ${price.currency}` : t.products.noPrice}
                  </span>
                );
              })}
            </div>
          ))}
        </div>
      )}
      {list.items.length < total && (
        <button className="ghost more" type="button" disabled={list.busy} onClick={list.more}>
          {list.busy ? t.loading : t.more}
        </button>
      )}
      {!list.data && !list.error && <p className="muted">{t.loading}</p>}
    </>
  );
}
