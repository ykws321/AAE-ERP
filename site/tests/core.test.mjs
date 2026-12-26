import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { PAGE_CSP, canonicalUrl, checkLead, contactHref, embedJson, merge, renderParagraphs, renderText } from "../worker/core.js";
import defaults from "../content.json" with { type: "json" };

test("text formats escape the text", () => {
  assert.equal(renderText("plain", "<b>a</b>"), "&lt;b&gt;a&lt;/b&gt;");
  assert.equal(renderText("br", "a\n<b>"), "a<br>&lt;b&gt;");
  assert.equal(renderText("lines", "Начинки\n\nспеции"), '<span class="ln"><span class="ln__in">Начинки</span></span><span class="ln"><span class="ln__in">специи</span></span>');
});

test("say format puts a product mark only for a known product", () => {
  const html = renderText("say", "Мы {rasp} и {nope} <i>", [{ id: "rasp" }]);
  assert.match(html, /<span class="pl" data-p="rasp"><\/span>/);
  assert.match(html, /<span class="w">\{nope\}<\/span>/);
  assert.match(html, /&lt;i&gt;/);
});

test("contact links: only safe schemes", () => {
  assert.equal(contactHref("phone", "+7 (701) 123-45-67"), "tel:+77011234567");
  assert.equal(contactHref("whatsapp", "8 701 123 45 67"), "https://wa.me/87011234567");
  assert.equal(contactHref("email", "info@aae.kz"), "mailto:info@aae.kz");
  assert.equal(contactHref("email", "bad mail"), "");
  assert.equal(contactHref("url", "javascript:alert(1)"), "");
  assert.equal(contactHref("url", "http://x.kz"), "");
  assert.equal(contactHref("url", "https://2gis.kz/almaty"), "https://2gis.kz/almaty");
});

test("embedded JSON cannot close the script tag", () => {
  const out = embedJson({ a: "</script><script>alert(1)</script>", b: " " });
  assert.ok(!out.includes("</script>"));
  assert.ok(!out.includes(" "));
  assert.deepEqual(JSON.parse(out), { a: "</script><script>alert(1)</script>", b: " " });
});

test("merge keeps defaults for missing parts and rejects an unknown layout", () => {
  const m = merge(defaults, { layout: "label", texts: { "nav.catalog": "Товары" } });
  assert.equal(m.layout, defaults.layout);
  assert.equal(m.texts["nav.catalog"], "Товары");
  assert.equal(m.texts["cat.title"], defaults.texts["cat.title"]);
  assert.equal(m.products.length, defaults.products.length);
});

test("lead: phone is required, items come from the catalogue", () => {
  assert.deepEqual(checkLead({ phone: "12" }, defaults), { error: "phone" });
  const { lead } = checkLead({ phone: "+7 701 123 45 67", name: " Анна ", items: [{ id: "rasp" }, { id: "zzz" }], layout: "task" }, defaults);
  assert.equal(lead.name, "Анна");
  assert.deepEqual(lead.items.map((i) => i.id), ["rasp"]);
  assert.equal(lead.layout, "task");
});

test("lead: a full phone passes, a phone the CRM cannot dial is asked again", () => {
  const ok = ["+7 (701) 555-66-77", "8 701 555 66 77", "77015556677", "701 555 66 77", "8 727 255 66 77", "+7 916 555 66 77", "+996 555 123 456", "+86 138 0013 8000"];
  const bad = ["255-66-77", "+7 701 555 66 7", "8 701 555 66 7", "8 701 555 66 77 8", "996 555 123 456", "8 555 123 45 67", "+996 555 1234", "+1234567890123456", "", "8 701 555 66 77 доб", "+"];
  for (const phone of ok) assert.equal(checkLead({ phone }, defaults).lead?.phone, phone, phone);
  for (const phone of bad) assert.deepEqual(checkLead({ phone }, defaults), { error: "phone" }, phone);
});

test("about text becomes paragraphs", () => {
  assert.equal(renderParagraphs("a\n\n<b>"), "<p>a</p><p>&lt;b&gt;</p>");
});

test("www leads to the main address", () => {
  assert.equal(canonicalUrl(new URL("https://www.almatyagroexport.kz/preview?k=1")), "https://almatyagroexport.kz/preview?k=1");
  assert.equal(canonicalUrl(new URL("http://www.almatyagroexport.kz/")), "https://almatyagroexport.kz/");
  assert.equal(canonicalUrl(new URL("https://almatyagroexport.kz/")), null);
});

test("page policy lets in Cloudflare analytics and nothing else new", () => {
  assert.match(PAGE_CSP, /script-src 'self' https:\/\/challenges\.cloudflare\.com https:\/\/static\.cloudflareinsights\.com;/);
  assert.match(PAGE_CSP, /connect-src 'self' https:\/\/challenges\.cloudflare\.com https:\/\/cloudflareinsights\.com;/);
  assert.doesNotMatch(PAGE_CSP, /unsafe-eval|\*/);
});

// 26.12: the new hero stopped to read the motion of a band, and 2 more fields had no reader since 04.12. People went on
// filling them in the CRM («Сайт» → «Товары», «Подборки»).
test("the site reads every field that the CRM lets people edit", () => {
  const read = (name) => readFileSync(new URL(`../public/${name}`, import.meta.url), "utf8");
  const code = ["shared/data.js", "palette/palette.js", "task/kit.js", "task/task.js"].map(read).join("\n");
  for (const part of ["cats", "products", "tasks"]) {
    const fields = new Set(defaults[part].flatMap(Object.keys)); assert.ok(fields.size >= 4, part);
    for (const field of fields) assert.match(code, new RegExp(`\\.${field}\\b`), `${part}: ${field}`);
  }
});
