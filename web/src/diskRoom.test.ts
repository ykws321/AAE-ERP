// Место на диске (D-246): владелец видит беду в «Моём дне» и переходит в консоль, а карточка
// консоли называет свободное место всегда.
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { formatMoment } from "./format";
import { MenuCodes, OpenSection } from "./nav";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const GB = 1024 ** 3;
const answers = vi.hoisted(() => ({}) as Record<string, unknown>);
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    const key = Object.keys(answers).find((end) => path.endsWith(end));
    return key ? Promise.resolve(answers[key]) : new Promise(() => undefined);
  },
}));

let root: Root;
const opened: unknown[][] = [];
const show = async (load: () => Promise<{ default: unknown }>, props: object, menu: string[]) => {
  const screen = createElement((await load()).default as ComponentType<object>, props);
  const open = (...place: unknown[]) => void opened.push(place);
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () =>
    root.render(
      createElement(
        MenuCodes,
        { value: menu },
        createElement(OpenSection, { value: open }, screen),
      ),
    ),
  );
};
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

test("«Мой день»: строка о месте ведёт в «Состояние» консоли, без беды строки нет", async () => {
  const me = { id: 1, role: "platform_owner", menu: ["my_day", "console"], actions: [] };
  const day = () => import("./sections/MyDay");
  answers["/today"] = { sales: false, troubles: [{ kind: "disk", free: 12 * GB, at: null }] };
  await show(day, { me: me as unknown as Me }, me.menu);
  const line = document.querySelector(".alert-line")!;
  expect(line.textContent).toContain(t.roleDay.diskLow("12,0\u00a0ГБ"));
  await act(async () => line.querySelector("button")!.click());
  expect(opened).toEqual([["console", "health"]]);
  await act(async () => root.unmount());
  // Сертификат чинят не в консоли: ссылки туда нет.
  answers["/today"] = { sales: false, troubles: [{ kind: "certificate", free: null, at: null }] };
  await show(day, { me: me as unknown as Me }, me.menu);
  expect(document.querySelector(".alert-line button")).toBeNull();
  await act(async () => root.unmount());
  answers["/today"] = { sales: false, troubles: [] };
  await show(day, { me: me as unknown as Me }, me.menu);
  expect(document.querySelector(".alert-line")).toBeNull();
});

test("консоль: место на диске видно всегда, красным и с советом — когда его мало", async () => {
  const state = {
    ...{ state: "ok", finished_at: null, error: "", last_ok_at: null, last_ok_name: "" },
    ...{ size: 0, copies: 1, keep: 14 },
  };
  for (const low of [false, true]) {
    answers["/console/backup"] = { ...state, disk: { free: 19 * GB, total: 100 * GB, low } };
    await show(() => import("./sections/Console"), { me: { menu: ["console"] } }, ["console"]);
    const row = [...document.querySelectorAll(".keys li")].find((item) =>
      item.textContent!.includes(t.console.disk),
    )!;
    expect(row.querySelector("small")!.textContent).toBe(
      t.console.diskRoom("19,0\u00a0ГБ", "100,0\u00a0ГБ"),
    );
    const badge = row.querySelector(".badge")!;
    expect(badge.className).toBe(`badge ${low ? "state-failed" : "state-working"}`);
    expect(badge.textContent).toBe(low ? t.console.diskLow : t.console.diskEnough);
    const advice = [...row.closest("section")!.querySelectorAll(".error")];
    expect(advice.map((item) => item.textContent!.trim())).toEqual(
      low ? [t.roleDay.diskLow("19,0\u00a0ГБ")] : [],
    );
    if (!low) await act(async () => root.unmount());
  }
});

test("консоль называет каждый простой CRM; простоев нет — строки нет", async () => {
  const jobs = {
    ...{ worker_alive: true, worker_seen_at: null, queued: 0, running: 0, failed_day: 0 },
    last_failed: [],
  };
  const stood = { since: "2026-12-20T04:34:00Z", until: "2026-12-20T12:34:00Z" };
  for (const rows of [undefined, [], [stood]]) {
    answers["/console/jobs"] = { ...jobs, stood: rows };
    await show(() => import("./sections/Console"), { me: { menu: ["console"] } }, ["console"]);
    const text = document.body.textContent!;
    expect(text).toContain(t.console.workerOn);
    expect(text.includes(t.console.stood)).toBe(!!rows?.length);
    if (rows?.length)
      expect(text).toContain(
        t.console.stoodRow(formatMoment(stood.since), formatMoment(stood.until)),
      );
    if (rows?.length !== 1) await act(async () => root.unmount());
  }
});
