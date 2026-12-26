// Длинные данные (T62, круг 47): имена из 1С бывают до 100 знаков, а в пробной базе — до 34.
// Подменяет ответы сервера на чтение: база и запись не меняются. Включает AUDIT_LONG=1 в audit.cjs и doors.cjs.
const PERSON = "Кенжебекова-Абдрахманова Айгерим Сериккызы";
const CLIENT = "ТОО «Казахстанско-Российская кондитерская фабрика Алматинские сладости»";
const GOODS = "термостабильная с кусочками ягод и орехов для слоёных изделий, ведро 12,5 кг";
const NOTE =
  "Просит звонить только после 15:00, документы отправлять бухгалтеру, а копию — на склад";

const people =
  /^(owner|author|by|manager|(owner|manager)_name|contact_person|(?!matched)[a-z]+_by)$/;
const clients = /^(client|client_name|partner|contractor)$/;
const goods = /^(product|product_name)$/;
const notes = /^(note|address|comment)$/;
const money = /sum|debt|revenue|margin|cost|forecast|overdue|total$|check$|value/;
// Эти строки из цифр — не числа: код, номер, телефон, ключ.
const codes =
  /code|number|phone|bin|iin|article|key|version|_id$|^id$|time|^day$|date|_at$|month|model/;

function longer(value, key, inside) {
  if (Array.isArray(value)) return value.map((one) => longer(one, key, inside));
  if (value && typeof value === "object")
    return Object.fromEntries(
      Object.entries(value).map(([name, one]) => [name, longer(one, name, value)]),
    );
  if (typeof value === "number") return money.test(key) && value > 999 ? 987654321 : value;
  if (typeof value !== "string" || !value.trim()) return value;
  if (people.test(key)) return PERSON;
  if (clients.test(key)) return CLIENT;
  if (goods.test(key)) return `${value} ${GOODS}`;
  if (notes.test(key)) return NOTE;
  if (key === "name" && inside)
    return "phone" in inside || "phones" in inside || "city" in inside
      ? CLIENT
      : "unit" in inside || "article" in inside
        ? `${value} ${GOODS}`
        : value;
  if (key === "city") return "Усть-Каменогорск";
  // Сумма и количество приходят строкой: до 9 цифр, как у годового оборота.
  if (!codes.test(key) && /^[1-9]\d{2,}(\.\d+)?$/.test(value) && Number(value) < 1e9)
    return "987654321.00";
  return value;
}

async function longAnswers(page) {
  let changed = 0;
  await page.route("**/api/v1/**", async (route) => {
    // fallback, а не continue: записи у обхода кнопок обрывает его собственный обработчик.
    if (route.request().method() !== "GET" || /\/(me|csrf)$/.test(route.request().url()))
      return route.fallback();
    const answer = await route.fetch().catch(() => null);
    if (!answer) return route.abort().catch(() => {});
    if (!answer.ok() || !/json/.test(answer.headers()["content-type"] ?? ""))
      return route.fulfill({ response: answer }).catch(() => {});
    const before = await answer.text();
    const after = JSON.stringify(longer(JSON.parse(before), "", null));
    if (after.length !== before.length) changed += 1;
    await route.fulfill({ response: answer, body: after }).catch(() => {});
  });
  // Обход печатает число: 0 изменённых ответов значит, что проверки не было.
  return () => changed;
}

module.exports = { longAnswers, longer };
