import { describe, expect, it } from "vitest";
import { t } from "./strings";

describe("размер файла в ленте диалога", () => {
  it("пишет малый файл в КБ и округляет вверх", () => {
    expect(t.chat.size(1)).toBe("1 КБ");
    expect(t.chat.size(1536)).toBe("2 КБ");
    expect(t.chat.size(1048575)).toBe("1024 КБ");
  });

  it("пишет большой файл в МБ с запятой", () => {
    expect(t.chat.size(1048576)).toBe("1,0 МБ");
    expect(t.chat.size(5767168)).toBe("5,5 МБ");
  });
});
