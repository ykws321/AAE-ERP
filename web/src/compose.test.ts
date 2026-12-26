import { describe, expect, it } from "vitest";
import {
  textLimit,
  addFiles,
  EMOJI,
  fileGroup,
  insertAt,
  insertBlock,
  MAX_FILES,
  priceLine,
  REACTIONS,
} from "./compose";

describe("вставка в текст", () => {
  it("ставит кусок на место курсора и выделения", () => {
    expect(insertAt("Добрый день", 7, 7, "🙂 ")).toEqual({ text: "Добрый 🙂 день", caret: 10 });
    expect(insertAt("Мука есть", 5, 9, "будет")).toEqual({ text: "Мука будет", caret: 10 });
    expect(insertAt("", 0, 0, "👍")).toEqual({ text: "👍", caret: 2 });
  });

  it("курсор за пределами текста: кусок встаёт в начало или в конец", () => {
    expect(insertAt("ок", 99, 120, "!")).toEqual({ text: "ок!", caret: 3 });
    expect(insertAt("ок", -5, -1, "!")).toEqual({ text: "!ок", caret: 1 });
    expect(insertAt("abc", 2, 1, "X")).toEqual({ text: "abXc", caret: 3 });
  });
});

const file = (name: string, size = 10, lastModified = 1, type = "") => ({
  name,
  size,
  lastModified,
  type,
});

describe("файлы к отправке", () => {
  it("знает вид файла по типу и по имени", () => {
    expect(fileGroup(file("a.bin", 1, 1, "image/jpeg"))).toBe("image");
    expect(fileGroup(file("Прайс.JPG"))).toBe("image");
    expect(fileGroup(file("ролик.mp4"))).toBe("video");
    expect(fileGroup(file("запись.ogg"))).toBe("audio");
    expect(fileGroup(file("прайс.pdf", 1, 1, "application/pdf"))).toBe("doc");
    expect(fileGroup(file("jpg.pdf"))).toBe("doc");
  });

  it("не берёт тот же файл дважды и не больше 10 файлов", () => {
    const first = addFiles([], [file("a.pdf"), file("a.pdf"), file("b.pdf")]);
    expect(first.files.map((row) => row.name)).toEqual(["a.pdf", "b.pdf"]);
    expect(first.dropped).toBe(0);
    // Тот же файл с другим размером — другой файл.
    expect(addFiles(first.files, [file("a.pdf", 11)]).files).toHaveLength(3);
    const many = Array.from({ length: 12 }, (_, index) => file(`${index}.jpg`));
    const full = addFiles(first.files, many);
    expect(full.files).toHaveLength(MAX_FILES);
    expect(full.dropped).toBe(4);
  });

  it("эмодзи и реакции без повторов", () => {
    expect(new Set(EMOJI).size).toBe(EMOJI.length);
    expect(REACTIONS).toEqual(["👍", "❤️", "😂", "😮", "😢", "🙏"]);
  });
});

describe("строки прайса", () => {
  const flour = {
    name: "Мука высший сорт (50кг)",
    unit: "мешок",
    prices: [
      { type: "Опт", value: "12500.00", currency: "тг" },
      { type: "Розница", value: "13999.50", currency: "тг" },
    ],
  };

  it("цена выбранного типа с единицей", () => {
    expect(priceLine(flour, "Опт")).toBe("Мука высший сорт (50кг) — 12\u00a0500\u00a0тг за мешок");
    expect(priceLine(flour, "Розница")).toBe(
      "Мука высший сорт (50кг) — 13\u00a0999,50\u00a0тг за мешок",
    );
    expect(priceLine({ ...flour, unit: "" }, "Опт")).toBe(
      "Мука высший сорт (50кг) — 12\u00a0500\u00a0тг",
    );
  });

  it("код валюты 1С клиент видит знаком", () => {
    const row = {
      name: "Мак",
      unit: "кг",
      prices: [{ type: "Опт", value: "3100", currency: "KZT" }],
    };
    expect(priceLine(row, "Опт")).toContain("3\u00a0100\u00a0₸");
  });

  it("цена без НДС говорит об этом клиенту, цена с НДС молчит (D-354)", () => {
    const price = { type: "Опт", value: "3100", currency: "KZT" };
    const row = (with_vat?: boolean) => ({
      name: "Мак",
      unit: "кг",
      prices: [{ ...price, with_vat }],
    });
    expect(priceLine(row(false), "Опт")).toBe("Мак — 3\u00a0100\u00a0₸ за кг, без НДС");
    expect(priceLine(row(true), "Опт")).not.toContain("НДС");
    expect(priceLine(row(), "Опт")).not.toContain("НДС"); // ответ прежней версии CRM
  });

  it("нет цены этого типа — только название", () => {
    expect(priceLine(flour, "Дилер")).toBe("Мука высший сорт (50кг)");
  });

  it("блок встаёт отдельным абзацем на место курсора", () => {
    expect(insertBlock("", 0, 0, "A\nB")).toEqual({ text: "A\nB", caret: 3 });
    expect(insertBlock("Цены:", 5, 5, "A")).toEqual({ text: "Цены:\nA", caret: 7 });
    expect(insertBlock("Цены:\nИтог", 6, 6, "A")).toEqual({ text: "Цены:\nA\nИтог", caret: 8 });
    expect(insertBlock("Добрый день", 6, 6, "A")).toEqual({
      text: "Добрый\nA\n день",
      caret: 9,
    });
  });
});

describe("предел текста у поля ответа", () => {
  it("счётчик виден с 80 % предела, набор за пределом не обрывается", () => {
    expect(textLimit(799, 1000)).toEqual({ show: false, over: 0 });
    expect(textLimit(800, 1000)).toEqual({ show: true, over: 0 });
    expect(textLimit(1000, 1000)).toEqual({ show: true, over: 0 });
    expect(textLimit(1012, 1000)).toEqual({ show: true, over: 12 });
    expect(textLimit(3199, 4000).show).toBe(false);
    expect(textLimit(3200, 4000).show).toBe(true);
  });
});
