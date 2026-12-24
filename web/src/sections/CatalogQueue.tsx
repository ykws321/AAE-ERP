import { DOT } from "../format";
import { quantityText } from "../history";
import { useCallback, useEffect, useState } from "react";
import { getJson, postJson } from "../api";
import { problemText, useList } from "../hooks";
import { useViews, useStartView } from "../nav";
import { t } from "../strings";
import type { Group, GroupPage } from "../types";
import { Empty, ErrorLine, FaultLine, PageHint, SectionHead } from "../ui";
import type { Fault } from "../ui";
import PriceCheck from "./PriceCheck";

const GROUPS = "/api/v1/products/groups";

// Раздел «Справочник»: лишние коды 1С и сверка с прайсом Excel (T16).
export default function CatalogQueue() {
  const [view, setView] = useStartView("codes");
  // Сколько ждёт решения в каждом представлении. Решение меняет число, поэтому читаем снова.
  const [waits, setWaits] = useState<{ codes: number; questions: number } | null>(null);
  const [turn, setTurn] = useState(0);
  const changed = useCallback(() => setTurn((value) => value + 1), []);
  useEffect(() => {
    let active = true;
    getJson<{ codes: number; questions: number }>("/api/v1/products/queue")
      .then((data) => active && setWaits(data))
      .catch(() => {
        // Число на вкладке — подсказка: ошибку чтения показывает само представление.
      });
    return () => {
      active = false;
    };
  }, [turn]);
  useViews(
    [
      { key: "codes", label: t.queue.views.codes, count: waits?.codes || null },
      { key: "price", label: t.queue.views.price, count: waits?.questions || null },
    ],
    view,
    setView,
  );
  return (
    <>
      <SectionHead />
      {view === "codes" ? <Codes /> : <PriceCheck onChanged={changed} />}
    </>
  );
}

// Лишние коды: товары, которые 1С хранит под 2 и более кодами.
// CRM не меняет 1С. Человек выбирает главный код и убирает лишние коды в 1С.
function Codes() {
  const list = useList<Group, GroupPage>(
    (offset) => getJson<GroupPage>(GROUPS, { offset, limit: 50 }),
    "all",
  );
  const [busy, setBusy] = useState(false);
  const [fault, setFault] = useState<Fault>(null);
  const total = list.data?.total ?? 0;

  async function makeMain(group: Group, productId: number) {
    setBusy(true);
    setFault(null);
    try {
      await postJson(`${GROUPS}/main`, { product_id: productId });
      list.reload();
    } catch (problem) {
      setFault({ at: String(group.id), text: problemText(problem) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHint text={t.queue.hint} />
      {list.data && total > 0 && (
        <p className="muted num">{t.queue.count(total, list.data.copies)}</p>
      )}
      {list.error && <ErrorLine text={list.error} onRetry={list.reload} />}
      {list.data && total === 0 && <Empty title={t.queue.empty} />}
      {!list.data && !list.error && <p className="muted loading">{t.loading}</p>}
      {list.items.length > 0 && (
        <ul className="groups" aria-busy={busy || list.busy}>
          {list.items.map((group) => (
            <li key={group.id}>
              <div className="group-name">
                <b>{group.name}</b>
                <small>
                  {[group.unit, group.chosen ? t.queue.chosen : ""].filter(Boolean).join(DOT)}
                </small>
              </div>
              <div className="codes">
                {group.items.map((item) => (
                  <span className={item.is_main ? "code main" : "code"} key={item.id}>
                    <span className="num">{item.code}</span>
                    {item.prices > 0 && <small>{t.queue.withPrice}</small>}
                    {/* Остатка нет ни у одного кода — строка ничего не подсказывает. */}
                    {item.stock !== null && group.items.some((row) => Number(row.stock) > 0) && (
                      <small className="num">
                        {Number(item.stock) > 0
                          ? t.queue.stock(quantityText(item.stock))
                          : t.queue.noStock}
                      </small>
                    )}
                    {item.is_main ? (
                      <span className="badge status-active">{t.queue.main}</span>
                    ) : (
                      <button
                        className="link"
                        type="button"
                        disabled={busy}
                        onClick={() => void makeMain(group, item.id)}
                      >
                        {t.queue.makeMain}
                      </button>
                    )}
                  </span>
                ))}
              </div>
              <FaultLine fault={fault} at={String(group.id)} />
            </li>
          ))}
        </ul>
      )}
      {list.items.length < total && (
        <button className="ghost more" type="button" disabled={list.busy} onClick={list.more}>
          {list.busy ? t.loading : t.more}
        </button>
      )}
    </>
  );
}
