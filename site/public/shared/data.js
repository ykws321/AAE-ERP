/* Содержание сайта из CRM. Worker кладёт его в <script id="site-data">.
   Скрипты макетов берут товары, группы, подборки и подписи только отсюда. */
(() => {
  'use strict';
  document.documentElement.classList.add('js');
  let c = {};
  const el = document.getElementById('site-data');
  try { c = el ? JSON.parse(el.textContent) : {}; } catch (e) { c = {}; }
  const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (ch) => ESC[ch]);
  const P = (c.products || []).filter((p) => p && !p.hidden).map((p) => Object.assign({}, p, { kg: Number(p.kg) || 0, price: p.price == null || p.price === '' ? null : Number(p.price) }));
  const byId = Object.fromEntries(P.map((p) => [p.id, p]));
  const cats = (c.cats || []).filter((x) => x && x.id && byId[x.band]);
  const CATS = Object.fromEntries((c.cats || []).map((x) => [x.id, x.name]));
  const T = (c.tasks || []).map((t) => {
    const groups = (t.groups || []).map((g) => [g.name, (g.ids || []).filter((id) => byId[id])]).filter((g) => g[1].length);
    return Object.assign({}, t, { ghost: t.short || t.title, groups, ids: groups.flatMap((g) => g[1]) });
  }).filter((t) => t.groups.length);
  const HITS = (c.hits || []).filter((id) => byId[id]);
  const plural = (n, f) => f[n % 10 === 1 && n % 100 !== 11 ? 0 : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 10 || n % 100 >= 20) ? 1 : 2];
  const pos = (n) => `${n} ${plural(n, ['позиция', 'позиции', 'позиций'])}`;
  const num = (n) => Math.round(n).toLocaleString('ru-RU').replace(/\s/g, ' ');
  const money = (n) => (n == null ? 'по запросу' : `${num(n)} ₸`);
  const total = (p) => (p.price == null ? '—' : money(p.price * p.kg));
  const fromPrice = (items) => {
    const prices = items.map((x) => x.price).filter((v) => v != null);
    return prices.length ? `${pos(items.length)}, от ${money(Math.min(...prices))} за кг` : pos(items.length);
  };
  const photo = (p, size) => (p && p.photo ? `${p.photo}-${size === 'l' ? 'l' : 's'}.webp` : '');
  window.SITE = { content: c, layout: c.layout, preview: !!c.preview, texts: c.texts || {}, P, byId, cats, CATS, T, HITS, esc, pos, money, total, fromPrice, photo };
})();
