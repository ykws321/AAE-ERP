// Пустые данные (T62, круг 129): необязательное поле не заполнено, и подпись выходит «№ :» или ««»».
// Подменяет ответы сервера на чтение: поле, которое по схеме может быть пустым, приходит пустым.
// База и запись не меняются. AUDIT_BLANK=<файл схемы> в audit.cjs; файл пишет blank_schema.py.
const fs = require("node:fs");

function blanker(doc) {
  const named = (node) =>
    node && node.$ref ? doc.schemas[node.$ref.split("/").pop()] : (node ?? {});
  const empty = new Set(doc.blank);
  const strip = (value, raw, key) => {
    const node = named(raw);
    if (value === null || value === undefined) return value;
    const options = node.anyOf ?? node.allOf;
    if (options) {
      const rest = options.filter((one) => one.type !== "null");
      // Вложенный объект остаётся: без него на экране не было бы и его полей.
      const leaf = rest.every((one) => !one.$ref && one.type !== "array" && one.type !== "object");
      if (leaf && rest.length < options.length) return null;
      return strip(value, rest[0], key);
    }
    if (Array.isArray(value)) return value.map((one) => strip(one, node.items, key));
    if (typeof value === "object")
      return Object.fromEntries(
        Object.entries(value).map(([name, one]) => [
          name,
          strip(one, node.properties?.[name], name),
        ]),
      );
    return typeof value === "string" && empty.has(key) ? "" : value;
  };
  const routes = Object.entries(doc.paths).map(([path, schema]) => [
    new RegExp(`^${path.replace(/\{[^}]+\}/g, "[^/]+")}$`),
    schema,
    (path.match(/\{/g) ?? []).length,
  ]);
  // Путь без переменных раньше: «/deals/meta» — не сделка с номером «meta».
  routes.sort((a, b) => a[2] - b[2]);
  return (path, body) => {
    const route = routes.find(([mask]) => mask.test(path));
    return route ? strip(body, route[1], "") : body;
  };
}

async function blankAnswers(page, file) {
  const blank = blanker(JSON.parse(fs.readFileSync(file, "utf-8")));
  let changed = 0;
  await page.route("**/api/v1/**", async (route) => {
    const { pathname } = new URL(route.request().url());
    // fallback, а не continue: запись идёт к защите обхода, которая её обрывает (doors.cjs).
    if (route.request().method() !== "GET" || /\/(me|csrf)$/.test(pathname))
      return route.fallback();
    const answer = await route.fetch().catch(() => null);
    if (!answer) return route.abort().catch(() => {});
    if (!answer.ok() || !/json/.test(answer.headers()["content-type"] ?? ""))
      return route.fulfill({ response: answer }).catch(() => {});
    const before = await answer.json();
    const after = JSON.stringify(blank(pathname, before));
    if (after !== JSON.stringify(before)) changed += 1;
    await route.fulfill({ response: answer, body: after }).catch(() => {});
  });
  return () => changed;
}

module.exports = { blankAnswers, blanker };
