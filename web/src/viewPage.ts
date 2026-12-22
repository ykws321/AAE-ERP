// Страница списка помнит вид, для которого она загружена (T62). Пока новый вид загружается, экран
// пишет «Загрузка…»: старые строки под новым заголовком читались бы как ответ нового вида.
export type OfView<T> = T & { view: string };

export function ofView<T extends { view: string }>(page: T | null, view: string): T | null {
  return page && page.view === view ? page : null;
}
