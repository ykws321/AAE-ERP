// Общий поиск (T62, круг 100): человек знает номер, телефон или имя и находит запись из любого
// раздела. Ищет каждый раздел сам, своим же запросом: права проверяет он, а раздел, которого в
// меню нет, не спрашиваем.
import { getJson } from "./api";
import { dialogFacts, dialogName, nameText } from "./dialogName";
import { DOT, formatMoment, formatPhone, says } from "./format";
import { leftMark, money } from "./orders";
import type { Card } from "./place";
import { freeText, stockColumns } from "./products";
import { t } from "./strings";
import type { ChatDialog, Claim, Client, ClientPage, OrderList, OrderRow } from "./types";
import type { Product, ProductPage } from "./types";

// Список раздела с уже набранным текстом. field — имя поля поиска (useKept).
type ToList = { section: string; view: string; field: string; text: string };
// Куда ведёт строка: окно записи, диалог или список.
export type Go = { card: Card } | { dialog: number } | ToList;
export type Found = { key: string; title: string; note: string; go: Go };
// failed — раздел не ответил: остальные группы видны, а о нём сказано отдельно.
export type FoundGroup = {
  section: string;
  items: Found[];
  total: number;
  all: ToList;
  failed: boolean;
};

// Строк в группе. Остальные — в самом разделе: туда ведёт «Показать все».
export const FEW = 5;

const facts = (parts: (string | null | undefined | false)[]) => parts.filter(Boolean).join(DOT);

// «8 700 000 44» и «+7 700 000 44» — 1 номер. Меньше 4 цифр — не телефон.
function rings(phone: string, text: string): boolean {
  const digits = text.replace(/\D/g, "");
  if (digits.length < 4) return false;
  return phone.includes(digits) || (digits[0] === "8" && phone.includes(`7${digits.slice(1)}`));
}

export function clientFound(row: Client, text: string): Found {
  const title = nameText(row.name);
  // У клиента несколько людей: строка называет того, кого искали, а не основного.
  const hit = row.contacts.find((item) => rings(item.phone, text) || says(item.name, text));
  const main = row.contacts.find((item) => item.is_primary) ?? row.contacts[0];
  const phone = (hit ?? main)?.phone ?? "";
  // Клиент без имени назван номером: второй раз номер под ним не стоит.
  const second = nameText(phone) === title ? "" : formatPhone(phone);
  return {
    key: `client-${row.id}`,
    title,
    note: facts([hit?.name, second, row.city, row.manager_name || row.owner_name]),
    go: { card: { kind: "client", id: row.id } },
  };
}

export function orderFound(row: OrderRow, text: string): Found {
  return {
    key: `order-${row.id}`,
    title: facts([t.orders.title(row.id), nameText(row.client_name)]),
    note: facts([
      row.waybill && t.payments.waybill(row.waybill),
      row.bill && t.payments.bill(row.bill),
      t.orderStages[row.stage] ?? row.stage,
      row.total !== null && money(row.total),
      leftMark(row),
      says(row.ship_to, text) && row.ship_to,
      formatMoment(row.created_at),
    ]),
    go: { card: { kind: "order", id: row.id } },
  };
}

export function claimFound(row: Claim): Found {
  return {
    key: `claim-${row.id}`,
    title: facts([t.claims.title(row.id), nameText(row.client.name)]),
    note: facts([t.claims.status[row.status], row.product?.name]),
    go: { card: { kind: "claim", id: row.id } },
  };
}

export function productFound(row: Product, page: ProductPage): Found {
  const free = [row.free_without, row.free_with];
  const stock = stockColumns(page).map((name, at) => `${name}: ${freeText(free[at], row.unit)}`);
  return {
    key: `product-${row.id}`,
    title: row.name,
    note: facts([row.code, ...stock]),
    go: { section: "products", view: "list", field: "products.text", text: row.code },
  };
}

export function dialogFound(row: ChatDialog): Found {
  return {
    key: `dialog-${row.id}`,
    title: dialogName(row),
    note: facts(dialogFacts(row, [row.client, row.channel])),
    go: { dialog: row.id },
  };
}

type Page = { items: Found[]; total: number };
type Source = {
  section: string;
  view: string;
  field: string;
  ask: (query: { q: string; limit: number }) => Promise<Page>;
};

const SOURCES: Source[] = [
  {
    ...{ section: "clients", view: "list", field: "clients.text" },
    ask: async (query) => {
      const page = await getJson<ClientPage>("/api/v1/clients", query);
      return { items: page.items.map((row) => clientFound(row, query.q)), total: page.total };
    },
  },
  {
    ...{ section: "orders", view: "list", field: "orders.text" },
    ask: async (query) => {
      const page = await getJson<OrderList>("/api/v1/orders/list", query);
      return { items: page.items.map((row) => orderFound(row, query.q)), total: page.total };
    },
  },
  {
    ...{ section: "products", view: "list", field: "products.text" },
    ask: async (query) => {
      const page = await getJson<ProductPage>("/api/v1/products", query);
      return { items: page.items.map((row) => productFound(row, page)), total: page.total };
    },
  },
  {
    ...{ section: "claims", view: "", field: "" },
    ask: async (query) => {
      type Claims = { items: Claim[]; total: number };
      const page = await getJson<Claims>("/api/v1/claims", { view: "all", ...query });
      return { items: page.items.map(claimFound), total: page.total };
    },
  },
  {
    ...{ section: "chat", view: "", field: "chat.text" },
    ask: async (query) => {
      type Dialogs = { items: ChatDialog[]; total: number };
      const page = await getJson<Dialogs>("/api/v1/chat/dialogs", query);
      return { items: page.items.map(dialogFound), total: page.total };
    },
  },
];

export const findable = (menu: string[]): string[] =>
  SOURCES.map((item) => item.section).filter((code) => menu.includes(code));

// Короткое число — номер заказа или претензии: они стоят первыми. Иначе первым стоит клиент.
const isNumber = (text: string) => /^(?:№|#)?\s*\d{1,6}$/.test(text.trim());
const BY_NUMBER = ["orders", "claims", "products", "clients", "chat"];
// «Претензия № 1», скопированная с экрана, — это претензия, а не заказ № 1 (T62, круг 113).
const isClaim = (text: string) => /^претензи[яию]\s/i.test(text.trim());
const CLAIM_FIRST = ["claims", ...BY_NUMBER.filter((code) => code !== "claims")];

export async function findAll(menu: string[], text: string): Promise<FoundGroup[]> {
  const mine = SOURCES.filter((item) => menu.includes(item.section));
  const order = isClaim(text) ? CLAIM_FIRST : isNumber(text) ? BY_NUMBER : null;
  if (order) mine.sort((one, two) => order.indexOf(one.section) - order.indexOf(two.section));
  const pages = await Promise.allSettled(mine.map((item) => item.ask({ q: text, limit: FEW })));
  // Не ответил ни один раздел: окно называет причину, например «Нет связи».
  const broken = pages.filter((page) => page.status === "rejected");
  if (broken.length === pages.length && broken.length > 0) throw broken[0].reason;
  return mine
    .map(({ section, view, field }, at) => {
      const page = pages[at];
      const found = page.status === "fulfilled" ? page.value : { items: [], total: 0 };
      const all = { section, view, field, text };
      return { section, ...found, all, failed: page.status === "rejected" };
    })
    .filter((group) => group.items.length > 0 || group.failed);
}
