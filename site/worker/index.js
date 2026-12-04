// Worker сайта almatyagroexport.kz (D-145).
// Страница: макет из содержания, тексты вставляются на сервере.
// CRM: черновик и публикация, фото, забор заявок. Ключ CRM — секрет SITE_KEY.
import schema from "../schema.json";
import defaults from "../content.json";
import {
  LAYOUTS, LEADS_PER_DAY, MAX_CONTENT, MAX_MEDIA, MEDIA_TYPES, PAGE_CSP, SECURITY_HEADERS,
  bearer, canonicalUrl, checkLead, contactHref, embedJson, escapeHtml, json, merge, problem, renderParagraphs,
  renderText, sameSecret, sha256hex, today,
} from "./core.js";

const TEXT_FORMAT = Object.fromEntries(schema.texts.map((f) => [f.key, f.format]));
const CONTACT_KIND = Object.fromEntries(schema.contacts.map((f) => [f.key, f.kind]));
const PUBLISHED = "content:published";
const DRAFT = "content:draft";
const DRAFT_TTL = 7 * 24 * 3600;

async function readJson(request, limit) {
  const size = Number(request.headers.get("content-length") || 0);
  if (size > limit) return { error: "too_large" };
  const text = await request.text();
  if (text.length > limit) return { error: "too_large" };
  try {
    return { body: JSON.parse(text) };
  } catch {
    return { error: "bad_json" };
  }
}

async function published(env) {
  const stored = await env.SITE.get(PUBLISHED, { type: "json", cacheTtl: 30 });
  return merge(defaults, stored && stored.content);
}

// Главная: макет из содержания. preview: черновик и полоса «Предпросмотр».
async function page(request, env, content, { preview = false, layout = null } = {}) {
  const chosen = LAYOUTS.includes(layout) ? layout : content.layout;
  const template = await env.ASSETS.fetch(new Request(new URL(`/_l/${chosen}.html`, request.url)));
  if (!template.ok) return problem("layout_missing", 500);
  const texts = content.texts;
  const contacts = content.contacts;
  const data = { layout: chosen, preview, turnstile: env.TURNSTILE_SITEKEY || "", ...content };
  const rewriter = new HTMLRewriter()
    .on("title", { element: (el) => { el.setInnerContent(texts["meta.title"] || ""); } })
    .on('meta[name="description"]', { element: (el) => { el.setAttribute("content", texts["meta.description"] || ""); } })
    .on("[data-t]", {
      element(el) {
        const key = el.getAttribute("data-t");
        if (!(key in texts)) return;
        el.setInnerContent(renderText(TEXT_FORMAT[key], texts[key], content.products), { html: true });
      },
    })
    .on("[data-c]", {
      element(el) {
        const key = el.getAttribute("data-c");
        el.setInnerContent(escapeHtml(contacts[key] || ""));
      },
    })
    .on("[data-href]", {
      element(el) {
        const key = el.getAttribute("data-href");
        const kind = key === "whatsapp" ? "whatsapp" : CONTACT_KIND[key];
        const href = contactHref(kind, contacts[key]);
        if (href) el.setAttribute("href", href);
        else el.removeAttribute("href");
        if (kind === "url" || kind === "whatsapp") el.setAttribute("rel", "noopener");
      },
    })
    .on("[data-if]", {
      element(el) {
        const keys = el.getAttribute("data-if").split(/\s+/);
        // Пустой контакт убирает элемент целиком: скрытая ссылка без адреса ломает доступность и обход поисковиком.
        if (!keys.some((k) => String(contacts[k] || "").trim())) el.remove();
      },
    })
    .on("[data-co]", {
      element(el) {
        const key = el.getAttribute("data-co");
        const value = content.company[key] || "";
        el.setInnerContent(key === "about" ? renderParagraphs(value) : escapeHtml(value), { html: key === "about" });
      },
    })
    .on("head", {
      element(el) {
        el.prepend(`<script id="site-data" type="application/json">${embedJson(data)}</script>`, { html: true });
        if (preview) el.append('<meta name="robots" content="noindex">', { html: true });
      },
    })
    .on("body", {
      element(el) {
        el.setAttribute("data-layout", chosen);
        if (preview) el.prepend(`<div class="preview-bar" role="status">Предпросмотр. Это ещё не на сайте. <a href="?k=${escapeHtml(new URL(request.url).searchParams.get("k") || "")}&amp;layout=${chosen === "palette" ? "task" : "palette"}">Другой макет</a></div>`, { html: true });
      },
    });
  const headers = new Headers({
    "content-type": "text/html; charset=utf-8",
    "cache-control": preview ? "no-store" : "public, max-age=0, s-maxage=30",
    "content-security-policy": PAGE_CSP,
    ...SECURITY_HEADERS,
  });
  return rewriter.transform(new Response(template.body, { headers }));
}

