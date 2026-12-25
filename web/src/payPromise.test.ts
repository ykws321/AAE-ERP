// @vitest-environment jsdom
// «Ждём» в «Проверке оплат» (T62, круг 122). Форма открывалась с завтрашним днём и заметкой первой
// загрузки: дописали слово и сохранили — обещание клиента молча переехало, заметка коллеги пропала.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { shiftDay, today } from "./format";
import { PULSE_MS } from "./hooks";
import { StartView } from "./nav";
import Payments from "./sections/Payments";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const net = vi.hoisted(() => ({ row: {} as object, posts: [] as object[] }));
const row = (more: object) => ({
  ...{ id: 1, day: "2026-12-20", order_id: null, order_open: false, number: "001" },
  ...{ client_id: null, client: "Кафе", total: "5000", state: "new", method: "", owner: "" },
  ...{ source: "", wait_until: null, note: "", onec_paid: "0", hint: "", checked_by: "" },
  ...{ checked_at: null, carried: false },
  ...more,
});
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: () =>
    Promise.resolve({
      ...{ day: "2026-12-26", scope: "waiting", rows: [net.row] },
      counts: { new: 0, due: 0, waiting: 1, unpaid: 0, paid: 0 },
    }),
  postJson: (_path: string, body: object) => {
    net.posts.push(body);
    net.row = { ...net.row, ...body };
    return Promise.resolve(net.row);
  },
}));

let root: Root;
beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime("2026-12-26T10:00:00+05:00");
  net.posts = [];
  Element.prototype.scrollIntoView = () => undefined;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.useRealTimers();
});

let turn = 0;
const open = async (more: object) => {
  net.row = row(more);
  turn += 1; // новый экран, а не прежний со старой строкой
  const me = { role: "cashier", menu: ["payments"], actions: ["payments.check"] } as unknown as Me;
  await act(async () =>
    root.render(
      createElement(StartView, { value: "waiting", key: turn }, createElement(Payments, { me })),
    ),
  );
};
const press = (text: string) =>
  act(async () =>
    [...document.querySelectorAll<HTMLButtonElement>(".pay-row button")]
      .find((one) => one.textContent === text)!
      .click(),
  );
const field = (type: string) =>
  document.querySelector<HTMLInputElement>(`.pay-choice input[type=${type}]`)!;
const form = () => [field("date").value, field("text").value];
const save = () =>
  act(async () =>
    document
      .querySelector("form.pay-choice")!
      .dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })),
  );

test("обещанный день стоит в форме: правка заметки его не переносит", async () => {
  await open({ state: "waiting", wait_until: "2026-12-30", note: "звонили" });
  await press(t.payments.markWaiting);
  expect(form()).toEqual(["2026-12-30", "звонили"]);
  await save();
  expect(net.posts).toEqual([{ state: "waiting", wait_until: "2026-12-30", note: "звонили" }]);
});

test("обещания нет или оно прошло: форма предлагает завтра", async () => {
  for (const wait_until of [null, "2026-12-25"]) {
    await open({ state: wait_until ? "waiting" : "new", wait_until });
    await press(t.payments.markWaiting);
    expect(form()[0]).toBe(shiftDay(today(), 1));
    await press(t.payments.markWaiting);
  }
  await open({ state: "waiting", wait_until: "2026-12-26" }); // обещали сегодня: день ещё идёт
  await press(t.payments.markWaiting);
  expect(form()[0]).toBe("2026-12-26");
});

test("коллега поменял день и заметку, пока экран открыт: форма берёт новые", async () => {
  await open({ state: "waiting", wait_until: "2026-12-30", note: "звонили" });
  net.row = row({ state: "waiting", wait_until: "2027-01-05", note: "после праздников" });
  await act(async () => void (await vi.advanceTimersByTimeAsync(PULSE_MS + 1000)));
  await press(t.payments.markWaiting);
  expect(form()).toEqual(["2027-01-05", "после праздников"]);
});
