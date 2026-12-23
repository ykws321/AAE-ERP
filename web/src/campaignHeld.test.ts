// Кампания «Идёт», а её номер не отправляет: экран молчал, и человек ждал зря (T62, круг 60).
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const campaign = (id: number, held: boolean) => ({
  id,
  name: `Проба ${id}`,
  segment: "all",
  city: "",
  product: "",
  group: "",
  group_without: "",
  channel_id: id,
  channel: `Номер ${id}`,
  text: "Новая глазурь",
  text_b: "",
  subject: "",
  channel_kind: "whatsapp",
  status: "running",
  held,
  size: 10,
  control_size: 0,
  sent: 2,
  created_by: "Проба",
  created_at: "2026-12-23T05:00:00Z",
  approved_by: "",
  started_at: null,
  finished_at: null,
  actions: [],
});
// Черновик 3: группу «Не берёт» переименовали в 1С, пока он ждал (T62, круг 61).
const draft = {
  ...campaign(3, false),
  status: "draft",
  segment: "white_spot",
  group: "Начинки",
  group_without: "Глазурь",
  actions: ["edit", "launch"],
};
const list = [campaign(1, true), campaign(2, false), draft];

vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    if (path.endsWith("/setup"))
      return Promise.resolve({
        segments: ["all", "white_spot"],
        channels: [],
        groups: ["Начинки", "Какао"],
        stop_line: "",
      });
    const one = list.find((row) => path.endsWith(`/campaigns/${row.id}`));
    if (one) return Promise.resolve(one);
    return Promise.resolve({ items: list, counts: { running: 2 } });
  },
}));

let root: Root;

beforeEach(async () => {
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  const { default: Campaigns } = await import("./sections/Campaigns");
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () => root.render(createElement(Campaigns)));
});

afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

const cards = () => [...document.querySelectorAll<HTMLElement>(".campaign-card")];

test("список помечает только кампанию, чей номер не отправляет", () => {
  expect(cards().map((card) => card.querySelector(".campaign-held")?.textContent)).toEqual([
    t.campaigns.held,
    undefined,
    undefined,
  ]);
});

test("окно называет номер и говорит, где его проверить", async () => {
  await act(async () => cards()[0].click());
  expect(document.querySelector("dialog .notice-warn")?.textContent).toBe(
    t.campaigns.heldHint("Номер 1"),
  );
});

test("номер отправляет: окно не пугает", async () => {
  await act(async () => cards()[1].click());
  expect(document.querySelector("dialog h1, dialog h2")?.textContent).toBe("Проба 2");
  expect(document.querySelector("dialog .notice-warn")).toBeNull();
});

test("правка черновика называет группу, которой в 1С больше нет, а не первую из списка", async () => {
  await act(async () => cards()[2].click());
  const edit = [...document.querySelectorAll<HTMLElement>("dialog button")].find(
    (button) => button.textContent?.trim() === t.campaigns.edit,
  );
  expect(edit).toBeTruthy();
  await act(async () => edit?.click());
  const picked = (label: string) =>
    [...document.querySelectorAll("label")]
      .find((item) => item.textContent?.startsWith(label))
      ?.querySelector("select")?.selectedOptions[0];
  expect(picked(t.campaigns.groupHave)?.textContent).toBe("Начинки");
  expect(picked(t.campaigns.groupWithout)?.textContent).toBe(t.keptOption("Глазурь"));
  expect(picked(t.campaigns.groupWithout)?.disabled).toBe(true);
});
