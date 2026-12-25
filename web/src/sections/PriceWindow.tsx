import { useEffect, useState } from "react";
import { Search } from "lucide-react";
import { ApiError, getJson } from "../api";
import { priceLine } from "../compose";
import { DOT, formatPack } from "../format";
import { problemText, useAgain, useDebounced } from "../hooks";
import { moneyIn } from "../prices";
import { t } from "../strings";
import type { PriceKindName, Product, ProductPage } from "../types";
import { ErrorLine, Modal, Reading } from "../ui";

// «+» → Каталог и прайс (S29): несколько товаров с ценой выбранного типа идут строками в поле.
// Цены приходят из 1С. Человек правит текст и отправляет сам (limits.md, п. 6).
export default function PriceWindow(props: {
  dialogId: number;
  onInsert: (block: string) => void;
  onClose: () => void;
}) {
  const { dialogId } = props;
  const [text, setText] = useState("");
  const query = useDebounced(text);
  const [page, setPage] = useState<ProductPage | null>(null);
  const [type, setType] = useState("");
  // Тип цен из условий клиента (D-345): список открывается на нём, а не на первом типе 1С.
  const [own, setOwn] = useState<string | null>(null);
  // Условия не прочитались: окно говорит это, а не встаёт молча на первый тип 1С (T62, круг 123).
  const [ownLost, setOwnLost] = useState("");
  const [ownAgain, readOwn] = useAgain(setOwnLost);
  const [picked, setPicked] = useState<Product[]>([]);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);

  useEffect(() => {
    let active = true;
    getJson<{ price_type: PriceKindName | null }>(`/api/v1/prices/dialogs/${dialogId}/type`)
      .then((data) => active && setOwn(data.price_type?.name ?? ""))
      .catch((problem) => {
        if (!active) return;
        setOwn("");
        // Раздел «Прайс» человеку закрыт: тип цен он выберет сам, повтор ничего не даст.
        const closed = problem instanceof ApiError && problem.status === 403;
        setOwnLost(closed ? "" : t.chat.ownTypeLost);
      });
    return () => {
      active = false;
    };
  }, [dialogId, ownAgain]);

  useEffect(() => {
    let active = true;
    getJson<ProductPage>("/api/v1/products", { q: query, limit: 30 })
      .then((data) => {
        if (!active) return;
        setPage(data);
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [query, again]);

  // Выбор человека — первый, затем условия клиента, затем первый тип 1С.
  const types = page?.price_types ?? [];
  const shownType = type || (own && types.includes(own) ? own : (types[0] ?? ""));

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
    ...((own !== null && page?.items) || []).filter(
      (row) => !picked.some((item) => item.id === row.id),
    ),
  ];
  return (
    <Modal title={t.chat.priceTitle} onClose={props.onClose} wide unsaved={picked.length > 0}>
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
              value={shownType}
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
        {own && types.includes(own) && (
          <p className={shownType === own ? "muted" : "notice-warn"}>{t.chat.ownType(own)}</p>
        )}
        {ownLost && <ErrorLine text={ownLost} onRetry={readOwn} />}
        {(error || !page || own === null) && <Reading error={error} onRetry={retry} />}
        {page?.items.length === 0 && <p className="muted">{t.chat.priceEmpty}</p>}
        <fieldset className="checks price-list" aria-label={t.chat.priceTitle}>
          {rows.map((product) => {
            const price = product.prices.find((row) => row.type === shownType);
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
            onClick={() =>
              props.onInsert(picked.map((row) => priceLine(row, shownType)).join("\n"))
            }
          >
            {t.chat.priceInsert(picked.length)}
          </button>
        </div>
      </div>
    </Modal>
  );
}
