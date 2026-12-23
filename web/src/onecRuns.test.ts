// Прогон, который CRM не приняла: 1С прислала пусто (D-245). Владелец видит причину и что
// проверить, а не «Прервался» без объяснения.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { expect, test, vi } from "vitest";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const run = (state: string, built: boolean) => ({
  ...{ run: state, connector: "office-pc", started_at: "2026-12-24T05:00:00Z", state, built },
  ...{ finished_at: null, mode: "", requests: null, read_seconds: null, slowest: null },
  ...{ records: null, changes: 0, gone: 0 },
});
const load = { runs: 0, measured: 0, requests: 0, read_seconds: 0, slowest: null };

vi.mock("./api", async (original) => ({
  ...(await original<typeof import("./api")>()),
  getJson: () =>
    Promise.resolve({
      ...{ state: "late", at: null, interval_minutes: 5, slow_limit: null, day: load, week: load },
      ...{ runs: ["refused", "broken", "done"].map((state) => run(state, state === "done")) },
      ...{ warehouses: [], tokens: [] },
    }),
}));

test("пустой ответ 1С: красный значок и подсказка только у своего прогона", async () => {
  const { default: OnecPart } = await import("./sections/OnecPart");
  const root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () => root.render(createElement(OnecPart)));
  const o = t.console.onec;
  const cells = [...document.querySelectorAll(".report-table tbody tr")].map((row) =>
    row.querySelector(`[data-title="${o.columns.state}"]`)!,
  );
  expect(cells.map((cell) => cell.textContent)).toEqual([
    o.states.refused + o.refusedHint,
    o.states.broken,
    o.states.done + o.built,
  ]);
  const red = cells.map((cell) => cell.querySelector(".badge")!.classList.contains("state-failed"));
  expect(red).toEqual([true, true, false]);
  await act(async () => root.unmount());
});
