import { describe, expect, it } from "vitest";
import { callText, lastLine, sectionName, sectionShort, t } from "./strings";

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

  it("пишет копию базы от 1 ГБ в ГБ", () => {
    expect(t.chat.size(1073741823)).toBe("1024,0 МБ");
    expect(t.chat.size(1073741824)).toBe("1,0 ГБ");
    expect(t.chat.size(2684354560)).toBe("2,5 ГБ");
  });
});

describe("строка диалога в списке", () => {
  it("показывает текст последнего сообщения", () => {
    expect(lastLine("Здравствуйте", "text")).toBe("Здравствуйте");
    expect(lastLine("Прайс во вложении", "file")).toBe("Прайс во вложении");
  });

  it("называет вид сообщения без текста", () => {
    expect(lastLine("", "image")).toBe("Фото");
    expect(lastLine("", "voice")).toBe("Голосовое сообщение");
    expect(lastLine("", "call")).toBe("Звонок");
    expect(lastLine("", "text")).toBe("");
    expect(lastLine("", "новый вид")).toBe("");
  });
});

describe("строка звонка в ленте", () => {
  it("называет итог звонка и видеозвонка", () => {
    expect(callText("missed", false)).toBe("Пропущенный звонок");
    expect(callText("answered", true)).toBe("Принятый видеозвонок");
    expect(callText("ended", false)).toBe("Звонок завершён");
  });

  it("не знает итог: пишет только вид звонка", () => {
    expect(callText("ringing", false)).toBe("Звонок");
    expect(callText("новый итог", true)).toBe("Видеозвонок");
    expect(callText("", false)).toBe("Звонок");
  });
});

describe("факты заказа", () => {
  it("пишет имя сотрудника и время", () => {
    expect(t.orders.paidBy("Айгуль", "17.09 12:00")).toBe("Оплату отметил Айгуль, 17.09 12:00");
    expect(t.orders.fileLine("Айгуль", "17.09 12:00")).toBe("Айгуль, 17.09 12:00");
  });

  it("без имени не ставит лишнюю запятую", () => {
    const lines = [
      t.orders.paidBy("", "17.09 12:00"),
      t.orders.shippedBy("", "17.09 12:00"),
      t.orders.approvedBy("", "17.09 12:00"),
      t.orders.fileLine("", "17.09 12:00"),
      t.orders.fileSent("", "17.09 12:00"),
    ];
    expect(lines).toEqual([
      "Оплата отмечена 17.09 12:00",
      "Отгружен 17.09 12:00",
      "Согласован 17.09 12:00",
      "17.09 12:00",
      "отправлен клиенту 17.09 12:00",
    ]);
  });
});

describe("экран дня по роли", () => {
  it("пишет норму ответа в часах, если она делится на 60", () => {
    expect(t.roleDay.dialogsLate(3, 120)).toBe("Ждут дольше 2 ч: 3.");
    expect(t.roleDay.dialogsLate(1, 90)).toBe("Ждут дольше 90 мин: 1.");
  });
});

describe("главный экран роли", () => {
  it("зовёт раздел my_day по роли из вкладки «Роли и экраны»", () => {
    expect(sectionName("my_day", "manager")).toBe("Мой день");
    expect(sectionName("my_day", "sales_head")).toBe("Отдел сегодня");
    expect(sectionName("my_day", "director")).toBe("Компания");
    expect(sectionShort("my_day", "accountant")).toBe("Оплаты");
    expect(sectionShort("my_day", "platform_owner")).toBe("Мой день");
  });

  it("не меняет подпись других разделов", () => {
    expect(sectionName("orders", "director")).toBe("Заказы");
    expect(sectionShort("catalog_queue", "accountant")).toBe("Справочник");
  });
});

describe("текст файла базы (S74)", () => {
  it("называет длину текста и причину, если текста нет", () => {
    expect(t.library.text("ok", 12340)).toMatch(/^Текст: 12\s340 знаков/);
    expect(t.library.text("empty", 0)).toBe("Текста нет: скан или пустой файл");
    expect(t.library.text("", 0)).toBe("Текст ещё читается");
    expect(t.library.text("strange", 0)).toBe("Текст ещё читается");
  });
});
