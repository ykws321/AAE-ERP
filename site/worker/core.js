// Чистые функции Worker сайта: тексты, ссылки, ключ, ответы, заявка.
// Полную проверку содержания делает CRM (backend/apps/website). Здесь — безопасный вывод.

export const LAYOUTS = ["palette", "task"];
export const MAX_CONTENT = 600_000;
export const MAX_MEDIA = 3_000_000;
export const MEDIA_TYPES = ["image/webp", "image/jpeg", "image/png"];
export const LEADS_PER_DAY = 300;

const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ESC[c]);

// Содержание: недостающие поля берутся из заводского содержания, лишние поля не мешают.
export function merge(defaults, content) {
  const c = content && typeof content === "object" ? content : {};
  const pick = (key) => (c[key] && typeof c[key] === "object" ? c[key] : {});
  const list = (key) => (Array.isArray(c[key]) ? c[key] : defaults[key]);
  return {
    layout: LAYOUTS.includes(c.layout) ? c.layout : defaults.layout,
    contacts: { ...defaults.contacts, ...pick("contacts") },
    company: { ...defaults.company, ...pick("company") },
    texts: { ...defaults.texts, ...pick("texts") },
    cats: list("cats"),
    products: list("products"),
    tasks: list("tasks"),
    hits: list("hits"),
  };
}

// Текст поля в HTML по формату из schema.json.
export function renderText(format, value, products = []) {
  const text = String(value ?? "");
  if (format === "lines") {
    return text
      .split("\n")
      .filter((line) => line.trim())
      .map((line) => `<span class="ln"><span class="ln__in">${escapeHtml(line.trim())}</span></span>`)
      .join("");
  }
  if (format === "br") return text.split("\n").map(escapeHtml).join("<br>");
  if (format === "say") {
    const known = new Set(products.map((p) => p.id));
    return text
      .split(/\s+/)
      .filter(Boolean)
      .map((word) => {
        const m = /^\{([a-z0-9-]{1,40})\}$/.exec(word);
        if (m && known.has(m[1])) return `<span class="pl" data-p="${m[1]}"></span>`;
        return `<span class="w">${escapeHtml(word)}</span>`;
      })
      .join(" ");
  }
  return escapeHtml(text);
}

// Абзацы: пустая строка или перенос делит текст.
export const renderParagraphs = (value) =>
  String(value ?? "")
    .split(/\n+/)
    .map((p) => p.trim())
    .filter(Boolean)
    .map((p) => `<p>${escapeHtml(p)}</p>`)
    .join("");

const digits = (value) => String(value ?? "").replace(/\D/g, "");

// Ссылка поля контакта. Пустая строка: ссылки нет.
export function contactHref(kind, value) {
  const v = String(value ?? "").trim();
  if (!v) return "";
  if (kind === "phone") return digits(v).length >= 7 ? `tel:+${digits(v)}` : "";
  if (kind === "whatsapp") return digits(v).length >= 7 ? `https://wa.me/${digits(v)}` : "";
  if (kind === "email") return /^[^\s@<>"']+@[^\s@<>"']+\.[a-z]{2,}$/i.test(v) ? `mailto:${v}` : "";
  if (kind === "url") return /^https:\/\/[^\s<>"']+$/i.test(v) ? v : "";
  return "";
}

// JSON внутри <script type="application/json">: без «</script>» и без разрывов строк JS.
export const embedJson = (data) =>
  JSON.stringify(data)
    .replace(/</g, "\\u003c")
    .replace(/>/g, "\\u003e")
    .replace(/&/g, "\\u0026")
    .replace(/\u2028/g, "\\u2028")
    .replace(/\u2029/g, "\\u2029");

const enc = new TextEncoder();

async function digest(text) {
  return new Uint8Array(await crypto.subtle.digest("SHA-256", enc.encode(String(text))));
}

export async function sha256hex(text) {
  return [...(await digest(text))].map((b) => b.toString(16).padStart(2, "0")).join("");
}

// Сравнение без утечки по времени: сравниваем хеши одной длины.
export async function sameSecret(given, expected) {
  if (!given || !expected) return false;
  const [a, b] = await Promise.all([digest(given), digest(expected)]);
  if (crypto.subtle.timingSafeEqual) return crypto.subtle.timingSafeEqual(a, b);
  let diff = 0;
  for (let i = 0; i < a.length; i += 1) diff |= a[i] ^ b[i];
  return diff === 0;
}

export function bearer(request) {
  const value = request.headers.get("authorization") || "";
  return value.startsWith("Bearer ") ? value.slice(7).trim() : "";
}

export const SECURITY_HEADERS = {
  "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
  "Cross-Origin-Opener-Policy": "same-origin",
};

// Cloudflare сам ставит на страницу бесплатную веб-аналитику: её скрипт и отправка разрешены (W02).
export const PAGE_CSP = [
  "default-src 'self'",
  "script-src 'self' https://challenges.cloudflare.com https://static.cloudflareinsights.com",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "media-src 'self' blob:",
  "font-src 'self'",
  "connect-src 'self' https://challenges.cloudflare.com https://cloudflareinsights.com",
  "frame-src https://challenges.cloudflare.com",
  "frame-ancestors 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "object-src 'none'",
].join("; ");

export function json(data, status = 200, extra = {}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", ...SECURITY_HEADERS, ...extra },
  });
}

export const problem = (code, status) => json({ error: code }, status);

const clean = (value, max) => String(value ?? "").replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g, "").trim().slice(0, max);

// Полный номер, как его читает CRM: «+7 701 …», «8 701 …», «701 …», «727 …». Номер другой страны — с «+».
// «255-66-77» CRM не наберёт: код города знает только клиент, и спросить его можно только здесь.
export function fullPhone(text) {
  if (!/^[+\d\s()\-]+$/.test(text)) return false;
  const d = digits(text);
  if (!/^\s*\+/.test(text)) return /^[78]?[79]\d{9}$/.test(d);
  return d[0] === "7" ? /^7[79]\d{9}$/.test(d) : d.length >= 11 && d.length <= 15;
}

// Заявка с сайта: поля, длина, товары из каталога. Ответ: { lead } или { error }.
export function checkLead(body, content) {
  if (!body || typeof body !== "object") return { error: "bad_request" };
  const phone = clean(body.phone, 40);
  if (!fullPhone(phone)) return { error: "phone" };
  const products = new Map((content.products || []).map((p) => [p.id, p]));
  const raw = Array.isArray(body.items) ? body.items.slice(0, 60) : [];
  const items = [];
  for (const item of raw) {
    const p = products.get(item && item.id);
    if (!p) continue;
    const qty = Number(item.qty);
    items.push({ id: p.id, name: p.name, pack: p.pack, kg: p.kg, price: p.price ?? null, qty: Number.isFinite(qty) && qty > 0 && qty <= 10000 ? Math.round(qty) : 1 });
  }
  return {
    lead: {
      name: clean(body.name, 80),
      phone,
      company: clean(body.company, 120),
      comment: clean(body.comment, 1000),
      items,
      layout: LAYOUTS.includes(body.layout) ? body.layout : "",
    },
  };
}

// Адрес с www ведёт на основной адрес: 1 сайт — 1 адрес для поисковиков (W02).
export function canonicalUrl(url) {
  if (!url.hostname.startsWith("www.")) return null;
  const target = new URL(url);
  target.hostname = url.hostname.slice(4);
  target.protocol = "https:";
  return target.toString();
}

export const today = (now = new Date()) => now.toISOString().slice(0, 10);
