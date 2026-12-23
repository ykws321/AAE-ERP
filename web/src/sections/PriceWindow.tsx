import { useEffect, useState } from "react";
import { Search } from "lucide-react";
import { getJson } from "../api";
import { priceLine } from "../compose";
import { DOT, formatPack } from "../format";
import { problemText, useAgain, useDebounced } from "../hooks";
import { moneyIn } from "../prices";
import { t } from "../strings";
import type { Product, ProductPage } from "../types";
import { Modal, Reading } from "../ui";

// «+» → Каталог и прайс (S29): несколько товаров с ценой выбранного типа идут строками в поле.
// Цены приходят из 1С. Человек правит текст и отправляет сам (limits.md, п. 6).
export default function PriceWindow(props: {
  onInsert: (block: string) => void;
  onClose: () => void;
}) {
  const [text, setText] = useState("");
  const query = useDebounced(text);
  const [page, setPage] = useState<ProductPage | null>(null);
  const [type, setType] = useState("");
  const [picked, setPicked] = useState<Product[]>([]);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);

  useEffect(() => {
    let active = true;
    getJson<ProductPage>("/api/v1/products", { q: query, limit: 30 })
      .then((data) => {
        if (!active) return;
        setPage(data);
        setError("");
        setType((now) => now || data.price_types[0] || "");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [query, again]);

  function toggle(product: Product) {
    setPicked((rows) =>
      rows.some((row) => row.id === product.id)
        ? rows.filter((row) => row.id !== product.id)
        : [...rows, product],
    );
  }

  // Список: сначала выбранные, потом найденные.
  const rows = [
    ...picked,
    ...(page?.items ?? []).filter((row) => !picked.some((item) => item.id === row.id)),
  ];
  return (
    <Modal title={t.chat.priceTitle} onClose={props.onClose} wide>
      <div className="form">
        <p className="form-hint">{t.chat.priceHint}</p>
        <div className="toolbar price-tools">
          <label className="search">
            <Search aria-hidden="true" />
            <input
              type="search"
              value={text}
              placeholder={t.chat.priceSearch}
              aria-label={t.search}
              onChange={(event) => setText(event.target.value)}
            />
          </label>
          {(page?.price_types.length ?? 0) > 0 && (
            <select
              value={type}
              aria-label={t.chat.priceType}
              title={t.chat.priceType}
              onChange={(event) => setType(event.target.value)}
            >
              {page?.price_types.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          )}
        </div>
        {(error || !page) && <Reading error={error} onRetry={retry} />}
        {page?.items.length === 0 && <p className="muted">{t.chat.priceEmpty}</p>}
        <fieldset className="checks price-list" aria-label={t.chat.priceTitle}>
          {rows.map((product) => {
            const price = product.prices.find((row) => row.type === type);
            return (
              <label key={product.id}>
                <input
                  type="checkbox"
                  checked={picked.some((row) => row.id === product.id)}
                  onChange={() => toggle(product)}
                />
                <span className="price-name">
                  {product.name}
                  <small>
                    {[product.code, formatPack(product.pack_size, product.pack_unit)]
                      .filter(Boolean)
                      .join(DOT)}
                  </small>
                </span>
                <span className="num price-value">
                  {price ? moneyIn(price.value, price.currency) : t.chat.priceNone}
                </span>
              </label>
            );
          })}
        </fieldset>
        {page && page.items.length < page.total && (
          <p className="muted num">{t.listEnd(page.items.length, page.total)}</p>
        )}
        <div className="actions">
          <button className="ghost" type="button" onClick={props.onClose}>
            {t.chat.cancel}
          </button>
          <button
            className="primary"
            type="button"
            disabled={picked.length === 0}
            onClick={() => props.onInsert(picked.map((row) => priceLine(row, type)).join("\n"))}
          >
            {t.chat.priceInsert(picked.length)}
          </button>
        </div>
      </div>
    </Modal>
  );
}
