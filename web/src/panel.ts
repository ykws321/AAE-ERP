// Карточка клиента справа в «Сообщениях» (S62): открыта или закрыта при входе в диалог.
// Компьютер: открыта, пока человек сам её не закрыл. Телефон: закрыта, карточка закрывает ленту.
const KEY = "aae.chat.profile";

export function profileStart(store: Pick<Storage, "getItem"> | null, wide: boolean): boolean {
  if (!wide) return false;
  try {
    return store?.getItem(KEY) !== "0";
  } catch {
    // Браузер без хранилища (частный режим): карточка открыта.
    return true;
  }
}

export function rememberProfile(store: Pick<Storage, "setItem"> | null, open: boolean): void {
  try {
    store?.setItem(KEY, open ? "1" : "0");
  } catch {
    // Хранилище недоступно: выбор живёт до перезагрузки страницы.
  }
}
