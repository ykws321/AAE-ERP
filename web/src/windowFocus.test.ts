// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { showInWindow, startFocus } from "./windowFocus";

function dialog(body: string): HTMLElement {
  document.body.innerHTML = `<dialog tabindex="-1"><header><button id="cross">×</button></header>
    <div class="modal-body">${body}</div></dialog>`;
  return document.querySelector("dialog")!;
}

afterEach(() => {
  document.body.innerHTML = "";
});

describe("фокус при открытии окна", () => {
  it("окно начинается с поля: курсор в нём", () => {
    const box = dialog('<p>Подсказка</p><input id="name" /><button>Создать</button>');
    expect(startFocus(box, true).id).toBe("name");
  });

  it("окно начинается с кнопки или ссылки: фокус у окна, не у крестика", () => {
    const box = dialog('<button>Изменить</button><input id="name" />');
    expect(startFocus(box, true)).toBe(box);
    expect(startFocus(dialog("<p>Загрузка…</p>"), true).tagName).toBe("DIALOG");
  });

  it("выключенное и скрытое поле, отметка и файл курсор не получают", () => {
    const off = dialog(
      '<fieldset disabled><input id="off" /></fieldset><div hidden><input /></div><select id="kind"></select>',
    );
    expect(startFocus(off, true).id).toBe("kind");
    const check = dialog('<input type="checkbox" /><input id="name" />');
    expect(startFocus(check, true)).toBe(check);
    const file = dialog('<input type="file" /><input id="name" />');
    expect(startFocus(file, true)).toBe(file);
  });

  it("окно внутри окна: крестик внутреннего окна не считается первым", () => {
    const outer = dialog(
      `<button>Решение</button><dialog id="inner"><header><button>×</button></header>
       <div class="modal-body"><textarea id="note"></textarea><button>Да</button></div></dialog>`,
    );
    expect(startFocus(outer.querySelector<HTMLElement>("#inner")!, true).id).toBe("note");
    expect(startFocus(outer, true)).toBe(outer);
  });

  it("телефон: фокус у окна, клавиатура сама не открывается", () => {
    const box = dialog('<input id="name" />');
    expect(startFocus(box, false)).toBe(box);
  });
});

describe("итог действия в окне", () => {
  function line(box: HTMLElement): HTMLElement & { scrollIntoView: ReturnType<typeof vi.fn> } {
    const found = box.querySelector<HTMLElement>("#line")!;
    return Object.assign(found, { scrollIntoView: vi.fn() });
  }

  it("строка встаёт над полосой кнопок", () => {
    const box = dialog(
      '<p id="line">Ошибка</p><div class="actions" style="position: sticky"><button>Да</button></div><div class="actions"></div>',
    );
    const [bar, plain] = box.querySelectorAll<HTMLElement>(".actions");
    Object.defineProperty(bar, "offsetHeight", { value: 80 });
    Object.defineProperty(plain, "offsetHeight", { value: 300 });
    const shown = line(box);
    showInWindow(shown);
    expect(shown.style.scrollMarginBottom).toBe("92px");
    expect(shown.scrollIntoView).toHaveBeenCalledWith({ block: "nearest" });
  });

  it("строка в прилипшей полосе уже видна: окно не прыгает", () => {
    const box = dialog(
      '<div class="order-actions" style="position: sticky"><p id="line">Нет</p></div>',
    );
    const shown = line(box);
    showInWindow(shown);
    expect(shown.scrollIntoView).not.toHaveBeenCalled();
    // Полоса не прилипла — она может быть за краем: прокрутка нужна.
    box.querySelector<HTMLElement>(".order-actions")!.style.position = "static";
    showInWindow(shown);
    expect(shown.scrollIntoView).toHaveBeenCalledTimes(1);
  });

  it("строка на странице двигает экран, только если отвечает на нажатие", () => {
    document.body.innerHTML = '<main><p id="line">Ошибка</p></main>';
    const shown = line(document.body);
    showInWindow(shown);
    expect(shown.scrollIntoView).not.toHaveBeenCalled();
    showInWindow(shown, true);
    expect(shown.scrollIntoView).toHaveBeenCalledWith({ block: "nearest" });
    showInWindow(null, true);
  });

  // «Поиск компаний»: отметили компанию, нажали «Не подходит», отказ — кнопка ушла под полосу
  // «Написать первым: 1» (T62, круг 141).
  it("полоса выбранных строк не закрывает кнопку под отказом", () => {
    const under = (bar: string) => {
      document.body.innerHTML = `<main><p id="line">Ошибка</p><button>Не подходит</button>${bar}</main>`;
      const shown = line(document.body);
      Object.defineProperty(shown.nextElementSibling, "offsetHeight", { value: 44 });
      const held = document.querySelector(".pick-bar");
      if (held) Object.defineProperty(held, "offsetHeight", { value: 60 });
      showInWindow(shown, true);
      return shown.style.scrollMarginBottom;
    };
    expect(under("")).toBe("56px");
    expect(under('<div class="pick-bar"></div>')).toBe("140px");
  });

  // «Нажмите ещё раз», а кнопка ушла под край экрана (T62, круг 110).
  it("под строкой остаётся место для кнопки, которую надо нажать ещё раз", () => {
    const at = (page: boolean, below: string, height: number) => {
      const row = `<p id="line">Ошибка</p>${below}`;
      const box = page ? document.body : dialog(row);
      if (page) box.innerHTML = `<main>${row}</main>`;
      const shown = line(box);
      const next = shown.nextElementSibling;
      if (next) Object.defineProperty(next, "offsetHeight", { value: height });
      showInWindow(shown, page);
      return shown.style.scrollMarginBottom;
    };
    const row = '<div class="version-actions"><button>Не подходит</button></div>';
    expect(at(true, row, 44)).toBe("56px");
    expect(at(true, "<button>Ещё раз</button>", 44)).toBe("56px");
    expect(at(true, row, 600)).toBe("108px");
    expect(at(true, "<p>Текст</p>", 44)).toBe("0px");
    expect(at(true, "", 0)).toBe("0px");
    expect(at(false, row, 44)).toBe("68px");
  });
});
