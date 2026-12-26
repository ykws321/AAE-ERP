import { useContext, useEffect, useState } from "react";
import { Search } from "lucide-react";
import { getJson } from "../api";
import type { Me } from "../api";
import { DOT, formatDate, formatPack } from "../format";
import { validLine } from "../library";
import { fileLook } from "../links";
import { moneyIn } from "../prices";
import { freeText, pricesInList, stockColumns, stockNote } from "../products";
import { t } from "../strings";
import type { Product, ProductPage } from "../types";
import { useDebounced, useList, usePulse } from "../hooks";
import { StartView, useViews, useStartView } from "../nav";
import { useKept } from "../place";
import { Empty, ErrorLine, MoreButton, OnecLate, SectionHead } from "../ui";
import { PairsView, SubstitutesWindow } from "./Demand";

// Товары и цены приходят из 1С. Экран их показывает и не меняет.
// Замены товара задаёт закуп: справочник и РОП (S35, D-141).
export default function Products({ me }: { me: Me }) {
  const canSwap = me.actions.includes("catalog.substitutes");
  const [view, setView] = useStartView("list");
  // Вопросы о парах CRM задаёт раз в сутки. Без числа о них узнавали, только открыв вкладку (T62).
  const [pairs, setPairs] = useState(0);
  useEffect(() => {
    if (!canSwap) return;
    let active = true;
    getJson<{ total: number }>("/api/v1/demand/pairs")
      .then((page) => active && setPairs(page.total))
      .catch(() => undefined); // число — подсказка: об ошибке скажет сам список пар
    return () => {
      active = false;
    };
  }, [canSwap]);
  // «Пары товаров» (S80) видит тот, кто задаёт замены. У остальных 1 представление: колонка
  // раздела не пустая (T62).
  useViews(
    [
      { key: "list", label: t.demand.views.list },
      ...(canSwap
        ? [{ key: "pairs", label: t.demand.views.pairs, count: pairs, alarm: pairs > 0 }]
        : []),
    ],
    view,
    setView,
  );
  if (canSwap && view === "pairs") {
    return (
      <>
        <SectionHead />
        <PairsView onTotal={setPairs} />
      </>
    );
  }
  const canLack = canSwap || me.actions.includes("library.edit");
  return <ProductList canSwap={canSwap} canLack={canLack} />;
}