async function draftPage(request, env) {
  const url = new URL(request.url);
  const key = url.searchParams.get("k") || "";
  const stored = key ? await env.SITE.get(DRAFT, { type: "json" }) : null;
  if (!stored || stored.token !== (await sha256hex(key))) {
    return new Response("Ссылка предпросмотра устарела. Откройте предпросмотр из CRM ещё раз.", {
      status: 404,
      headers: { "content-type": "text/plain; charset=utf-8", ...SECURITY_HEADERS },
    });
  }
  return page(request, env, merge(defaults, stored.content), { preview: true, layout: url.searchParams.get("layout") });
}

async function crmOnly(request, env) {
  if (!env.SITE_KEY) return problem("site_key_missing", 503);
  if (!(await sameSecret(bearer(request), env.SITE_KEY))) return problem("unauthorized", 401);
  return null;
}

async function saveContent(request, env, kind) {
  const read = await readJson(request, MAX_CONTENT);
  if (read.error) return problem(read.error, read.error === "too_large" ? 413 : 400);
  const content = read.body && read.body.content;
  if (!content || typeof content !== "object" || !LAYOUTS.includes(content.layout)) return problem("bad_content", 400);
  const at = new Date().toISOString();
  if (kind === "draft") {
    const token = String(read.body.token || "");
    if (token.length < 24) return problem("bad_token", 400);
    await env.SITE.put(DRAFT, JSON.stringify({ content, token: await sha256hex(token), at }), { expirationTtl: DRAFT_TTL });
  } else {
    await env.SITE.put(PUBLISHED, JSON.stringify({ content, at, version: Number(read.body.version) || 0 }));
  }
  return json({ ok: true, at });
}

async function verifyTurnstile(env, token, ip) {
  if (!env.TURNSTILE_SECRET) return true;
  if (!token) return false;
  const form = new FormData();
  form.append("secret", env.TURNSTILE_SECRET);
  form.append("response", String(token).slice(0, 2048));
  if (ip) form.append("remoteip", ip);
  const res = await fetch("https://challenges.cloudflare.com/turnstile/v0/siteverify", { method: "POST", body: form });
  const out = await res.json().catch(() => ({}));
  return out.success === true;
}

async function takeLead(request, env) {
  const read = await readJson(request, 20_000);
  if (read.error) return problem(read.error, 400);
  const body = read.body || {};
  // Поле-ловушка: человек его не видит и не заполняет.
  if (body.website) return json({ ok: true });
  const content = await published(env);
  const checked = checkLead(body, content);
  if (checked.error) return problem(checked.error, 400);
  if (!(await verifyTurnstile(env, body.turnstile, request.headers.get("cf-connecting-ip")))) return problem("captcha", 400);
  const dayKey = `leadcount:${today()}`;
  const count = Number((await env.SITE.get(dayKey)) || 0);
  if (count >= LEADS_PER_DAY) return problem("too_many", 429);
  await env.SITE.put(dayKey, String(count + 1), { expirationTtl: 3 * 24 * 3600 });
  const at = new Date().toISOString();
  const id = `${at}-${crypto.randomUUID().slice(0, 8)}`;
  await env.SITE.put(`lead:${id}`, JSON.stringify({ id, at, ...checked.lead }), { expirationTtl: 30 * 24 * 3600 });
  return json({ ok: true });
}

