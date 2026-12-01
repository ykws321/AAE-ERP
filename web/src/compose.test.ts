import { describe, expect, it } from "vitest";
import { addFiles, EMOJI, fileGroup, insertAt, MAX_FILES, REACTIONS } from "./compose";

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
