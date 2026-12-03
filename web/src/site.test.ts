import { describe, expect, it } from "vitest";
import {
  changeLabel,
  changeValue,
  newProduct,
  numberField,
  pathLabel,
  photoSrc,
  priceText,
  problemMap,
  textGroups,
  uniqueId,
} from "./site";
import type { SiteContent } from "./site";
import { t } from "./strings";

const draft: SiteContent = {
  layout: "palette",
  contacts: { phone: "" },
  company: { name: "AAE" },
  texts: {},
  cats: [{ id: "jam", name: "Повидло", band: "rasp", flow: "drip" }],
  products: [
    {
      id: "rasp",
      cat: "jam",
      name: "Повидло малиновое",
      short: "Малина",
      note: "",
      pack: "ведро",
      kg: 10,
      price: 1250,
      hex: "#a8173b",
      mat: "jam",
      photo: "/media/tex/rasp",
      hidden: false,
      crm: null,
    },
  ],
  tasks: [],
  hits: ["rasp"],
};

describe("раздел «Сайт»", () => {
  it("называет поле ошибки словами", () => {
    expect(pathLabel("contacts.email", draft)).toBe(`Контакты: ${t.siteContacts.email}`);
    expect(pathLabel("texts.meta.title", draft)).toBe(`Тексты: ${t.siteTexts["meta.title"]}`);
    expect(pathLabel("products.0.price", draft)).toBe("Товары: Повидло малиновое: Цена, ₸ за кг");
    expect(pathLabel("hits", draft)).toBe("Хиты");
  });

  it("берёт первую ошибку поля", () => {
    const found = problemMap([
      { path: "contacts.email", code: "bad_email" },
      { path: "contacts.email", code: "too_long" },
    ]);
    expect(found.get("contacts.email")).toBe("bad_email");
  });

  it("делит тексты по макетам", () => {
    const groups = textGroups([
      { key: "a", max: 10, format: "plain", layouts: ["palette", "task"] },
      { key: "b", max: 10, format: "plain", layouts: ["task"] },
    ]);
    expect(groups.map((group) => group.key)).toEqual(["both", "task"]);
  });

  it("даёт новому товару свободный код и прячет его до заполнения", () => {
    expect(uniqueId("item", ["item-1", "item-2"])).toBe("item-3");
    const fresh = newProduct(draft);
    expect(fresh.id).toBe("item-1");
    expect(fresh.cat).toBe("jam");
    expect(fresh.hidden).toBe(true);
  });

  it("показывает фото из CRM, а фото сайта — цветом", () => {
    expect(photoSrc("/m/0123456789abcdef0123456789abcdef")).toBe(
      "/api/v1/site/photos/0123456789abcdef0123456789abcdef",
    );
    expect(photoSrc("/media/tex/rasp")).toBeNull();
    expect(photoSrc("/m/../../etc")).toBeNull();
  });

  it("пишет цену и число из поля", () => {
    expect(priceText(null)).toBe(t.site.noPrice);
    expect(priceText(1250).replace(/\s/g, " ")).toBe("1 250 ₸");
    expect(numberField("")).toBeNull();
    expect(numberField("1 250,5")).toBe(1250.5);
    expect(numberField("дорого")).toBe("дорого");
  });

  it("называет правку агента словами", () => {
    expect(changeLabel("contacts.phone")).toBe(`Контакты: ${t.siteContacts.phone}`);
    expect(changeLabel("products.rasp.note")).toBe("Товары: rasp: Описание");
    expect(changeValue(null)).toBe("—");
    expect(changeValue({ id: "x", name: "Мак" })).toBe("Мак");
    expect(changeValue(["a", "b"])).toBe("a, b");
  });
});
