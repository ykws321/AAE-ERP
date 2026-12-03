import { createContext, useContext, useEffect } from "react";

// Просьба открыть диалог в разделе «Сообщения». Её ставит карточка клиента или сделки.
// Открыть диалог в «Сообщениях». text — черновик в поле ввода: менеджер правит и отправляет сам.
export const OpenDialog = createContext<(dialogId: number, text?: string) => void>(() => {});

// Просьба открыть раздел меню и, если нужно, его представление. Её ставит экран дня (S46).
export const OpenSection = createContext<(section: string, view?: string) => void>(() => {});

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

// Заголовок страницы, который ставит каркас: представление или раздел (shell.pageTitle).
export const PageHeading = createContext<string>("");

// Каркас даёт разделу место для представлений. Раздел ставит их через useViews.
export const ViewsSlot = createContext<(views: SectionViews | null) => void>(() => {});

// Раздел показывает свои представления в каркасе. pick должен быть постоянной функцией
// (например, setState). Раздел ушёл с экрана: колонка представлений закрывается.
export function useViews(items: ViewItem[] | null, current: string, pick: (key: string) => void) {
  const set = useContext(ViewsSlot);
  const key = items ? JSON.stringify(items) : "";
  useEffect(() => {
    set(key ? { items: JSON.parse(key) as ViewItem[], current, pick } : null);
  }, [set, key, current, pick]);
  useEffect(() => () => set(null), [set]);
}
