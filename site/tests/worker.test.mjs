// Worker целиком: локальный запуск через wrangler, KV в памяти.
import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { unstable_dev } from "wrangler";
import defaults from "../content.json" with { type: "json" };

const KEY = "test-site-key-0123456789abcdefghij";
let w;
const crm = (path, body, method = "POST") => w.fetch(path, { method, headers: { authorization: `Bearer ${KEY}`, "content-type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
const content = (patch = {}) => ({ ...structuredClone(defaults), ...patch });

before(async () => {
  w = await unstable_dev("worker/index.js", { config: "wrangler.toml", vars: { SITE_KEY: KEY, TURNSTILE_SITEKEY: "" }, persist: false, logLevel: "error", experimental: { disableExperimentalWarning: true } });
});
after(async () => { if (w) await w.stop(); });

test("home page: texts from defaults, security headers, site data", async () => {
  const res = await w.fetch("/");
  assert.equal(res.status, 200);
  assert.match(res.headers.get("content-security-policy"), /frame-ancestors 'none'/);
  assert.equal(res.headers.get("x-content-type-options"), "nosniff");
  const html = await res.text();
  assert.match(html, new RegExp(`<title>${defaults.texts["meta.title"]}</title>`));
  assert.match(html, /<script id="site-data" type="application\/json">/);
  assert.match(html, /data-layout="palette"/);
});

test("empty contacts leave no hidden links without an address", async () => {
  const c = content();
  c.contacts = Object.fromEntries(Object.keys(c.contacts).map((k) => [k, ""]));
  assert.equal((await crm("/api/crm/publish", { content: c, version: 2 })).status, 200);
  const html = await (await w.fetch("/")).text();
  assert.doesNotMatch(html, /<[^>]+data-if=/);
  const anchors = [...html.matchAll(/<a\b[^>]*>/g)].map((m) => m[0]);
  assert.ok(anchors.length > 3, `checked ${anchors.length} links`);
  for (const a of anchors) assert.match(a, /\bhref=/, a);
});

test("CRM routes need the site key", async () => {
  assert.equal((await w.fetch("/api/crm/publish", { method: "POST", body: "{}" })).status, 401);
  const bad = await w.fetch("/api/crm/leads", { headers: { authorization: "Bearer wrong" } });
  assert.equal(bad.status, 401);
});

test("publish changes the page: layout, phone, title; text is escaped", async () => {
  const c = content({ layout: "task" });
  c.contacts = { ...c.contacts, phone: "+7 701 000 11 22" };
  c.texts = { ...c.texts, "meta.title": "Новый <b>заголовок</b>", "task.how.1": "<script>alert(1)</script>" };
  const res = await crm("/api/crm/publish", { content: c, version: 7 });
  assert.equal(res.status, 200);
  const html = await (await w.fetch("/")).text();
  assert.match(html, /data-layout="task"/);
  assert.match(html, /href="tel:\+77010001122"/);
  assert.match(html, /<title>Новый &lt;b&gt;заголовок&lt;\/b&gt;<\/title>/);
  assert.ok(!html.includes("<script>alert(1)</script>"));
  const health = await (await w.fetch("/api/health")).json();
  assert.equal(health.version, 7);
});

test("draft is seen only by its preview link", async () => {
  const token = "preview-token-abcdefghijklmnopqrstuvwxyz";
  const c = content({ layout: "palette" });
  c.texts = { ...c.texts, "palette.hero.lead": "Текст черновика" };
  assert.equal((await crm("/api/crm/draft", { content: c, token })).status, 200);
  assert.ok(!(await (await w.fetch("/")).text()).includes("Текст черновика"));
  const prev = await w.fetch(`/preview?k=${token}`);
  assert.equal(prev.status, 200);
  const html = await prev.text();
  assert.match(html, /Текст черновика/);
  assert.match(html, /preview-bar/);
  assert.match(html, /noindex/);
  assert.equal((await w.fetch("/preview?k=wrong-token-0000000000000000")).status, 404);
  const other = await (await w.fetch(`/preview?k=${token}&layout=task`)).text();
  assert.match(other, /data-layout="task"/);
});

test("lead: checked, stored, read by CRM and removed", async () => {
  const bad = await w.fetch("/api/lead", { method: "POST", body: JSON.stringify({ phone: "1" }) });
  assert.equal(bad.status, 400);
  assert.deepEqual(await bad.json(), { error: "phone" });
  const ok = await w.fetch("/api/lead", { method: "POST", body: JSON.stringify({ phone: "+7 701 222 33 44", name: "Анна", items: [{ id: "rasp" }], layout: "palette" }) });
  assert.equal(ok.status, 200);
  const trap = await w.fetch("/api/lead", { method: "POST", body: JSON.stringify({ phone: "+7 701 222 33 45", website: "x" }) });
  assert.equal(trap.status, 200);
  const list = await (await crm("/api/crm/leads", undefined, "GET")).json();
  assert.equal(list.leads.length, 1);
  assert.equal(list.leads[0].phone, "+7 701 222 33 44");
  assert.equal(list.leads[0].items[0].name, defaults.products.find((p) => p.id === "rasp").name);
  await crm("/api/crm/leads/ack", { ids: [list.leads[0].id] });
  assert.equal((await (await crm("/api/crm/leads", undefined, "GET")).json()).leads.length, 0);
});

test("media: only by key, only images, served with long cache", async () => {
  const name = "0123456789abcdef0123456789abcdef-l.webp";
  const put = await w.fetch(`/api/crm/media/${name}`, { method: "PUT", headers: { authorization: `Bearer ${KEY}`, "content-type": "image/webp" }, body: new Uint8Array([82, 73, 70, 70]) });
  assert.equal(put.status, 200);
  const bad = await w.fetch(`/api/crm/media/${name}`, { method: "PUT", headers: { authorization: `Bearer ${KEY}`, "content-type": "text/html" }, body: "<b>" });
  assert.equal(bad.status, 415);
  const get = await w.fetch(`/m/${name}`);
  assert.equal(get.status, 200);
  assert.equal(get.headers.get("content-type"), "image/webp");
  assert.match(get.headers.get("cache-control"), /immutable/);
});

test("layout templates are not open directly", async () => {
  assert.equal((await w.fetch("/_l/palette.html")).status, 404);
  assert.equal((await w.fetch("/shared/data.js")).status, 200);
});
