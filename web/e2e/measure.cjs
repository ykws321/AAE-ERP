// Замер экрана для кругов аудита (T62): общий для audit.cjs и doors.cjs.
// Работает в браузере: меряет то, что видно на экране сейчас.
function measure(isPhone) {
  const found = [];
  const own = (el) =>
    typeof el.className === "string" ? el.className.trim().split(/\s+/).join(".") : "";
  // Без своего класса место называет ближайший предок с классом.
  const name = (el) => {
    const tag = el.tagName.toLowerCase();
    if (own(el)) return `${tag}.${own(el)}`;
    let up = el.parentElement;
    while (up && !own(up)) up = up.parentElement;
    return `${up ? `.${own(up)} ` : ""}${tag}`;
  };
  const say = (kind, el, note) => found.push({ kind, where: name(el).slice(0, 70), note });
  const text = (el) =>
    (el.innerText || el.getAttribute("aria-label") || "").trim().replace(/\s+/g, " ").slice(0, 60);
  const root = document.querySelector("dialog[open]") || document.querySelector("#root");
  const all = [...root.querySelectorAll("*")].filter((el) => {
    const box = el.getBoundingClientRect();
    return box.width > 0 && box.height > 0 && getComputedStyle(el).visibility !== "hidden";
  });
  // Цвета обычного текста этой темы: подпись и основной.
  const inkOf = (token) => {
    const probe = document.body.appendChild(document.createElement("i"));
    probe.style.color = `var(${token})`;
    const { color } = getComputedStyle(probe);
    probe.remove();
    return color;
  };
  const [quiet, plain] = [inkOf("--ink-2"), inkOf("--ink")];
  const scrollsX = (el) => {
    for (let up = el.parentElement; up; up = up.parentElement)
      if (/auto|scroll/.test(getComputedStyle(up).overflowX) && up.scrollWidth > up.clientWidth + 1)
        return true;
    return false;
  };
  if (document.documentElement.scrollWidth > innerWidth + 1)
    found.push({
      kind: "вылет страницы",
      where: "html",
      note: document.documentElement.scrollWidth - innerWidth,
    });
  for (const el of all) {
    const box = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    const words = [...el.childNodes].some((node) => node.nodeType === 3 && node.textContent.trim());
    const tiny = box.width <= 1 || box.height <= 1;
    if (words && !tiny && (box.right > innerWidth + 1 || box.left < -1) && !scrollsX(el))
      say("за краем", el, text(el));
    if (words && !tiny && style.overflowX === "hidden" && el.scrollWidth > el.clientWidth + 1)
      say("обрезан", el, text(el));
    // Слово шире своей капсулы, кнопки или метки: край фона режет его или соседа. Меряем
    // само содержимое: область нажатия (::after) шире кнопки нарочно.
    const inside = document.createRange();
    inside.selectNodeContents(el);
    const inner = inside.getBoundingClientRect();
    const over = Math.max(inner.right - box.right, box.left - inner.left);
    if (
      box.height < 60 &&
      !tiny &&
      style.overflowX === "visible" &&
      style.display !== "inline" &&
      style.backgroundColor !== "rgba(0, 0, 0, 0)" &&
      el.innerText?.trim() &&
      // Счётчик на углу значка вынесен за край нарочно.
      ![...el.children].some((kid) => getComputedStyle(kid).position === "absolute") &&
      over > 1
    )
      say("шире капсулы", el, `${Math.round(over)} ${text(el)}`);
    // Строка без переносов длиннее плитки: текст вышел за её край на соседа (T62, круг 37).
    // Поле ввода прокручивает свой текст само: длинный текст в нём не вылезает.
    if (words && !tiny && !scrollsX(el) && !el.matches("textarea, input, select")) {
      let card = el;
      while (
        card &&
        !card.matches("dialog, .modal") &&
        getComputedStyle(card).borderRightWidth === "0px"
      )
        card = card.parentElement;
      const edge = card?.getBoundingClientRect();
      if (edge && (inner.right > edge.right + 1 || inner.left < edge.left - 1))
        say("текст за рамкой", el, `${Math.round(inner.right - edge.right)} px ${text(el)}`);
    }
    // Подпись поля — имя, а не предложение: точки в конце нет (T62, круг 37).
    if (
      el.matches("label") &&
      el.querySelector("input:not([type=checkbox], [type=radio]), select, textarea")
    ) {
      // Имя поля стоит первым. Подсказка под полем — предложение, точка в ней нужна.
      const first = [...el.childNodes].find((node) => node.textContent.trim());
      const caption = first?.textContent.trim().split("\n")[0] ?? "";
      if (/[^.…]\.$/.test(caption) && !/(^| )[\p{L}]{1,3}\.$/u.test(caption))
        say("подпись с точкой", el, caption);
    }
    if (el.matches("button, a[href], input, select, textarea, [role=button], summary")) {
      const label = el.closest("label");
      const hit =
        label && el.matches("[type=checkbox], [type=radio]") ? label.getBoundingClientRect() : box;
      const inline = el.matches("a") && style.display === "inline";
      // Область нажатия шире вида: её держит ::after того же элемента.
      const wide = getComputedStyle(el, "::after");
      const reach = (side, own) =>
        wide.position === "absolute" ? Math.max(own, parseFloat(wide[side]) || 0) : own;
      const hitWidth = reach("width", hit.width);
      const hitHeight = reach("height", hit.height);
      if (isPhone && !inline && el.type !== "file" && (hitHeight < 43.5 || hitWidth < 43.5))
        say("мелкая цель", el, `${Math.round(hitWidth)}×${Math.round(hitHeight)} ${text(el)}`);
      if (
        el.matches("button") &&
        !el.innerText.trim() &&
        !el.getAttribute("aria-label") &&
        !el.title
      )
        say("кнопка без имени", el, "");
      if (el.matches("button.primary, button.ghost") && box.height > 60)
        say("кнопка в 2 строки", el, text(el));
      // Поле без стиля: рамка браузера или высота в 1 строку текста (T62, круг 21).
      if (
        el.matches("select, textarea, input:not([type=checkbox], [type=radio], [type=file])") &&
        (style.borderTopStyle === "inset" || box.height < 32)
      )
        say("поле без стиля", el, `${Math.round(box.height)} px`);
      // Записанного значения нет в списке: браузер молча показывает первую строку (T62, круг 61).
      if (el.matches("select:not([multiple])")) {
        const props = Object.keys(el).find((key) => key.startsWith("__reactProps$"));
        const kept = el[props]?.value;
        if (kept !== undefined && kept !== null && String(kept) !== el.value)
          say("выбор не тот", el, `записано «${kept}», видно «${el.value}»`);
      }
      if (el.matches("input, textarea") && el.placeholder && !el.value) {
        const pen = document.createElement("canvas").getContext("2d");
        pen.font = style.font;
        // Без межбуквенного интервала замер шире настоящего текста.
        if (style.letterSpacing !== "normal") pen.letterSpacing = style.letterSpacing;
        // У type=search clientWidth уже без отступов: считаем от рамки.
        const room = ["paddingLeft", "paddingRight", "borderLeftWidth", "borderRightWidth"].reduce(
          (left, side) => left - parseFloat(style[side]),
          // Chrome держит в поле поиска место под крестик, даже когда поле пустое.
          el.offsetWidth - (el.type === "search" ? parseFloat(style.fontSize) : 0),
        );
        if (pen.measureText(el.placeholder).width > room + 1 && el.tagName === "INPUT")
          say("подсказка обрезана", el, el.placeholder);
      }
    }
    if (
      words &&
      /docs\/|\.(md|py|ps1|env)\b|runbook|localhost|undefined|NaN|\[object|\bnull\b/.test(
        el.innerText,
      )
    )
      say("слово кода", el, text(el));
    // Поле записи пустое, а подпись этого не ждала: «№ :», «», «· ·», «()» (T62, круг 129).
    const bare =
      words && el.innerText.trim() !== "№"
        ? /№(?=[\s\u00a0]*([:.,;)·—]|$))|«[\s\u00a0]*»|\([\s\u00a0]*\)|·[\s\u00a0]*(·|$)|^[\s\u00a0]*·|:[\s\u00a0]*[.,;]|,[\s\u00a0]*[,.]|[\s\u00a0][.,](\s|$)|Invalid Date/.exec(
            el.innerText,
          )
        : null;
    if (bare)
      say("пустая подпись", el, el.innerText.slice(Math.max(0, bare.index - 40)).slice(0, 90));
    // Слово из букв разорвано посередине: «Менедже р». Почта, адрес и дефис рвутся нарочно.
    for (const node of words && !tiny ? el.childNodes : []) {
      if (node.nodeType !== 3) continue;
      for (const word of node.textContent.matchAll(/[\p{L}«»().,:;!?]{4,}/gu)) {
        if (/[-‑@_/\d]/.test(node.textContent[word.index - 1] ?? "")) continue;
        if (/[-‑@_/\d]/.test(node.textContent[word.index + word[0].length] ?? "")) continue;
        const part = document.createRange();
        part.setStart(node, word.index);
        part.setEnd(node, word.index + word[0].length);
        const lines = new Set([...part.getClientRects()].map((line) => Math.round(line.top)));
        if (lines.size > 1) say("слово разорвано", el, word[0]);
      }
    }
    // Ряд по базовой линии: имя в 2 строки, а число рядом стоит у 2-й. Так у имени-кнопки: её
    // базовая линия — последняя строка, а не первая (T62, круг 46).
    if (
      style.display.endsWith("flex") &&
      style.flexDirection.startsWith("row") &&
      /baseline/.test(style.alignItems)
    ) {
      const kids = [...el.children].filter((kid) => all.includes(kid));
      kids.slice(1).forEach((kid, at) => {
        const [left, right] = [kids[at], kid].map((one) => {
          const walk = document.createTreeWalker(one, NodeFilter.SHOW_TEXT);
          while (walk.nextNode() && !walk.currentNode.textContent.trim());
          const line = document.createRange();
          if (walk.currentNode.nodeType === 3) line.selectNodeContents(walk.currentNode);
          const [first] = line.getClientRects();
          return { box: one.getBoundingClientRect(), low: first?.bottom };
        });
        const near =
          Math.min(left.box.bottom, right.box.bottom) - Math.max(left.box.top, right.box.top);
        if (near > 4 && left.low && right.low && Math.abs(left.low - right.low) > 8)
          say("не на 1 линии", kid, `${Math.round(right.low - left.low)} px ${text(el)}`);
      });
    }
    if (words && parseFloat(style.fontSize) < 11)
      say("мелкий текст", el, `${style.fontSize} ${text(el)}`);
    // Число или «1С» стоит одно на последней строке, а его слово — строкой выше (T62, круг 33).
    if (words && !tiny && style.display !== "inline") {
      const nodes = [];
      const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      while (walk.nextNode()) nodes.push(walk.currentNode);
      const whole = nodes.map((node) => node.textContent).join("");
      const tail =
        /([^ \n]+)[ \n]+((?:№[ \u00a0])?\d[\d\u00a0\u202f., ]*(?:[ \u00a0](?:шт|кг|г|л|₸|%|дн|ч|мин|с|КБ|МБ))?|1С)\.?$/u;
      const last = tail.exec(whole);
      const inlineOnly = [...el.children].every(
        (kid) => getComputedStyle(kid).display === "inline",
      );
      if (last && inlineOnly) {
        const topAt = (index) => {
          let left = index;
          for (const node of nodes) {
            if (left < node.length) {
              const spot = document.createRange();
              spot.setStart(node, left);
              spot.setEnd(node, left + 1);
              return Math.round(spot.getBoundingClientRect().top);
            }
            left -= node.length;
          }
          return 0;
        };
        const start = last.index + last[0].indexOf(last[2], last[1].length);
        if (topAt(start) - topAt(last.index + last[1].length - 1) > 6)
          say("число одно в строке", el, whole.slice(-50));
      }
    }
  }
  // Кнопка, поле, переключатель или фото вплотную к тексту: меньше 6 px (T62, круг 28).
  const CONTROL = "button.ghost, button.primary, .switch, input, select, textarea, img";
  const seen = (el) => all.includes(el);
  for (const line of all.filter((el) => el.matches("p, small, .claim-photos, ul, dl"))) {
    let next = line.nextElementSibling;
    while (next && !seen(next)) next = next.nextElementSibling;
    if (!next || !next.matches(`p, div, ${CONTROL}`)) continue;
    const box = line.getBoundingClientRect();
    const near = [next, ...next.querySelectorAll("*")].filter(
      (el) => seen(el) && (el.matches(CONTROL) || (line.matches(".claim-photos") && el === next)),
    );
    const gaps = near
      .map((el) => el.getBoundingClientRect())
      .filter((other) => other.left < box.right && other.right > box.left)
      .map((other) => other.top - box.bottom)
      .filter((gap) => gap > -1);
    const gap = Math.min(...gaps);
    if (gap < 6) say("тесно", line, `${Math.round(gap)} px ${text(line)}`);
  }
  // Таблица шире телефона: последние колонки за краем, и этого не видно (T62, круг 27).
  for (const table of isPhone ? all.filter((el) => el.matches("table")) : [])
    if (scrollsX(table)) say("таблица за краем", table, text(table));
  // Колонки таблицы стоят столбиком: сетка сломана, имена колонок не в 1 ряду.
  for (const head of document.querySelectorAll(".rows-head")) {
    const tops = [...head.children]
      .map((kid) => kid.getBoundingClientRect())
      .filter((box) => box.height > 0)
      .map((box) => box.top + box.height / 2);
    if (tops.length > 1 && Math.max(...tops) - Math.min(...tops) > 24)
      say("колонки столбиком", head, text(head));
  }
  // Число стоит справа, а текст за ним — слева: на широкой таблице между ними 16 px, хотя места
  // много, и «0 ₸ Проба РОП» читается как 1 слово (T62, круг 46).
  const pairs = new Set();
  for (const row of all.filter((el) => el.matches("tr, .rows-head, .rows > .row"))) {
    const roomy = row.children.length > 11 ? 1400 : row.children.length > 8 ? 1100 : 960;
    if (isPhone || row.getBoundingClientRect().width < roomy) continue;
    const cells = [...row.children].filter((kid) => all.includes(kid) && text(kid));
    cells.slice(1).forEach((cell, at) => {
      const side = (one) => getComputedStyle(one).textAlign;
      if (!/right|end/.test(side(cells[at])) || /right|end|center/.test(side(cell))) return;
      const [left, right] = [cells[at], cell].map((one) => {
        const range = document.createRange();
        range.selectNodeContents(one);
        return range.getBoundingClientRect();
      });
      const gap = Math.round(right.left - left.right);
      const key = `${at} ${name(row)}`;
      if (gap >= 20 || pairs.has(key)) return;
      pairs.add(key);
      say("число у текста", cell, `${gap} px ${text(cells[at])} | ${text(cell)}`);
    });
  }
  // Липкая полоса с главным шагом окна срезана нижним краем: форма начинается слишком низко,
  // и полоса не может подняться выше её начала (T62, круг 32).
  for (const bar of all.filter((el) => el.matches(".modal .actions, .modal .order-actions"))) {
    if (getComputedStyle(bar).position !== "sticky") continue;
    const low =
      bar.getBoundingClientRect().bottom - bar.closest(".modal").getBoundingClientRect().bottom;
    if (low > 1) say("кнопка срезана", bar, `${Math.round(low)} px ${text(bar)}`);
  }
  // Меню открыто, но его не видно: оно за краем экрана, под окном или срезано им (T62, круг 36).
  // Меню раздела стоит в конце страницы, вне корня: ищем по всему документу.
  for (const menu of document.querySelectorAll(".flyout, .msg-menu, [role=menu]")) {
    if (!menu.checkVisibility({ visibilityProperty: true })) continue;
    const box = menu.getBoundingClientRect();
    const spots = [
      [box.left + 12, box.top + 12],
      [box.right - 12, box.top + 12],
      [box.left + 12, box.bottom - 12],
      [box.right - 12, box.bottom - 12],
    ];
    const lost = spots.filter(([x, y]) => !menu.contains(document.elementFromPoint(x, y)));
    if (lost.length) say("меню не видно", menu, `${lost.length} из 4 углов ${text(menu)}`);
  }
  // Заголовок части стоит, а под ним пусто: человек ждёт содержимое (T62, круг 36).
  for (const head of all.filter((el) => el.matches("section > :is(h2, h3, h4)"))) {
    const rest = [...head.parentElement.children].filter(
      (kid) => kid !== head && kid.getBoundingClientRect().height > 0,
    );
    if (!rest.length) say("заголовок без содержимого", head, text(head));
  }
  // Чужой стиль внутри окна и карточки (T62, круг 33).
  for (const el of all) {
    const style = getComputedStyle(el);
    // Заголовок окна получил черту или размер заголовка колонки, в которой стоит кнопка окна.
    if (el.matches(".modal-head h2") && parseFloat(style.borderBottomWidth) > 0)
      say("черта под заголовком окна", el, text(el));
    // Ошибка взяла жирный вес у значения карточки.
    // Предупреждение цветом обычной подписи: правило «… small» перекрыло его (T62, круги 86 и 88).
    if (el.matches(".late, .late-line, .error") && [quiet, plain].includes(style.color))
      say("серое предупреждение", el, text(el));
    if (el.matches("p.error") && Number(style.fontWeight) > 500) say("жирная ошибка", el, text(el));
    // Поле поиска без лупы и без своей подписи.
    if (el.matches("input[type=search]") && !el.closest("label")?.querySelector("svg, span"))
      if (!el.closest("label")?.innerText.trim()) say("поиск без значка", el, el.placeholder);
    // Слова кнопки в полосе действий встали в 2 строки (T62, круг 37).
    if (el.matches(".order-actions button, .actions button, .toolbar button")) {
      const range = document.createRange();
      const tops = new Set();
      for (const node of el.childNodes) {
        if (node.nodeType !== Node.TEXT_NODE || !node.textContent.trim()) continue;
        range.selectNodeContents(node);
        for (const rect of range.getClientRects())
          if (rect.width > 1) tops.add(Math.round(rect.top));
      }
      if (tops.size > 1) say("кнопка в 2 строки", el, text(el));
    }
    // Поле даты у́же своего содержимого: «дд.мм.гггг» обрезано. Ширина зависит от языка браузера.
    if (el.matches("input[type=date], input[type=month], input[type=datetime-local]")) {
      const was = el.style.cssText;
      const wide = el.offsetWidth;
      el.style.cssText = `${was};width:max-content;min-width:0;max-width:none;flex:none`;
      const need = el.offsetWidth;
      el.style.cssText = was;
      if (need > wide + 1) say("поле даты узкое", el, `${wide} из ${need} px`);
    }
    // Компьютер: область листается вбок, но выше экрана: её полоса и её верх вместе не видны.
    if (!isPhone && el.scrollWidth > el.clientWidth + 1) {
      const style = getComputedStyle(el);
      const tall = el.getBoundingClientRect().height > innerHeight - 40;
      if (tall && /auto|scroll/.test(style.overflowX) && !el.closest("dialog"))
        say("полоса вбок за экраном", el, `${el.scrollWidth} из ${el.clientWidth} px`);
    }
    // Компьютер: таблица шире места на пару пикселей. Полоса вбок почти во всю ширину, её не
    // замечают, а край последней колонки срезан (T62, круг 45).
    const spare = el.scrollWidth - el.clientWidth;
    if (!isPhone && spare > 1 && spare < 40 && el.querySelector("table"))
      if (/auto|scroll/.test(style.overflowX)) say("край таблицы срезан", el, `${spare} px`);
    // Фраза с двоеточием ведёт к образцу или списку. Ниже пусто — фраза оборвана.
    if (el.matches("p") && /:$/.test(el.innerText.trim())) {
      const next = el.nextElementSibling;
      if (!next || !next.getClientRects().length || next.matches(".actions, .error"))
        say("двоеточие без продолжения", el, text(el));
    }
    // Метка из одного текста: поля слева и справа равны.
    if (el.matches(".chips > li, .badge") && !el.children.length) {
      const skew = Math.abs(parseFloat(style.paddingLeft) - parseFloat(style.paddingRight));
      if (skew > 3) say("поля метки не равны", el, `${skew} px ${text(el)}`);
    }
    // Метка того же тона, что панель под ней, и без края: видна как сдвинутый текст.
    if (el.matches(".badge")) {
      const tone = (color) => (color.match(/[\d.]+/g) || []).map(Number);
      const solid = (color) => tone(color).length === 3 || tone(color)[3] > 0.9;
      let under = el.parentElement;
      while (under && !solid(getComputedStyle(under).backgroundColor)) under = under.parentElement;
      const own = style.backgroundColor;
      if (under && solid(own) && (!solid(style.borderTopColor) || style.borderTopColor === own)) {
        const back = tone(getComputedStyle(under).backgroundColor);
        const far = Math.max(
          ...tone(own)
            .slice(0, 3)
            .map((v, i) => Math.abs(v - back[i])),
        );
        if (far < 7) say("метка слилась с фоном", el, `${far} ${text(el)}`);
      }
    }
  }
  // Форма, где закрыты все поля: роли без правки нужны слова, а не серые поля.
  for (const form of document.querySelectorAll("dialog[open]")) {
    const fields = [...form.querySelectorAll("input, select, textarea")].filter((el) =>
      all.includes(el),
    );
    if (fields.length > 1 && fields.every((el) => el.matches(":disabled")))
      say("форма из серых полей", form, `${fields.length} ${text(form)}`.slice(0, 50));
  }
  // Повтор: соседние строки одного блока говорят одно и то же.
  const same = (value) => value.replace(/[^\p{L}\p{N}]/gu, "").toLowerCase();
  for (const el of all) {
    const parts = [...el.children]
      .filter((kid) => kid.children.length === 0)
      .map((kid) => same(kid.innerText || ""));
    const twice = parts.find((part, index) => part.length > 5 && parts.indexOf(part) !== index);
    if (twice) say("повтор", el, twice.slice(0, 50));
  }
  // Шаг между блоками рабочей области.
  const main = document.querySelector("main.page");
  const steps = [];
  if (main && !document.querySelector("dialog[open]")) {
    const kids = [...main.children].filter((kid) => kid.getBoundingClientRect().height > 0);
    for (let i = 1; i < kids.length; i += 1)
      steps.push(
        Math.round(
          kids[i].getBoundingClientRect().top - kids[i - 1].getBoundingClientRect().bottom,
        ),
      );
  }
  const title = (main?.querySelector("h1")?.innerText || "").trim();
  // Все слова экрана: по ним проверяют числа со словами, даты и коды.
  return { found, steps, title, words: root.innerText };
}

module.exports = { measure };
