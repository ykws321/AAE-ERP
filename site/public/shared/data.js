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
  /* a price with tiyns keeps them: price × weight must give the total next to it */
  const num = (n) => { const v = Math.round(n * 100) / 100, d = v % 1 ? 2 : 0; return v.toLocaleString('ru-RU', { minimumFractionDigits: d, maximumFractionDigits: d }).replace(/\s/g, '\u00a0'); };
  const money = (n) => (n == null ? 'по запросу' : `${num(n)}\u00a0₸`);
  /* the price per kg is a rounded share of the pack price: 333.33 × 3 is the pack for 1 000 */
  const total = (p) => { if (p.price == null) return '—'; const v = p.price * p.kg, w = Math.round(v); return money(Math.abs(v - w) <= p.kg * .005 + 1e-6 ? w : v); };
  const fromPrice = (items) => {
    const prices = items.map((x) => x.price).filter((v) => v != null);
    return prices.length ? `${pos(items.length)}, от ${money(Math.min(...prices))} за кг` : pos(items.length);
  };
  const photo = (p, size) => (p && p.photo ? `${p.photo}-${size === 'l' ? 'l' : 's'}.webp` : '');
  /* Поиск покупателя — правило CRM (web/src/format.ts, says и otherLayout): каждое слово в любом
     порядке, «ё» и казахские буквы не важны, не та раскладка клавиатуры — тоже. */
  const KAZAKH = 'әғқңөұүһіёi', RUSSIAN = 'агкноуухиеи';
  const LATIN = "qwertyuiop[]asdfghjkl;'zxcvbnm,.`", CYRILLIC = 'йцукенгшщзхъфывапролджэячсмитьбюё';
  const SHIFTED = { '{': '[', '}': ']', ':': ';', '"': "'", '<': ',', '>': '.', '~': '`' };
  const fold = (v) => v.toLowerCase().replace(/[әғқңөұүһіёi]/g, (ch) => RUSSIAN[KAZAKH.indexOf(ch)]);
  const otherLayout = (text) => {
    const typed = text.toLowerCase(), latin = /[a-z]/.test(typed);
    if (latin === /[а-яё]/.test(typed)) return '';
    const [from, to] = latin ? [LATIN, CYRILLIC] : [CYRILLIC, LATIN];
    const other = [...typed].map((k) => (latin ? SHIFTED[k] || k : k)).map((k) => to[from.indexOf(k)] || k).join('');
    return (other.match(/[a-zа-яё]/g) || []).length >= 4 ? other : '';
  };
  const finds = (p, q) => {
    const own = fold(`${p.name} ${p.note || ''}`);
    const has = (text) => fold(text).split(/\s+/).filter(Boolean).every((word) => own.includes(word));
    const other = otherLayout(q || '');
    return has(q || '') || (other !== '' && has(other));
  };
  /* Крупные фото ниже первого экрана ждут, пока до них 1,5 экрана: на телефоне они отнимают канал у верха.
     run зовётся 1 раз. Старый браузер без наблюдателя грузит сразу. */
  const near = (at, run) => {
    if (!at || !window.IntersectionObserver) { run(); return; }
    const io = new window.IntersectionObserver((seen) => { if (seen.some((x) => x.isIntersecting)) { io.disconnect(); run(); } }, { rootMargin: '150% 0px' });
    io.observe(at);
  };
  window.SITE = { content: c, layout: c.layout, preview: !!c.preview, texts: c.texts || {}, P, byId, cats, CATS, T, HITS, esc, pos, money, total, fromPrice, photo, finds, near };
})();