async function listLeads(env) {
  const list = await env.SITE.list({ prefix: "lead:", limit: 50 });
  const leads = [];
  for (const key of list.keys) {
    const lead = await env.SITE.get(key.name, { type: "json" });
    if (lead) leads.push(lead);
  }
  return json({ leads });
}

async function ackLeads(request, env) {
  const read = await readJson(request, 20_000);
  if (read.error) return problem(read.error, 400);
  const ids = Array.isArray(read.body && read.body.ids) ? read.body.ids.slice(0, 100) : [];
  await Promise.all(ids.filter((id) => typeof id === "string" && id.length < 80).map((id) => env.SITE.delete(`lead:${id}`)));
  return json({ ok: true, deleted: ids.length });
}

async function putMedia(request, env, name) {
  const type = (request.headers.get("content-type") || "").split(";")[0].trim();
  if (!MEDIA_TYPES.includes(type)) return problem("media_type", 415);
  const data = await request.arrayBuffer();
  if (data.byteLength === 0 || data.byteLength > MAX_MEDIA) return problem("too_large", 413);
  await env.SITE.put(`media:${name}`, data, { metadata: { type } });
  return json({ ok: true, path: `/m/${name}` });
}

async function getMedia(env, name) {
  const found = await env.SITE.getWithMetadata(`media:${name}`, { type: "stream", cacheTtl: 3600 });
  if (!found || !found.value) return new Response("Нет файла", { status: 404, headers: SECURITY_HEADERS });
  return new Response(found.value, {
    headers: { "content-type": (found.metadata && found.metadata.type) || "application/octet-stream", "cache-control": "public, max-age=31536000, immutable", ...SECURITY_HEADERS },
  });
}

const MEDIA_NAME = /^[a-f0-9]{16,64}-[ls]\.(webp|jpg|png)$/;

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const path = url.pathname;
    const method = request.method;
    const canonical = canonicalUrl(url);
    if (canonical) return Response.redirect(canonical, 301);

    if (path === "/" && (method === "GET" || method === "HEAD")) return page(request, env, await published(env));
    if (path === "/preview" && method === "GET") return draftPage(request, env);
    if (path === "/api/lead" && method === "POST") return takeLead(request, env);
    if (path === "/api/health" && method === "GET") {
      const stored = await env.SITE.get(PUBLISHED, { type: "json" });
      return json({ ok: true, published_at: stored ? stored.at : null, version: stored ? stored.version : 0 });
    }
    if (path.startsWith("/m/") && method === "GET") {
      const name = path.slice(3);
      return MEDIA_NAME.test(name) ? getMedia(env, name) : problem("not_found", 404);
    }
    if (path.startsWith("/api/crm/")) {
      const denied = await crmOnly(request, env);
      if (denied) return denied;
      const route = path.slice(9);
      if (route === "publish" && method === "POST") return saveContent(request, env, "published");
      if (route === "draft" && method === "POST") return saveContent(request, env, "draft");
      if (route === "leads" && method === "GET") return listLeads(env);
      if (route === "leads/ack" && method === "POST") return ackLeads(request, env);
      if (route.startsWith("media/") && method === "PUT") {
        const name = route.slice(6);
        return MEDIA_NAME.test(name) ? putMedia(request, env, name) : problem("bad_name", 400);
      }
      return problem("not_found", 404);
    }
    if (path.startsWith("/api/")) return problem("not_found", 404);
    // Шаблоны макетов открываются только через главную.
    if (path.startsWith("/_l/")) return new Response("Нет страницы", { status: 404, headers: SECURITY_HEADERS });
    const asset = await env.ASSETS.fetch(request);
    const headers = new Headers(asset.headers);
    for (const [k, v] of Object.entries(SECURITY_HEADERS)) headers.set(k, v);
    if (/^\/(media|vendor|fonts)\//.test(path)) headers.set("cache-control", "public, max-age=604800");
    return new Response(asset.body, { status: asset.status, headers });
  },
};
