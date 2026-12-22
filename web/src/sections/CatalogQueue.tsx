import { DOT } from "../format";
import { useState } from "react";
import { getJson, postJson } from "../api";
import { problemText, useList } from "../hooks";
import { useViews, useStartView } from "../nav";
import { t } from "../strings";
import type { Group, GroupPage } from "../types";
import { Empty, ErrorLine, PageHint, SectionHead } from "../ui";
import PriceCheck from "./PriceCheck";

const GROUPS = "/api/v1/products/groups";

// Раздел «Справочник»: лишние коды 1С и сверка с прайсом Excel (T16).
export default function CatalogQueue() {
  const [view, setView] = useStartView("codes");
  useViews(
    ["codes", "price"].map((key) => ({ key, label: t.queue.views[key] })),
    view,
    setView,
  );
  return (
    <>
      <SectionHead />
      {view === "codes" ? <Codes /> : <PriceCheck />}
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
  const [error, setError] = useState("");
  const total = list.data?.total ?? 0;

  async function makeMain(productId: number) {
    setBusy(true);
    setError("");
    try {
      await postJson(`${GROUPS}/main`, { product_id: productId });
      list.reload();
    } catch (problem) {
      setError(problemText(problem));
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
      {error && <ErrorLine text={error} />}
      {!error && list.error && <ErrorLine text={list.error} onRetry={list.reload} />}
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
                    {item.is_main ? (
                      <span className="badge status-active">{t.queue.main}</span>
                    ) : (
                      <button
                        className="link"
                        type="button"
                        disabled={busy}
                        onClick={() => void makeMain(item.id)}
                      >
                        {t.queue.makeMain}
                      </button>
                    )}
                  </span>
                ))}
              </div>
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
