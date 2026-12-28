// Обучение на экране (T103, D-381): какие шаги видит человек и на что они показывают. Шаг говорит
// только о том, что есть у этого сотрудника: о его разделах и его кнопках.
import { createContext, useContext, useEffect } from "react";
import type { Me } from "./api";
import { findable } from "./find";
import { t } from "./strings";

// Те же главы пускает сервер (accounts.service.GUIDE_CHAPTERS). start — знакомство при первом
// входе, остальные идут 1 раз, когда человек впервые открыл такое окно.
export const CHAPTERS = ["start", "dialog", "client", "deal", "order"] as const;
export type Chapter = (typeof CHAPTERS)[number];

export type GuideStep = {
  key: string;
  // Раздел, который шаг открывает, и его представление.
  section?: string;
  view?: string;
  // На что показывает шаг: имя из TARGETS. Нет места на экране — карточка стоит посередине.
  target?: string;
};

// Места на экране. Берём первое видимое: у телефона и компьютера они разные.
export const TARGETS: Record<string, string[]> = {
  menu: [".rail .nav", ".tabbar"],
  find: [".rail-find", ".topbar-find"],
  account: [".rail .who", ".topbar-actions"],
  // У раздела с 1 представлением колонки или ряда нет: шаг показывает на сам раздел.
  views: [".view-list", ".view-chips", "main"],
  // Цен из 1С ещё нет — нет и кнопки «Отправить клиенту»: шаг показывает на раздел.
  button: ["main .head-actions .primary", "main"],
  // Номеров у человека ещё нет — нет и списка: шаг показывает на раздел.
  chats: [".chat-list", "main"],
  composer: [".composer"],
  tools: [".chat-tools", ".chat-tools-toggle"],
  person: [".chat .client-panel", ".chat-profile-toggle"],
  phones: ["dialog .phones"],
  dealSteps: ["dialog .stage-steps"],
  dealTask: ["dialog .task-add"],
  orderSteps: ["dialog .order-steps"],
  orderActions: ["dialog .order-actions"],
};

// needs — право, без которого кнопки нет. not — роли, у которых на этом экране её нет.
type Rule = GuideStep & { needs?: string; not?: string[] };

// Шаги разделов. Порядок разделов — порядок меню сотрудника.
const SECTIONS: Record<string, Rule[]> = {
  my_day: [
    { key: "my_day", target: "views" },
    { key: "lead", target: "button", needs: "deals.work", not: ["director"] },
  ],
  chat: [{ key: "chat", target: "chats" }],
  clients: [
    { key: "clients", view: "list", target: "views" },
    { key: "board", view: "board", target: "views", needs: "deals.work" },
  ],
  orders: [
    { key: "orders", target: "views" },
    { key: "order_new", target: "button", needs: "orders.work" },
  ],
  payments: [{ key: "payments", target: "views" }],
  products: [{ key: "products", target: "views" }],
  prices: [
    { key: "prices", target: "views" },
    { key: "price_send", target: "button", needs: "prices.send" },
  ],
  stock: [{ key: "stock", target: "views" }],
  samples: [{ key: "samples", target: "views" }],
  claims: [{ key: "claims", target: "views" }],
  documents: [{ key: "documents", target: "views" }],
  campaigns: [{ key: "campaigns", target: "views" }],
  site: [{ key: "site", target: "views" }],
  reports: [{ key: "reports", target: "views" }],
  catalog_queue: [{ key: "catalog_queue", target: "views" }],
  agent: [{ key: "agent", target: "views" }],
  console: [{ key: "console", target: "views" }],
  access: [{ key: "access", target: "views" }],
  audit: [{ key: "audit", target: "views" }],
};

const WINDOWS: Record<Exclude<Chapter, "start">, Rule[]> = {
  dialog: [
    { key: "composer", target: "composer" },
    { key: "person", target: "person" },
    { key: "tools", target: "tools" },
  ],
  client: [
    { key: "card", target: "phones" },
    { key: "card_work", needs: "deals.work" },
  ],
  deal: [
    { key: "deal_steps", target: "dealSteps" },
    { key: "deal_task", target: "dealTask" },
  ],
  order: [
    { key: "order_steps", target: "orderSteps" },
    { key: "order_actions", target: "orderActions" },
  ],
};

