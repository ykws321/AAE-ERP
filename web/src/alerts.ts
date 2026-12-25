import { getJson, postJson } from "./api";
import { browserStore } from "./browser";

// Уведомление «Новое сообщение», когда CRM закрыта (T67, D-314). Включает его сам сотрудник, на
// каждом устройстве отдельно. Слова уведомления лежат в web/public/sw.js.
//   on, off — включено или нет; blocked — браузер запретил; install — iPhone даёт уведомления
//   только CRM с экрана «Домой»; none — браузер уведомлений не умеет.
export type AlertsState = "on" | "off" | "blocked" | "install" | "none";

const API = "/api/v1/alerts/push";
// Кто включил уведомления на этом устройстве: за другого сотрудника CRM их не включает.
const OWNER = "aae.alerts.owner";
// Подсказку в «Сообщениях» человек закрыл.
const HINT = "aae.alerts.hint";

function read(key: string): string | null {
  try {
    return browserStore()?.getItem(key) ?? null;
  } catch {
    return null;
  }
}

function write(key: string, value: string | null): void {
  try {
    if (value === null) browserStore()?.removeItem(key);
    else browserStore()?.setItem(key, value);
  } catch {
    // Браузер запретил хранилище: уведомления придут, а выбор спросим снова.
  }
}

const able = () =>
  "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

async function worker(): Promise<ServiceWorkerRegistration | null> {
  return able() ? ((await navigator.serviceWorker.getRegistration()) ?? null) : null;
}

export async function alertsState(who: number): Promise<AlertsState> {
  const place = await worker();
  if (!place) return !able() && /iPhone|iPad/.test(navigator.userAgent) ? "install" : "none";
  if (Notification.permission === "denied") return "blocked";
  const ready = Notification.permission === "granted" && read(OWNER) === String(who);
  return ready && (await place.pushManager.getSubscription()) ? "on" : "off";
}

function bytes(key: string): Uint8Array<ArrayBuffer> {
  const raw = atob(key.replaceAll("-", "+").replaceAll("_", "/"));
  return Uint8Array.from(raw, (sign) => sign.charCodeAt(0));
}

// Адрес привязан к ключу CRM. Ключ сменился — старый адрес не работает, нужен новый.
function sameKey(found: PushSubscription, key: Uint8Array): boolean {
  const own = found.options.applicationServerKey;
  return own !== null && String(new Uint8Array(own)) === String(key);
}

async function connect(who: number): Promise<void> {
  const place = await worker();
  if (!place) return;
  const key = bytes((await getJson<{ key: string }>(API)).key);
  let found = await place.pushManager.getSubscription();
  if (found && !sameKey(found, key)) {
    await found.unsubscribe();
    found = null;
  }
  found ??= await place.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: key,
  });
  await postJson(API, { endpoint: found.endpoint });
  write(OWNER, String(who));
}

// Браузер спрашивает разрешение только по нажатию кнопки.
export async function turnOnAlerts(who: number): Promise<AlertsState> {
  if ((await Notification.requestPermission()) === "granted") await connect(who);
  return alertsState(who);
}

export async function turnOffAlerts(who: number): Promise<AlertsState> {
  const found = await (await worker())?.pushManager.getSubscription();
  if (found) {
    await postJson(`${API}/off`, { endpoint: found.endpoint });
    await found.unsubscribe();
  }
  write(OWNER, null);
  return alertsState(who);
}

export async function checkAlerts(): Promise<void> {
  const found = await (await worker())?.pushManager.getSubscription();
  if (found) await postJson(`${API}/check`, { endpoint: found.endpoint });
}

// Вход закрыли и открыли снова, браузер сменил адрес: CRM узнаёт об этом при каждом открытии.
export async function keepAlerts(who: number): Promise<void> {
  if (read(OWNER) !== String(who)) return;
  if (able() && Notification.permission === "granted") await connect(who);
}

// Человек открыл «Сообщения»: уведомление своё дело сделало.
export async function clearAlerts(): Promise<void> {
  const shown = (await (await worker())?.getNotifications({ tag: "chat" })) ?? [];
  shown.forEach((note) => note.close());
}

export const hintClosed = () => read(HINT) === "1";
export const closeHint = () => write(HINT, "1");
