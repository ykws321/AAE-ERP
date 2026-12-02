import { describe, expect, it } from "vitest";
import { pageClass, pageTitle, railGroups } from "./shell";

describe("каркас", () => {
  it("уводит разделы управления в 1 пункт, только если их 2 и больше", () => {
    const owner = ["my_day", "chat", "clients", "agent", "console", "access", "audit"];
    expect(railGroups(owner)).toEqual({
      main: ["my_day", "chat", "clients"],
      admin: ["agent", "console", "access", "audit"],
    });
    const director = ["my_day", "clients", "reports", "audit"];
    expect(railGroups(director)).toEqual({ main: director, admin: [] });
    expect(railGroups([])).toEqual({ main: [], admin: [] });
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

  it("ставит «Сообщения» во всю высоту без карточки, остальные разделы — в карточку", () => {
    expect(pageClass("chat")).toBe("page workspace");
    expect(pageClass("clients")).toBe("page surface");
    expect(pageClass("")).toBe("page surface");
  });
});