function ProductList({ canSwap, canLack }: { canSwap: boolean; canLack: boolean }) {
  const [swapping, setSwapping] = useState<Product | null>(null);
  const [text, setText] = useKept("products.text", "");
  const query = useDebounced(text.trim());
  // Чего не хватает товару (T62, круг 70): отбор видит тот, кто ведёт справочник или документы о
  // качестве. Плитка «Товары
  // без цены» в «Качестве данных» открывает его сразу.
  const start = useContext(StartView) ?? "";
  const [lack, setLack] = useKept(
    "products.lack",
    canLack && start in t.products.lacks ? start : "",
  );
  const list = useList<Product, ProductPage>(
    (offset) => getJson<ProductPage>("/api/v1/products", { q: query, lack, offset, limit: 50 }),
    `${query}|${lack}`,
  );
  // Остаток и цена меняются за день: вкладка, которую оставили утром, врёт вечером.
  usePulse(list.reload);
  const total = list.data?.total ?? 0;
  const types = [...(list.data?.price_types ?? []), ...(list.data?.cost_types ?? [])];
  const columns = t.products.columns;
  // Свободный остаток 1С (S04) рядом с фасовкой и ценами: без документов и с документами.
  const stock = list.data ? stockColumns(list.data) : [];
  const note = list.data ? stockNote(list.data) : null;
  const listed = pricesInList(types);

  return (
    <>
      <SectionHead />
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
        {canLack && (
          <select
            value={lack}
            aria-label={t.products.lack}
            onChange={(event) => setLack(event.target.value)}
          >
            <option value="">{t.products.lackAll}</option>
            {Object.entries(t.products.lacks).map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </select>
        )}
        {list.data && <span className="count num">{t.products.count(total)}</span>}
      </div>
      {(list.data?.synced_at || note) && (
        <p className="muted num">
          {[note, list.data?.synced_at && t.products.synced(formatDate(list.data.synced_at))]
            .filter(Boolean)
            .join(" ")}
        </p>
      )}
      <OnecLate what="products" />
      {list.error && <ErrorLine text={list.error} onRetry={list.reload} />}
      {list.data && total === 0 && !query && !lack && (
        <Empty title={t.products.empty} hint={t.products.emptyHint} />
      )}
      {list.data && total === 0 && (query || lack) && <Empty title={t.products.nothingFound} />}
      {list.items.length > 0 && (
        <div
          className={listed ? "rows products listed" : "rows products"}
          role="table"
          aria-label={t.menu.products}
          aria-busy={list.busy}
        >
          <div className="rows-head" role="row">
            <span role="columnheader">{columns.name}</span>
            {[columns.code, columns.unit, columns.pack].map((title) => (
              <span className="cell-fact" role="columnheader" key={title}>
                {title}
              </span>
            ))}
            {[...stock, ...(listed ? [columns.prices] : types)].map((title) => (
              <span role="columnheader" key={title}>
                {title}
              </span>
            ))}
          </div>
          {list.items.map((product) => (
            <div className="row" role="row" key={product.id}>
              <span className="cell-name" role="cell">
                <b>{product.name}</b>
                {/* Узкая таблица и карточка: код, единица и фасовка — строка под именем. */}
                <small className="name-facts num">
                  {[product.code, product.unit, formatPack(product.pack_size, product.pack_unit)]
                    .filter(Boolean)
                    .join(DOT)}
                </small>
                <small>
                  {[
                    product.article,
                    product.other_codes.length > 0
                      ? t.products.otherCodes(product.other_codes)
                      : product.group_name,
                  ]
                    .filter(Boolean)
                    .join(DOT)}
                </small>
                {product.substitutes.length > 0 && (
                  <small title={t.products.substitutes(product.substitutes.map((row) => row.name))}>
                    {t.products.substitutes(product.substitutes.map((row) => row.name))}
                  </small>
                )}
                {product.quality && (
                  <small className={product.quality.expired ? "late-line num" : "num"}>
                    <a
                      className="link"
                      {...fileLook(`/api/v1/library/${product.quality.id}/file`, ".pdf")}
                    >
                      {t.products.quality}
                    </a>{" "}
                    {validLine(product.quality)}
                  </small>
                )}
                {canSwap && (
                  <button className="link" type="button" onClick={() => setSwapping(product)}>
                    {t.demand.edit}
                  </button>
                )}
              </span>
              <span className="cell-fact num" role="cell">
                {product.code}
              </span>
              <span className="cell-fact" role="cell">
                {product.unit}
              </span>
              <span className="cell-fact num" role="cell">
                {formatPack(product.pack_size, product.pack_unit)}
              </span>
              {stock.length > 0 &&
                [product.free_without, product.free_with].map((value, index) => (
                  <span
                    className="cell-stock num"
                    role="cell"
                    data-title={stock[index]}
                    key={stock[index]}
                  >
                    {freeText(value, product.unit)}
                  </span>
                ))}
              {listed && (
                <span className="cell-prices" role="cell">
                  {product.prices.length === 0 && t.products.noPrice}
                  {product.prices.map((price) => (
                    <span className="price-line" key={price.type}>
                      <small>{price.type}</small>
                      <span className="num">{moneyIn(price.value, price.currency)}</span>
                    </span>
                  ))}
                </span>
              )}
              {(listed ? [] : types).map((type) => {
                const price = product.prices.find((item) => item.type === type);
                return (
                  <span
                    className={price ? "cell-price num" : "cell-price num none"}
                    role="cell"
                    data-title={type}
                    key={type}
                  >
                    {price ? moneyIn(price.value, price.currency) : t.products.noPrice}
                  </span>
                );
              })}
            </div>
          ))}
        </div>
      )}
      {list.items.length < total && (
        <MoreButton busy={list.busy} failed={list.failed} onMore={list.more} />
      )}
      {!list.data && !list.error && <p className="muted loading">{t.loading}</p>}
      {swapping && (
        <SubstitutesWindow
          product={swapping}
          onClose={() => setSwapping(null)}
          onSaved={() => {
            setSwapping(null);
            list.reload();
          }}
        />
      )}
    </>
  );
}
