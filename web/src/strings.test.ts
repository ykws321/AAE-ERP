import { describe, expect, it } from "vitest";
import { callText, lastLine, sectionName, sectionShort, t } from "./strings";
import source from "./strings.ts?raw";

describe("размер файла в ленте диалога", () => {
  it("пишет малый файл в КБ и округляет вверх", () => {
    expect(t.chat.size(1)).toBe("1\u00a0КБ");
    expect(t.chat.size(1536)).toBe("2\u00a0КБ");
    expect(t.chat.size(1048575)).toBe("1024\u00a0КБ");
  });

  it("пишет большой файл в МБ с запятой", () => {
    expect(t.chat.size(1048576)).toBe("1,0\u00a0МБ");
    expect(t.chat.size(5767168)).toBe("5,5\u00a0МБ");
  });

  it("пишет копию базы от 1 ГБ в ГБ", () => {
    expect(t.chat.size(1073741823)).toBe("1024,0\u00a0МБ");
    expect(t.chat.size(1073741824)).toBe("1,0\u00a0ГБ");
    expect(t.chat.size(2684354560)).toBe("2,5\u00a0ГБ");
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
    expect(t.roleDay.dialogsLate(3, 120)).toBe("Ждут дольше 2\u00a0ч:\u00a03.");
    expect(t.roleDay.dialogsLate(1, 90)).toBe("Ждут дольше 90\u00a0мин:\u00a01.");
  });
});

describe("главный экран роли", () => {
  it("зовёт раздел my_day по роли из вкладки «Роли и экраны»", () => {
    expect(sectionName("my_day", "manager")).toBe("Мой день");
    expect(sectionName("my_day", "sales_head")).toBe("Отдел сегодня");
    expect(sectionName("my_day", "director")).toBe("Компания");
    expect(sectionShort("my_day", "accountant")).toBe("Сегодня");
    expect(sectionShort("my_day", "platform_owner")).toBe("Мой день");
  });

  it("подпись главного экрана не повторяет подпись другого раздела меню", () => {
    const others = Object.entries(t.menuShort)
      .filter(([code]) => code !== "my_day")
      .map(([, label]) => label);
    for (const label of Object.values(t.homeShort)) expect(others).not.toContain(label);
  });

  it("не меняет подпись других разделов", () => {
    expect(sectionName("orders", "director")).toBe("Заказы");
    expect(sectionShort("catalog_queue", "accountant")).toBe("Справочник");
  });
});

describe("текст файла базы (S74)", () => {
  it("называет длину текста и причину, если текста нет", () => {
    expect(t.library.text("ok", 12340)).toMatch(/^Знаков текста: 12\s340,/);
    expect(t.library.text("empty", 0)).toBe("Текста нет: скан или пустой файл");
    expect(t.library.text("", 0)).toBe("Текст ещё читается");
    expect(t.library.text("strange", 0)).toBe("Текст ещё читается");
  });
});

