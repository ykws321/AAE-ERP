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
      if (el.matches("input, textarea") && el.placeholder && !el.value) {
        const pen = document.createElement("canvas").getContext("2d");
        pen.font = style.font;
        // Без межбуквенного интервала замер шире настоящего текста.
        if (style.letterSpacing !== "normal") pen.letterSpacing = style.letterSpacing;
        // У type=search clientWidth уже без отступов: считаем от рамки.
        const room = ["paddingLeft", "paddingRight", "borderLeftWidth", "borderRightWidth"].reduce(
          (left, side) => left - parseFloat(style[side]),
          el.offsetWidth,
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
    if (words && parseFloat(style.fontSize) < 11)
      say("мелкий текст", el, `${style.fontSize} ${text(el)}`);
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
  return { found, steps, title: (main?.querySelector("h1")?.innerText || "").trim() };
}

module.exports = { measure };
