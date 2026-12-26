import { createContext, useCallback, useContext, useLayoutEffect, useRef, useState } from "react";

// Просьба открыть диалог в разделе «Сообщения». Её ставит карточка клиента или сделки.
// Открыть диалог в «Сообщениях». text — черновик в поле ввода: менеджер правит и отправляет сам.
// kind — какой список стоит рядом: из «Ждут ответа» человек попадает в ту же очередь (T62).
// null — писать клиентам сотрудник не может: имя остаётся текстом, кнопки диалога нет.
export const OpenDialog = createContext<
  ((dialogId: number, text?: string, kind?: string) => void) | null
>(null);

// Просьба открыть раздел меню и, если нужно, его представление. Её ставит экран дня (S46).
export const OpenSection = createContext<(section: string, view?: string) => void>(() => {});

// Разделы меню сотрудника: ссылка в чужой раздел привела бы к отказу (T62).
export const MenuCodes = createContext<string[]>([]);

// Перейти в другое представление своего раздела по кнопке сотрудника: «Открыть» у шаблона прайса.
// «Назад» вернёт прошлое. Свой setView раздела историю не пишет: так он ставит первое сам (D-201).
export const GoView = createContext<(view: string) => void>(() => {});

// Открыть карточку клиента поверх любого раздела (T62): из заказа, сделки, претензии, «Моего дня».
// null — раздела «Клиенты» у сотрудника нет, имя клиента остаётся текстом.
export const OpenClient = createContext<((clientId: number) => void) | null>(null);

// Растёт, когда эта карточка закрылась: окно под ней читает себя заново (useCardClosed).
export const CardTurn = createContext(0);

// Открыть заказ поверх любого раздела (T62): из отчёта и претензии. null — раздела «Заказы» нет.
export const OpenOrder = createContext<((orderId: number) => void) | null>(null);

// Диалоги с непрочитанными сообщениями: число у «Сообщений» в меню (T66). Открытые «Сообщения»
// сообщают своё число сами: в меню и в разделе всегда одно и то же.
export const Unread = createContext(0);
export const TellUnread = createContext<(count: number) => void>(() => {});

// Числа в меню (T62). claims: претензии ждут шага этого сотрудника. files: документам нужна замена —
// число видит тот, кто ведёт базу файлов.
// papers: документы о качестве, которых ждут клиенты (D-310). bare: файлы без товара — это число
// стоит в самом разделе, в меню его нет: клиента оно не держит.
export const Waits = createContext({ claims: 0, files: 0, papers: 0, bare: 0 });
// Обмен с 1С стоит: время, после которого CRM 1С не знает. null — обмен идёт (T62).
export const OnecSince = createContext<string | null>(null);

// Представление, с которого раздел открывается: его назвали адрес страницы, «Назад» или плитка
// дня (D-201). null — раздел начинает со своего первого.
export const StartView = createContext<string | null>(null);

// Выбранное представление раздела. Чужое или закрытое право каркас меняет на первое.
export function useStartView<T extends string = string>(first: NoInfer<T>) {
  const start = useContext(StartView) as T | null;
  return useState<T>(start ?? first);
}

// Представление раздела: строка в колонке представлений (компьютер) и капсула (телефон).
// count: число в строке. alarm: число требует действия, оно цветное.
export type ViewItem = {
  key: string;
  label: string;
  count?: number | null;
  alarm?: boolean;
};

export type SectionViews = {
  items: ViewItem[];
  current: string;
  pick: (key: string) => void;
};

// Когда ряду капсул снова встать на выбранную: сменилось представление или ширина чисел.
// Числа приходят после капсул и раздвигают ряд: выбранная уезжала за край (T62). Само число
// меняется часто и ширину не трогает: ряд, который человек прокрутил рукой, стоит на месте.
export const rowMark = (views: SectionViews): string =>
  [views.current, ...views.items.map((item) => String(item.count ?? "").length)].join("|");

// Заголовок страницы, который ставит каркас: представление или раздел (shell.pageTitle).
export const PageHeading = createContext<string>("");

// Каркас даёт разделу место для представлений. Раздел ставит их через useViews.
export const ViewsSlot = createContext<(views: SectionViews | null) => void>(() => {});

// Раздел показывает свои представления в каркасе. Раздел ушёл с экрана: колонка
// представлений закрывается. pick — любая функция: каркас получает постоянную обёртку (T49).
// Стрелка прямо в вызове давала новую функцию на каждом кадре, эффект снова ставил виды,
// каркас перерисовывал раздел — цикл «Maximum update depth exceeded» («Претензии», «Образцы»).
export function useViews(items: ViewItem[] | null, current: string, pick: (key: string) => void) {
  const set = useContext(ViewsSlot);
  const key = items ? JSON.stringify(items) : "";
  const latest = useRef(pick);
  useLayoutEffect(() => {
    latest.current = pick;
  });
  const stable = useCallback((next: string) => latest.current(next), []);
  // Каркас узнаёт о смене в том же кадре: иначе шаг «Назад» или «Вперёд» попадал между ними (T62).
  useLayoutEffect(() => {
    set(key ? { items: JSON.parse(key) as ViewItem[], current, pick: stable } : null);
  }, [set, key, current, stable]);
  useLayoutEffect(() => () => set(null), [set]);
}
