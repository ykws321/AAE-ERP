// Раскрытое под кнопкой видно сразу (T62, круг 42): на телефоне способы оплаты открывались под
// нижним меню, и казалось, что «Оплачено» не сработало.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import appCss from "./App.css?raw";
import sectionsCss from "./sections.css?raw";
import { useReveal } from "./hooks";
import Payments from "./sections/Payments";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const row = {
  ...{ id: 5, day: "2026-12-22", order_id: null, order_open: false, number: "7" },
  ...{ client_id: null, client: "Проба", total: "100.00", state: "new", method: "" },
  ...{ source: "", wait_until: null, note: "", onec_paid: "0.00", hint: "", owner: "" },
  ...{ checked_by: "", checked_at: null, carried: false },
};
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: () =>
    Promise.resolve({
      scope: "day",
      rows: [row],
      counts: { new: 1, due: 0, paid: 0, waiting: 0, unpaid: 0 },
    }),
}));

let root: Root;
const seen: [Element, unknown][] = [];
beforeEach(() => {
  seen.length = 0;
  Element.prototype.scrollIntoView = function (how) {
    seen.push([this, how]);
  };
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

const press = async (label: string) => {
  const button = [...document.querySelectorAll("button")].find((b) => b.textContent === label)!;
  await act(async () => button.click());
};

test("способы оплаты и срок ожидания прокручиваются в видимое место", async () => {
  const me = { menu: [], actions: ["payments.check"] } as unknown as Me;
  await act(async () => root.render(createElement(Payments, { me })));
  expect(seen).toHaveLength(0);
  for (const label of [t.payments.markPaid, t.payments.markWaiting]) {
    await press(label);
    expect(document.querySelector(".pay-choice")).not.toBeNull();
    expect(seen.at(-1)).toEqual([document.querySelector(".pay-row"), { block: "nearest" }]);
  }
  expect(seen).toHaveLength(2);
  // Строка закрылась — экран стоит на месте.
  await press(t.payments.markWaiting);
  expect(document.querySelector(".pay-choice")).toBeNull();
  expect(seen).toHaveLength(2);
});

test("первая строка списка с номером 0 тоже раскрыта", async () => {
  const Probe = ({ open }: { open: number | null }) =>
    createElement("p", { ref: useReveal<HTMLParagraphElement>(open) });
  await act(async () => root.render(createElement(Probe, { open: null })));
  expect(seen).toHaveLength(0);
  await act(async () => root.render(createElement(Probe, { open: 0 })));
  expect(seen).toHaveLength(1);
});

test("каждая раскрываемая строка списка зовёт общую прокрутку", () => {
  const files = import.meta.glob<string>("./sections/*.tsx", {
    query: "?raw",
    import: "default",
    eager: true,
  });
  const rows = Object.entries(files).filter(([, code]) => /aria-expanded=\{open\b/.test(code));
  expect(rows.map(([file]) => file).sort()).toEqual([
    "./sections/Audit.tsx",
    "./sections/Payments.tsx",
    "./sections/Site.tsx",
  ]);
  for (const [file, code] of rows) {
    const lists = code.match(/<li[^>]*?\sref=\{/g) ?? [];
    expect([file, lists.length]).toEqual([file, file.includes("Site") ? 2 : 1]);
  }
});

// Поле окна уходило под полосу кнопок, меню телефона вставало над клавиатурой (T62, круг 56).
test("поле, в которое печатают, видно: место под кнопки окна, меню над клавиатурой скрыто", () => {
  const bodies = [...sectionsCss.matchAll(/\.modal-body \{([^}]*)\}/g)].map(([, rule]) => rule);
  const pads = bodies.flatMap((rule) => rule.match(/scroll-padding[^;]*/g) ?? []);
  expect(pads).toEqual(["scroll-padding: 8px 0 88px", "scroll-padding-bottom: 132px"]);
  const typing = appCss.slice(appCss.indexOf("(max-width: 500px) and (max-height: 560px)"));
  const [, who, rule] = /\.shell:has\(([^{]*?)\)\s*\.tabbar \{([^}]*)\}/.exec(typing)!;
  expect(rule).toContain("display: none");
  expect(who).toContain("textarea:focus");
  expect(who).toMatch(/input:not\(\[type="checkbox"\][^)]*\):focus/);
});

test("прокрутка на телефоне оставляет место под верхнюю строку и меню", () => {
  const phone = appCss.slice(appCss.indexOf("Каркас: телефон"));
  const frame = phone.match(/\.shell,\s*\.shell\.has-views \{([^}]*)\}/)![1];
  expect(frame.replace(/\s+/g, " ")).toContain(
    "scroll-padding: calc(var(--topbar-h) + 8px) 0 calc(88px + env(safe-area-inset-bottom));",
  );
});