describe("число и единица", () => {
  it("не расходятся по строкам", () => {
    expect(t.orders.stockBoth("20", "0", "кг")).toBe(
      "На складе 20\u00a0кг\u00a0· с\u00a0документами\u00a00\u00a0кг",
    );
    expect(t.orders.stock("20", "5", "кг")).toBe("Остаток 1С: 20\u00a0кг, свободно\u00a05\u00a0кг");
    expect(t.orders.packsLine("2", "20\u00a0кг", "40", "кг")).toBe("2 × 20\u00a0кг = 40\u00a0кг");
    expect(t.demand.purchaseLine("Мак", "3", "шт")).toBe("Мак:\u00a03\u00a0шт");
  });

  // Обычный пробел рвёт строку на узком экране: «порог 11» и «дн.» на следующей (T62, круг 21).
  const loose = (text: string) =>
    text
      .split("\n")
      .filter((line) => !line.trimStart().startsWith("//"))
      .filter((line) =>
        /[\d}] (дн\.|дня|дней|мин|минут|час|часа|часов|ч|месяца|месяцев|недель|недели|₸|%|шт|кг|КБ|МБ|ГБ)(?![а-яё])/.test(
          line,
        ),
      );
  // Число и любое слово: «— 1» оставалось в конце строки, «файл на город» уходил ниже (круг 112).
  const torn = (text: string) =>
    text
      .split("\n")
      .filter((line) => !line.trimStart().startsWith("//"))
      .filter((line) => /(?<![\d\w.,:«№/-])\d{1,3} [а-яё]{3,}/.test(line.split(/[;,{] \/\/ /)[0]));

  it("в текстах экрана стоит неразрывный пробел", () => {
    expect(torn('"Выгрузка — 1 файл на город"')).toHaveLength(1);
    expect(torn('"Выгрузка — 1\\u00a0файл на город"')).toHaveLength(0);
    expect(torn(source)).toEqual([]);
    expect(loose("`порог ${days} дн.`")).toHaveLength(1);
    expect(loose('"за 30 дней"')).toHaveLength(1);
    expect(loose('"за 30\\u00a0дней"')).toHaveLength(0);
    expect(source.length).toBeGreaterThan(100000);
    expect(loose(source)).toEqual([]);
  });

  // Подпись кончается на «1С»: на узком экране «1С» остаётся одно на строке (T62, круг 33).
  const lonely = (text: string) =>
    text
      .split("\n")
      .filter((line) => !line.trimStart().startsWith("//"))
      .filter((line) => /[^\s"`] 1С\.?["`]/.test(line));

  it("«1С» в конце подписи держится за слово перед ним", () => {
    expect(lonely('"Накладная в 1С"')).toHaveLength(1);
    expect(lonely('"Накладная в 1С."')).toHaveLength(1);
    expect(lonely('"Накладная в\\u00a01С"')).toHaveLength(0);
    expect(lonely(source)).toEqual([]);
  });

  // «С / документами», «в / месяц»: предлог из 1 буквы остаётся один в конце строки подписи
  // (T62, круг 35). Предложения с точкой не трогаем: в абзаце это не мешает.
  const hanging = (text: string) =>
    text
      .split("\n")
      .filter((line) => !line.trimStart().startsWith("//"))
      .flatMap((line) => [...line.matchAll(/"((?:[^"\\]|\\.)*)"(?!\s*:)/g)].map((hit) => hit[1]))
      .filter((label) => label.replace(/\\u00a0/g, " ").length <= 40 && !label.endsWith("."))
      .filter((label) => /(?:^|[\s(«]|\\u00a0)[вскоуВСКОУ] \S/.test(label));

  it("предлог из 1 буквы держится за следующее слово подписи", () => {
    expect(hanging('"С документами"')).toHaveLength(1);
    expect(hanging('"Закуп у\\u00a0нас в месяц"')).toHaveLength(1);
    expect(hanging('"Закуп у\\u00a0нас в\\u00a0месяц"')).toHaveLength(0);
    expect(hanging('"В заказе нет строк."')).toHaveLength(0);
    expect(hanging(source)).toEqual([]);
  });

  // «клиентов в сегменте: / 2»: число уходит на новую строку без подписи (T62, круг 34).
  const loosened = (text: string) => {
    const heads = [...text.matchAll(/\(([^()]*)\)(?:: \w+)? =>/g)];
    return [...text.matchAll(/: \$\{(\w+)\}/g)]
      .filter((hit) => {
        const params = heads.filter((head) => head.index < hit.index).at(-1)?.[1] ?? "";
        return new RegExp(`\\b${hit[1]}\\??: number\\b`).test(params);
      })
      .map((hit) => text.slice(hit.index - 40, hit.index + 12));
  };

  it("число после двоеточия держится за свою подпись", () => {
    expect(loosened("(count: number) => `Всего: ${count}`")).toHaveLength(1);
    expect(loosened("(count: number) => `Всего:\\u00a0${count}`")).toHaveLength(0);
    expect(loosened("(name: string) => `Клиент: ${name}`")).toHaveLength(0);
    expect(loosened(source)).toEqual([]);
  });

  // «132 товаров», «1 клиентов»: слово после числа меняет окончание. Число стоит после слова:
  // «товаров: 132». После «из» и «до» форма одна при любом числе (T62, круг 32).
  const misfit = (text: string) =>
    text
      .split("\n")
      .filter((line) =>
        /(?<!(?:из|до)(?: |\\u00a0))\$\{[^}]+\}(?: |\\u00a0)(?:товар|клиент|заказ|строк|сообщени|знак|файл|диалог|претензи|заяв|контакт|получател|позици|номер|запис)[а-яё]*/.test(
          line,
        ),
      );

  it("слово не стоит после числа в неверной форме", () => {
    expect(misfit("`${rows} товаров`")).toHaveLength(1);
    expect(misfit("`Собран по ${count}\\u00a0сообщениям`")).toHaveLength(1);
    expect(misfit("`Проба: ${dialogs} из ${of} диалогов`")).toHaveLength(0);
    expect(misfit("`Товаров: ${rows}`")).toHaveLength(0);
    expect(misfit(source)).toEqual([]);
  });

  it("без единицы — только число, без пробела в конце", () => {
    expect(t.orders.baseLine("3", "")).toBe("3");
    expect(t.orders.stockBoth("20", "0", "")).toBe("На складе 20\u00a0· с\u00a0документами\u00a00");
  });
});

// Сервер отвечает экрану только «ключ есть» или «ключа нет». «Нет» бывает и тогда, когда ключ
// записан, но не читается: консоль так и пишет. «Не задан» на другом экране с ней спорит.
describe("ключ, которого нет или который не читается", () => {
  it("вне консоли текст не говорит «не задан»", () => {
    const texts = [
      t.agent.noKey,
      t.site.keyMissing,
      t.telegram.noToken,
      t.console.voiceElevenNoKey,
      t.errors.ai_key_missing,
      t.errors.site_key_missing,
    ];
    for (const text of texts) {
      expect(text).toMatch(/^Рабочего (?:ключа|токена) /);
      expect(text).not.toMatch(/не задан/i);
    }
  });
});

// 1 термин на 1 вещь (T62, круг 69, D-247). «Системная тема» и «системный пользователь Meta» —
// чужие имена. «Чат» остаётся у Telegram: так его зовёт сам Telegram.
describe("слова экрана", () => {
  const texts = source.split("\n").filter((line) => !/^\s*\/\//.test(line));
  const found = (word: RegExp) =>
    texts.filter((line) => word.test(line)).map((line) => line.trim());

  it("CRM зовёт себя CRM, а не системой", () => {
    expect(texts.length).toBeGreaterThan(4000);
    expect(found(/(?<!\p{L})систем(?:а|ы|е|у|ой)(?!\p{L})/iu)).toEqual([]);
    expect(t.errors.server_error).toBe("CRM не отвечает. Повторите попытку позже.");
  });

  // design.md, п. 66: дело само встаёт на экран дня того, кто его делает. «Попросите РОП» читал
  // и сам РОП, а о просьбе не узнавал (T77). Клиенту сотрудник сообщает сам: это его дело.
  it("CRM не отправляет человека просить коллегу", () => {
    expect(found(/(?<!\p{L})(?:попросите|скажите|обратитесь)(?!\p{L})/iu)).toEqual([]);
    const tell = found(/(?<!\p{L})сообщите(?!\p{L})/iu);
    expect(tell.filter((line) => !/клиенту|по претензии/.test(line))).toEqual([]);
    expect(tell).toHaveLength(2);
  });

  // Заказ согласовал директор, а окно писало «РОП согласовал заказ» (круг 105). Кто решит, говорит
  // порядок («ждёт решения РОП»), а кто решил — имя из журнала: право есть не у 1 роли.
  it("прошедшее время не приписывает решение РОП", () => {
    // В исходнике неразрывный пробел записан как \u00a0.
    const done =
      /РОП(?:\s|\\u00a0)[а-яё]+(?:ал|ил|ул|ёл)(?![а-яё])|(?:ал|ил|ул|ёл)(?:\s|\\u00a0)РОП(?![а-яё])/;
    for (const text of [
      "РОП согласовал заказ",
      "РОП вернул",
      "Кампанию утвердил РОП",
      "РОП\\u00a0вернул",
    ])
      expect(done.test(text)).toBe(true);
    for (const text of ["Ждёт решения РОП", "РОП ещё не утвердил условия", "Её меняет РОП"])
      expect(done.test(text)).toBe(false);
    expect(found(done)).toEqual([]);
  });

  // «Все документы действуют» стояло над пустой базой, «Все клиенты получили ответ» — у новичка
  // без номера (круг 103). «Все …» пишем, только если экран знает, что считать было что.
  it("пустой список не успокаивает словом «Все»", () => {
    const calm = found(/"Все(?!\p{L})[^"]*\.",?$/u);
    // Первая — у того, кто стоит на номере; вторая — подпись отбора.
    expect(calm).toEqual([`dialogsNone: "${t.roleDay.dialogsNone}",`, 'all: "Все диалоги.",']);
  });

  it("переписка с клиентом — диалог, а не чат", () => {
    const chats = found(/(?<!\p{L})чат(?:ы|а|ов|ах|е|у)?(?!\p{L})/iu);
    expect(chats.filter((line) => !/Telegram|Привязанн/.test(line))).toEqual([]);
    expect(chats).toHaveLength(3);
  });
});
