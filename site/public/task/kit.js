/* Общие части макета «По задаче»: заявка, карточка товара, чаша, плавная прокрутка.
   Товары, группы и подборки — из содержания сайта (shared/data.js). Нужен gsap. */
(function () {
'use strict';
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches, fine = matchMedia('(hover:hover) and (pointer:fine)').matches;
const SITE = window.SITE;
const { P, byId, CATS, T, esc, pos, money, total } = SITE;
const rgb = (h) => { const n = parseInt(String(h).slice(1), 16) || 0; return [n >> 16, n >> 8 & 255, n & 255]; };
const lum = (h) => { const c = rgb(h); return (.299 * c[0] + .587 * c[1] + .114 * c[2]) / 255; };
const on = (h, ink = '#141a14') => lum(h) > .62 ? ink : '#ffffff';
const shade = (h) => lum(h) > .62 ? 'rgba(255,255,255,.5)' : 'rgba(0,0,0,.38)';
const tex = (p, size = 's') => SITE.photo(p, size);
/* настоящая чаша с фото товара внутри */
const bowl = (p, cls = '', attrs = '') => `<span class="rb ${cls}" ${attrs}><span class="rb__in" style="--c:${p.hex};${tex(p) ? `background-image:url(${tex(p)})` : ''}"></span><span class="rb__sh"></span><span class="rb__rim"></span></span>`;
const st = document.createElement('style');
st.textContent = `.ln{display:block;overflow:hidden;padding:.16em 0 .08em;margin:-.16em 0 -.08em}.ln__in{display:block}
.aae-fly{position:fixed;z-index:97;width:56px;height:56px;border-radius:50%;background:center/cover;box-shadow:0 0 0 3px #fff;pointer-events:none}
.aae-cur{position:fixed;left:0;top:0;z-index:95;width:92px;height:92px;margin:-46px 0 0 -46px;border-radius:50%;background:var(--cur-bg,#fff);color:var(--cur-ink,#141a14);display:grid;place-items:center;font-weight:600;font-size:13px;pointer-events:none;scale:0;transition:scale .4s cubic-bezier(.23,1,.32,1)}.aae-cur.on{scale:1}
.aae-sheet{position:fixed;inset:0;z-index:80;background:var(--c);color:var(--on);display:grid;grid-template-columns:minmax(0,1fr);align-content:end;gap:clamp(12px,2.4vh,22px);padding:clamp(20px,5vw,72px);overflow:auto}.aae-sheet[hidden]{display:none}
.aae-sheet__tex{position:absolute;inset:0;background:center/cover}.aae-sheet__tex::after{content:"";position:absolute;inset:0;background:linear-gradient(to top,var(--sh),transparent 70%)}.aae-sheet>*:not(.aae-sheet__tex){position:relative}
.aae-sheet__x{position:absolute!important;top:clamp(16px,3vw,32px);right:clamp(16px,3vw,32px);width:58px;height:58px;border-radius:50%;background:var(--on);color:var(--c);display:grid;place-items:center;border:0;cursor:pointer}
.aae-sheet__x svg{width:22px;height:22px;stroke:currentColor;stroke-width:2.4;stroke-linecap:round;fill:none}
.aae-sheet__name{font:var(--sheet-font,800 clamp(2.6rem,11vw,12rem)/.9 inherit);letter-spacing:-.035em;overflow:hidden;padding-top:.16em;margin:-.16em 0 0}.aae-sheet__name span{display:inline-block}
.aae-sheet__full{font-weight:600;font-size:clamp(1.1rem,1.8vw,1.6rem);line-height:1.2;margin:0}.aae-sheet__cat{margin:0;font-weight:500}
.aae-sheet dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px 28px;max-width:1000px;border-top:1.5px solid currentColor;padding-top:14px;margin:0}.aae-sheet dt{font-size:14px;opacity:.85}.aae-sheet dd{margin:0;font-weight:600;font-size:clamp(1.05rem,1.5vw,1.3rem)}
.aae-sheet__add{justify-self:start;min-height:54px;padding:0 28px;border-radius:999px;border:0;background:var(--on);color:var(--c);font:inherit;font-weight:600;font-size:16px;cursor:pointer}`;
document.head.appendChild(st);
let lenis = null;
function initScroll() {
  if (!reduce && window.Lenis) { lenis = new Lenis({ lerp: .1 }); window.__lenis = lenis; lenis.on('scroll', ScrollTrigger.update); gsap.ticker.add((t) => lenis.raf(t * 1000)); }
  document.addEventListener('click', (e) => { const l = e.target.closest('a[href^="#"]'); if (l && l.getAttribute('href').length > 1 && !e.defaultPrevented) { e.preventDefault(); go(l.getAttribute('href')); } });
  return lenis;
}
function go(sel, o) { const el = typeof sel === 'string' ? $(sel) : sel; if (el == null) return; if (lenis) lenis.scrollTo(el, Object.assign({ duration: 1.4 }, o)); else if (typeof el === 'number') scrollTo(0, el); else el.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth' }); }
/* заявка: набор кодов товаров. Кнопки несут data-add, счётчики — data-cart-n */
const cart = new Set(), subs = [];
function sync() {
  $$('[data-add]').forEach((b) => { const inC = cart.has(b.dataset.add); if (b.hasAttribute('aria-pressed')) b.setAttribute('aria-pressed', String(inC)); const l = b.matches('[data-lbl]') ? b : $('[data-lbl]', b); if (l) l.textContent = inC ? 'В заявке' : 'В заявку'; });
  $$('[data-cart-n]').forEach((e) => { e.textContent = cart.size; });
  subs.forEach((f) => f(cart));
}
function add(id, from) {
  if (cart.has(id)) { cart.delete(id); sync(); return; }
  cart.add(id); const tgt = $('[data-cart-n]');
  if (reduce || !from || !tgt) { sync(); return; }
  const a = from.getBoundingClientRect(), b = tgt.getBoundingClientRect(), f = document.createElement('i'), p = byId[id];
  f.className = 'aae-fly'; f.style.cssText = `left:${a.left + a.width / 2 - 28}px;top:${a.top + a.height / 2 - 28}px;background-color:${p.hex};${tex(p) ? `background-image:url(${tex(p)})` : ''}`; document.body.append(f);
  const dx = b.left + b.width / 2 - (a.left + a.width / 2), dy = b.top + b.height / 2 - (a.top + a.height / 2);
  gsap.timeline({ onComplete: () => { f.remove(); sync(); gsap.fromTo(tgt, { scale: 1.9 }, { scale: 1, duration: .8, ease: 'elastic.out(1,.45)' }); } })
    .fromTo(f, { scale: .2 }, { scale: 1, duration: .28, ease: 'back.out(2.4)' })
    .to(f, { x: dx, duration: .8, ease: 'power1.in' }, .18).to(f, { y: dy, duration: .8, ease: 'power3.in' }, .18).to(f, { scale: .3, duration: .8, ease: 'power2.in' }, .18);
}
function addMany(ids) { let n = 0; ids.forEach((id) => { if (!cart.has(id)) { cart.add(id); n++; } }); sync(); return n; }
/* карточка товара: цвет товара заливает экран от точки нажатия */
let sheet, shPt = [0, 0], shFrom = null;
function openSheet(id, e) {
  const p = byId[id]; if (!p) return;
  if (!sheet) { sheet = document.createElement('div'); sheet.className = 'aae-sheet'; sheet.hidden = true; sheet.setAttribute('role', 'dialog'); sheet.setAttribute('aria-modal', 'true'); sheet.setAttribute('aria-labelledby', 'aaeShName');
    sheet.innerHTML = '<div class="aae-sheet__tex"></div><button class="aae-sheet__x" aria-label="Закрыть"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 5l14 14M19 5L5 19"/></svg></button><p class="aae-sheet__cat"></p><h2 class="aae-sheet__name" id="aaeShName"></h2><p class="aae-sheet__full"></p><dl><div><dt>Фасовка</dt><dd></dd></div><div><dt>Цена за кг</dt><dd></dd></div><div><dt>За упаковку</dt><dd></dd></div><div><dt>Примечание</dt><dd></dd></div></dl><button class="aae-sheet__add" data-lbl>В заявку</button>';
    document.body.append(sheet); $('.aae-sheet__x', sheet).addEventListener('click', closeSheet); addEventListener('keydown', (ev) => { if (ev.key === 'Escape') closeSheet(); }); }
  shFrom = document.activeElement; shPt = e && e.clientX ? [e.clientX, e.clientY] : [innerWidth / 2, innerHeight / 2];
  sheet.style.setProperty('--c', p.hex); sheet.style.setProperty('--on', on(p.hex)); sheet.style.setProperty('--sh', shade(p.hex));
  $('.aae-sheet__tex', sheet).style.backgroundImage = tex(p) ? `url(${tex(p, 'l')})` : 'none';
  $('.aae-sheet__cat', sheet).textContent = CATS[p.cat] || ''; $('.aae-sheet__full', sheet).textContent = p.name;
  $('.aae-sheet__name', sheet).innerHTML = [...p.short].map((c) => `<span>${esc(c)}</span>`).join('');
  const dd = $$('dd', sheet); dd[0].textContent = `${p.pack} ${p.kg} кг`; dd[1].textContent = money(p.price); dd[2].textContent = total(p); dd[3].textContent = p.note;
  $('.aae-sheet__add', sheet).dataset.add = id; sync();
  sheet.hidden = false; if (lenis) lenis.stop(); $('.aae-sheet__x', sheet).focus({ preventScroll: true });
  if (reduce) return;
  const r = Math.hypot(Math.max(shPt[0], innerWidth - shPt[0]), Math.max(shPt[1], innerHeight - shPt[1])) + 40;
  gsap.fromTo(sheet, { clipPath: `circle(0px at ${shPt[0]}px ${shPt[1]}px)` }, { clipPath: `circle(${r}px at ${shPt[0]}px ${shPt[1]}px)`, duration: .9, ease: 'power3.inOut', onComplete: () => gsap.set(sheet, { clipPath: 'none' }) });
  gsap.fromTo($$('.aae-sheet__name span', sheet), { yPercent: 115 }, { yPercent: 0, duration: 1, ease: 'expo.out', stagger: .035, delay: .3 });
  gsap.fromTo($$('.aae-sheet__cat,.aae-sheet__full,dl>div,.aae-sheet__add,.aae-sheet__x', sheet), { y: 26, opacity: 0 }, { y: 0, opacity: 1, duration: .7, ease: 'power3.out', stagger: .05, delay: .45 });
}
function closeSheet() {
  if (!sheet || sheet.hidden) return; const done = () => { sheet.hidden = true; if (lenis) lenis.start(); if (shFrom && shFrom.focus) shFrom.focus({ preventScroll: true }); };
  if (reduce) return done();
  gsap.fromTo(sheet, { clipPath: `circle(${Math.hypot(innerWidth, innerHeight)}px at ${shPt[0]}px ${shPt[1]}px)` }, { clipPath: `circle(0px at ${shPt[0]}px ${shPt[1]}px)`, duration: .7, ease: 'power3.inOut', onComplete: done });
}
document.addEventListener('click', (e) => {
  const a = e.target.closest('[data-add]'); if (a) { e.preventDefault(); add(a.dataset.add, a); return; }
  const o = e.target.closest('[data-open]'); if (o) { e.preventDefault(); openSheet(o.dataset.open, e); }
});
/* заголовки: строки по <br> под маской */
function lines(el) { el.innerHTML = el.innerHTML.split(/<br\s*\/?>/i).map((s) => `<span class="ln"><span class="ln__in">${s}</span></span>`).join(''); return $$('.ln__in', el); }
function reveal(sel) { $$(sel).forEach((el) => { const ins = lines(el); if (!reduce) gsap.from(ins, { yPercent: 115, duration: 1.1, ease: 'expo.out', stagger: .1, scrollTrigger: { trigger: el, start: 'top 90%', once: true } }); }); }
function pointer() {
  if (!fine || reduce) return;
  const cur = document.createElement('div'); cur.className = 'aae-cur'; cur.setAttribute('aria-hidden', 'true'); document.body.append(cur);
  const xt = gsap.quickTo(cur, 'x', { duration: .4, ease: 'power3' }), yt = gsap.quickTo(cur, 'y', { duration: .4, ease: 'power3' });
  addEventListener('pointermove', (e) => { xt(e.clientX); yt(e.clientY); }, { passive: true });
  document.addEventListener('pointerover', (e) => { const t = e.target.closest('[data-cur]'); if (t) { cur.textContent = t.dataset.cur; cur.classList.add('on'); } else cur.classList.remove('on'); });
  $$('.mag').forEach((el) => { const mx = gsap.quickTo(el, 'x', { duration: .5, ease: 'power3' }), my = gsap.quickTo(el, 'y', { duration: .5, ease: 'power3' });
    el.addEventListener('pointermove', (e) => { const r = el.getBoundingClientRect(); mx((e.clientX - r.left - r.width / 2) * .28); my((e.clientY - r.top - r.height / 2) * .4); });
    el.addEventListener('pointerleave', () => gsap.to(el, { x: 0, y: 0, duration: .9, ease: 'elastic.out(1,.4)', overwrite: true })); });
}
function grain(el) { if (!el) return; const c = document.createElement('canvas'); c.width = c.height = 160; const x = c.getContext('2d'), d = x.createImageData(160, 160); for (let i = 0; i < d.data.length; i += 4) { const v = Math.random() < .5 ? 0 : 255; d.data[i] = d.data[i + 1] = d.data[i + 2] = v; d.data[i + 3] = Math.random() * 13; } x.putImageData(d, 0, 0); el.style.backgroundImage = `url(${c.toDataURL()})`; }
window.AAE = { $, $$, reduce, fine, CATS, P, byId, T, esc, on, shade, money, total, pos, tex, bowl, initScroll, go, cart, sync, add, addMany, onCart: (f) => subs.push(f), openSheet, closeSheet, lines, reveal, pointer, grain, get lenis() { return lenis; } };
})();