export function guideSteps(
  chapter: Chapter,
  me: Pick<Me, "menu" | "actions" | "role">,
): GuideStep[] {
  const mine = (rules: Rule[], section?: string) =>
    rules
      .filter((rule) => !rule.needs || me.actions.includes(rule.needs))
      .filter((rule) => !rule.not?.includes(me.role))
      .map(({ key, view, target }) => ({ key, section, view, target }));
  if (chapter !== "start") return mine(WINDOWS[chapter]);
  const sections = me.menu.flatMap((code) => mine(SECTIONS[code] ?? [], code));
  return [
    { key: "hello" },
    { key: "menu", target: "menu" },
    ...sections,
    ...(findable(me.menu).length > 0 ? [{ key: "find", target: "find" }] : []),
    { key: "account", target: "account" },
    { key: "finish", section: me.menu[0] },
  ];
}

// Обучение кончилось: человек прошёл его или отказался.
export const ended = (state: string | undefined): boolean =>
  state === "done" || state === "skipped";

// Прошёл ли человек обучение: слова для «Доступов». Состояние пишет вкладка сотрудника, поэтому
// чужое слово («constructor») не ищем среди свойств объекта: оно роняло раздел у директора.
export const guideState = (state: string): string =>
  Object.hasOwn(t.guide.states, state)
    ? t.guide.states[state]
    : state
      ? t.guide.going
      : t.guide.none;

// С какого шага идти: с того, на котором человек встал. Шаг ушёл вместе с правом — с начала.
export function startAt(steps: GuideStep[], state: string | undefined): number {
  return Math.max(
    0,
    steps.findIndex((step) => step.key === state),
  );
}

// Сколько минут займёт глава: около 10 секунд на шаг.
export const minutes = (steps: number): number => Math.max(1, Math.round(steps / 6));

export type Spot = { left: number; top: number; width: number; height: number };

// Первое видимое место шага.
export function findTarget(name: string | undefined, root: ParentNode = document): Element | null {
  for (const query of TARGETS[name ?? ""] ?? []) {
    for (const element of root.querySelectorAll(query)) {
      const box = element.getBoundingClientRect();
      if (box.width > 0 && box.height > 0) return element;
    }
  }
  return null;
}

const GAP = 14;
const EDGE = 12;

// Где стоит карточка шага: сбоку от места, под ним или над ним, целиком на экране. Ничего не
// влезло — внизу по центру, поверх места.
export function cardPlace(
  spot: Spot | null,
  card: { width: number; height: number },
  screen: { width: number; height: number },
): { left: number; top: number } {
  const fitX = (x: number) => Math.max(EDGE, Math.min(x, screen.width - card.width - EDGE));
  const fitY = (y: number) => Math.max(EDGE, Math.min(y, screen.height - card.height - EDGE));
  const middle = (screen.width - card.width) / 2;
  if (!spot) return { left: fitX(middle), top: fitY((screen.height - card.height) / 2) };
  const right = spot.left + spot.width + GAP;
  const left = spot.left - GAP - card.width;
  if (right + card.width <= screen.width - EDGE) return { left: right, top: fitY(spot.top) };
  if (left >= EDGE) return { left, top: fitY(spot.top) };
  const under = spot.top + spot.height + GAP;
  const over = spot.top - GAP - card.height;
  const x = fitX(spot.left + spot.width / 2 - card.width / 2);
  if (under + card.height <= screen.height - EDGE) return { left: x, top: under };
  if (over >= EDGE) return { left: x, top: over };
  return { left: fitX(middle), top: fitY(screen.height) };
}

// Окно просит показать свою главу. Каркас решает: человек прошёл знакомство, главы ещё не видел.
export const OfferGuide = createContext<(chapter: Chapter) => void>(() => {});

// ready — окно прочитало данные: шагу есть на что показать.
export function useGuide(chapter: Chapter, ready: boolean): void {
  const offer = useContext(OfferGuide);
  useEffect(() => {
    if (ready) offer(chapter);
  }, [offer, chapter, ready]);
}
