import { describe, expect, it } from "vitest";
import {
  hasViewsColumn,
  moreGroups,
  pageClass,
  pageTitle,
  RAIL_FIT,
  RAIL_KEY,
  railEntries,
  readRailOpen,
  saveRailOpen,
} from "./shell";

// Меню владельца платформы: 18 разделов, на 1 экран колонки не помещаются.
const OWNER = [
  "console",
  "my_day",
  "chat",
  "clients",
  "orders",
  "products",
  "prices",
  "stock",
  "samples",
  "claims",
  "documents",
  "campaigns",
  "site",
  "reports",
  "catalog_queue",
  "agent",
  "access",
  "audit",
];

function names(menu: string[]) {
  return railEntries(menu).map((entry) => (entry.kind === "section" ? entry.code : entry.key));
}

describe("каркас", () => {
  it("уводит разделы управления в 1 пункт в конце, только если их 2 и больше", () => {
    expect(names(["my_day", "chat", "clients", "agent", "console", "access", "audit"])).toEqual([
      "my_day",
      "chat",
      "clients",
      "admin",
    ]);
    const director = ["my_day", "clients", "reports", "audit"];
    expect(names(director)).toEqual(director);
    expect(railEntries([])).toEqual([]);
  });

  it("сворачивает группы, пока длинное меню не уместится в колонку без прокрутки", () => {
    const entries = railEntries(OWNER);
    expect(entries.length).toBeLessThanOrEqual(RAIL_FIT);
    expect(names(OWNER)).toEqual([
      "my_day",
      "chat",
      "clients",
      "orders",
      "goods",
      "growth",
      "reports",
      "admin",
    ]);
    // Каждый раздел меню доступен: прямо или в группе, ровно 1 раз.
    const codes = entries.flatMap((entry) =>
      entry.kind === "section" ? [entry.code] : entry.codes,
    );
    expect([...codes].sort()).toEqual([...OWNER].sort());
  });

  it("не сворачивает группы, если меню и так помещается", () => {
    const storekeeper = ["my_day", "orders", "stock", "samples", "products", "documents"];
    expect(names(storekeeper)).toEqual(storekeeper);
  });

  it("раскладывает «Все разделы» телефона по тем же группам", () => {
    expect(moreGroups(["reports", "stock", "prices", "site", "audit"])).toEqual([
      { key: "", codes: ["reports"] },
      { key: "goods", codes: ["stock", "prices"] },
      { key: "growth", codes: ["site"] },
      { key: "admin", codes: ["audit"] },
    ]);
    expect(moreGroups(["stock"])).toEqual([{ key: "goods", codes: ["stock"] }]);
  });

  it("называет страницу выбранным представлением, иначе разделом", () => {
    const pick = () => undefined;
    const views = {
      items: [
        { key: "mine", label: "Мои заказы" },
        { key: "all", label: "Все заказы" },
      ],
      current: "all",
      pick,
    };
    expect(pageTitle(views, "Заказы")).toBe("Все заказы");
    expect(pageTitle(null, "Склад")).toBe("Склад");
    expect(pageTitle({ ...views, current: "gone" }, "Заказы")).toBe("Заказы");
  });

  it("ставит «Сообщения» рабочим местом, остальные разделы — в 1 окно раздела", () => {
    expect(pageClass("chat")).toBe("page workspace");
    expect(pageClass("clients")).toBe("page surface");
    expect(pageClass("")).toBe("page surface");
  });

  it("ставит колонку представлений каждому разделу, кроме рабочего места", () => {
    expect(hasViewsColumn("my_day")).toBe(true);
    expect(hasViewsColumn("products")).toBe(true);
    expect(hasViewsColumn("chat")).toBe(false);
    expect(hasViewsColumn("")).toBe(false);
  });

  it("помнит развёрнутую колонку разделов в браузере", () => {
    const data = new Map<string, string>();
    const store = {
      getItem: (key: string) => data.get(key) ?? null,
      setItem: (key: string, value: string) => void data.set(key, value),
    };
    expect(readRailOpen(store)).toBe(false);
    saveRailOpen(store, true);
    expect(data.get(RAIL_KEY)).toBe("1");
    expect(readRailOpen(store)).toBe(true);
    saveRailOpen(store, false);
    expect(readRailOpen(store)).toBe(false);
    // Хранилище запрещено: колонка свёрнута, ошибки нет.
    const broken = {
      getItem: () => {
        throw new Error("denied");
      },
      setItem: () => {
        throw new Error("denied");
      },
    };
    expect(readRailOpen(broken)).toBe(false);
    expect(() => saveRailOpen(broken, true)).not.toThrow();
    expect(readRailOpen(null)).toBe(false);
  });
});
