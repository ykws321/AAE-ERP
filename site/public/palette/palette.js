(() => {
'use strict';
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const root = document.documentElement;
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
const fine = matchMedia('(hover:hover) and (pointer:fine)').matches;
const fail = (e) => { console.error(e); root.classList.add('no-anim'); };

/* ---------- data: the site content from CRM (shared/data.js) */
const SITE = window.SITE;
const { P, byId, CATS, T, HITS } = SITE;
if (!P.length) { root.classList.add('no-anim'); return; }
/* ---------- helpers */
const rgb = (h) => { const n = parseInt(h.slice(1), 16); return [n >> 16, n >> 8 & 255, n & 255]; };
const mix = (h, amt) => { const c = rgb(h), t = amt < 0 ? 0 : 255, a = Math.abs(amt); return c.map((v) => Math.round(v + (t - v) * a)); };
const css = (c, a = 1) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;
const lum = (h) => { const c = rgb(h); return (.299 * c[0] + .587 * c[1] + .114 * c[2]) / 255; };
const on = (h) => lum(h) > .62 ? '#1a1310' : '#ffffff';
const shade = (h) => lum(h) > .62 ? 'rgba(255,255,255,.5)' : 'rgba(0,0,0,.36)';
const pos = SITE.pos;

const FX = window.AAEFX || null;
/* Photo of the product. No photo: the colour of the product stays. */
const tex = (p, size = 's') => SITE.photo(p, size);
const bg = (p, size) => { const u = tex(p, size); return u ? `background-image:url(${u})` : ''; };
const money = SITE.money, total = SITE.total;

/* ---------- state */
const cart = new Set();
const filter = { cat: 'all', q: '', set: null };
let lenis = null;
const go = (sel) => { const el = typeof sel === 'string' ? $(sel) : sel; if (!el) return; if (lenis) lenis.scrollTo(el, { duration: 1.4 }); else el.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth' }); };
let toastTw;
const toast = (msg) => { const t = $('#toast'); t.textContent = msg; if (toastTw) toastTw.kill(); toastTw = gsap.timeline().fromTo(t, { opacity: 0, y: 16 }, { opacity: 1, y: 0, duration: .4, ease: 'power3.out' }).to(t, { opacity: 0, y: -8, duration: .4, ease: 'power2.in' }, '+=2.4'); };

function init() {
  gsap.registerPlugin(ScrollTrigger, Flip);

  /* grain tile */
  { const c = document.createElement('canvas'); c.width = c.height = 160; const x = c.getContext('2d'), d = x.createImageData(160, 160); for (let i = 0; i < d.data.length; i += 4) { const v = Math.random() < .5 ? 0 : 255; d.data[i] = d.data[i + 1] = d.data[i + 2] = v; d.data[i + 3] = Math.random() * 13; } x.putImageData(d, 0, 0); $('.grain').style.backgroundImage = `url(${c.toDataURL()})`; }

  /* ---------- build: hero bands, 1 band = 1 group of the catalogue */
  const small = innerWidth < 900;
  $('.wall').innerHTML = SITE.cats.map((c) => `<a class="band" href="#catalog" data-cat="${c.id}" data-p="${c.band}" data-flow="${c.flow}"><span class="band__tex"></span><span class="band__label"><b>${SITE.esc(c.name)}</b><i></i></span></a>`).join('');
  $$('.band').forEach((b, i) => {
    const p = byId[b.dataset.p], items = P.filter((x) => x.cat === b.dataset.cat);
    b.style.setProperty('--c', p.hex); b.style.setProperty('--on', '#fff');
    if (tex(p)) $('.band__tex', b).style.backgroundImage = `url(${tex(p, small ? 's' : 'l')})`;
    $('.band__label i', b).textContent = SITE.fromPrice(items);
    b.cols = [css(mix(p.hex, .04)), css(mix(p.hex, .22)), css(mix(p.hex, -.2))];
    b.addEventListener('click', (e) => { e.preventDefault(); setFilter({ cat: b.dataset.cat, set: null }); go('#catalog'); });
  });

  /* ---------- build: marquee */
  $$('.mq__row').forEach((row, r) => {
    const src = r ? P.slice(7).concat(P.slice(0, 7)) : P;
    const html = '<div class="mq__in">' + src.map((p) => `<span>${SITE.esc(p.short)}</span><i style="--c:${p.hex};${bg(p)}"></i>`).join('') + '</div>';
    row.innerHTML = html + html;
  });

  /* ---------- build: task scene */
  const optsEl = $('#opts');
  optsEl.innerHTML = T.map((t, i) => `<li><button class="opt" data-i="${i}" aria-selected="false"><i class="opt__dot"></i><span>${SITE.esc(t.title)}</span><em>${pos(t.groups.reduce((a, g) => a + g[1].length, 0))}</em></button></li>`).join('');
  const opts = $$('.opt', optsEl), taskEl = $('.task'), flood = $('.task__flood'), taskList = $('#taskList');
  let curTask = -1, floodTw = null;
  const rowHTML = (id) => { const p = byId[id]; return `<a class="trow" href="#catalog" data-open="${id}"><i class="trow__sw" style="--c:${p.hex};${bg(p)}"></i><span class="trow__name">${SITE.esc(p.name)}</span><span class="trow__pack">${SITE.esc(p.pack)} ${p.kg} кг</span><b class="trow__price">${money(p.price)}</b></a>`; };
  function setTask(i) {
    if (i === curTask || !T[i]) return;
    const prev = curTask, t = T[i]; curTask = i;
    opts.forEach((o, k) => o.setAttribute('aria-selected', String(k === i)));
    if (floodTw) floodTw.progress(1);
    if (prev < 0 || reduce) taskEl.style.setProperty('--c', t.hex);
    else {
      const d = $('.opt__dot', opts[i]).getBoundingClientRect(), bx = $('.task__in').getBoundingClientRect();
      const cx = d.left + d.width / 2 - bx.left, cy = d.top + d.height / 2 - bx.top, r = Math.hypot(Math.max(cx, bx.width - cx), Math.max(cy, bx.height - cy)) + 30;
      flood.style.setProperty('--n', t.hex);
      floodTw = gsap.fromTo(flood, { clipPath: `circle(0px at ${cx}px ${cy}px)` }, { clipPath: `circle(${r}px at ${cx}px ${cy}px)`, duration: .95, ease: 'power3.inOut', onComplete: () => { taskEl.style.setProperty('--c', t.hex); gsap.set(flood, { clipPath: `circle(0px at ${cx}px ${cy}px)` }); floodTw = null; } });
    }
    $('#ghost').textContent = t.ghost; if (prev >= 0 && !reduce) gsap.fromTo('#ghost', { yPercent: 100 }, { yPercent: 0, duration: 1.2, ease: 'expo.out', delay: .12 });
    $('#taskTitle').textContent = t.cap;
    const n = t.groups.reduce((a, g) => a + g[1].length, 0); $('#taskCount').textContent = pos(n);
    taskList.innerHTML = t.groups.map(([g, ids]) => `<div class="tgroup"><h3>${SITE.esc(g)}</h3>${ids.map(rowHTML).join('')}</div>`).join('');
    if (prev >= 0 && !reduce) {
      gsap.fromTo($$('.trow,.tgroup h3', taskList), { y: 30, opacity: 0 }, { y: 0, opacity: 1, duration: .65, ease: 'power3.out', stagger: .04, delay: .1 });
      gsap.fromTo($$('.trow__sw', taskList), { scale: 0 }, { scale: 1, duration: .75, ease: 'back.out(2.2)', stagger: .04, delay: .18 });
    }
  }
  setTask(0);
  $('#taskGo').addEventListener('click', (e) => { e.preventDefault(); const t = T[curTask]; setFilter({ cat: 'all', set: { title: t.title, ids: t.groups.flatMap((g) => g[1]) } }); go('#catalog'); });

  /* ---------- build: statement */
  $$('#say .pl').forEach((el) => { const p = byId[el.dataset.p]; if (p) { el.style.setProperty('--c', p.hex); if (tex(p)) el.style.backgroundImage = `url(${tex(p)})`; } });

  /* ---------- build: gallery */
  $('#galTrack').insertAdjacentHTML('beforeend', HITS.map((id) => { const p = byId[id]; return `<article class="pan" style="--c:${p.hex};--on:${on(p.hex)};--sh:${shade(p.hex)}"><div class="pan__tex" style="${bg(p, 'l')}"></div><p class="pan__cat">${SITE.esc(CATS[p.cat] || '')}</p><h3 class="pan__name">${SITE.esc(p.short)}</h3><div class="pan__row"><div class="pan__meta"><b>${SITE.esc(p.name)}</b><span>${SITE.esc(p.pack)} ${p.kg} кг. ${SITE.esc(p.note)}</span></div><div class="pan__buy"><div><strong>${money(p.price)}</strong><br><span>${p.price == null ? '' : 'за кг'}</span></div><button class="btn btn--light" data-add="${id}" data-lbl="1">В заявку</button></div></div></article>`; }).join(''));

  /* ---------- build: catalogue */
  const catEl = $('#catalog'), listEl = $('#list'), chipsEl = $('#chips');
  listEl.innerHTML = P.map((p) => `<article class="item" data-id="${p.id}" style="--c:${p.hex}"><div class="item__top"><button class="item__sw" data-open="${p.id}" data-cur="Открыть" aria-label="Открыть товар: ${SITE.esc(p.name)}"><span class="item__tex" style="${bg(p)}"></span></button><button class="item__add" data-add="${p.id}" aria-pressed="false" aria-label="В заявку: ${SITE.esc(p.name)}"><svg viewBox="0 0 24 24" aria-hidden="true"><path class="pl" d="M12 5v14M5 12h14"/><path class="ck" d="M5 12.5l4.5 4.5L19 7.5"/></svg><span>В заявку</span></button></div><div class="item__txt"><h3 class="item__name">${SITE.esc(p.name)}</h3><p class="item__note">${SITE.esc(p.note)}</p></div><div class="item__pack">${SITE.esc(p.pack)} ${p.kg} кг</div><div class="item__price"><b>${money(p.price)}</b><span>${p.price == null ? '' : 'за кг'}</span></div><div class="item__total">${total(p)}</div></article>`).join('');
  const items = $$('.item', listEl);
  const firstHex = (c) => (P.find((p) => p.cat === c) || {}).hex;
  function drawChips() {
    const arr = [['all', 'Все', null]].concat(Object.entries(CATS).map(([k, v]) => [k, v, firstHex(k)]));
    chipsEl.innerHTML = (filter.set ? `<button class="chip" data-set="1" aria-pressed="true">Подборка: ${SITE.esc(filter.set.title)}</button>` : '') + arr.map(([k, v, hx]) => `<button class="chip" data-cat="${k}" aria-pressed="${!filter.set && filter.cat === k}">${hx ? `<i style="--c:${hx}"></i>` : ''}${SITE.esc(v)}</button>`).join('');
  }
  const match = (p) => (filter.set ? filter.set.ids.includes(p.id) : filter.cat === 'all' || p.cat === filter.cat) && (!filter.q || (p.name + ' ' + p.note).toLowerCase().includes(filter.q));
  function setFilter(patch) {
    Object.assign(filter, patch); drawChips();
    if (reduce) { items.forEach((el) => el.classList.toggle('is-out', !match(byId[el.dataset.id]))); return; }
    const st = Flip.getState(items);
    listEl.style.minHeight = listEl.offsetHeight + 'px';
    items.forEach((el) => el.classList.toggle('is-out', !match(byId[el.dataset.id])));
    let em = $('.empty', listEl); const none = !items.some((el) => !el.classList.contains('is-out'));
    if (none && !em) listEl.insertAdjacentHTML('beforeend', '<p class="empty">Ничего не найдено. Измените запрос или выберите «Все».</p>'); else if (!none && em) em.remove();
    Flip.from(st, { duration: .65, ease: 'power3.inOut', absolute: true, scale: true, stagger: .015, onEnter: (els) => gsap.fromTo(els, { opacity: 0, scale: .8 }, { opacity: 1, scale: 1, duration: .5, ease: 'power3.out' }), onLeave: (els) => gsap.to(els, { opacity: 0, scale: .8, duration: .3 }), onComplete: () => { listEl.style.minHeight = ''; ScrollTrigger.refresh(); } });
  }
  drawChips();
  chipsEl.addEventListener('click', (e) => { const b = e.target.closest('.chip'); if (!b) return; setFilter(b.dataset.set ? { set: null, cat: 'all' } : { cat: b.dataset.cat, set: null }); });
  $('#q').addEventListener('input', (e) => setFilter({ q: e.target.value.trim().toLowerCase() }));
  const segBtns = $$('.seg button');
  function setView(v) {
    if (catEl.dataset.view === v) return;
    if (reduce) { catEl.dataset.view = v; segBtns.forEach((b) => b.setAttribute('aria-selected', String(b.dataset.view === v))); return; }
    const sws = $$('.item:not(.is-out) .item__sw', listEl), st = Flip.getState(sws, { props: 'borderRadius' });
    catEl.dataset.view = v; segBtns.forEach((b) => b.setAttribute('aria-selected', String(b.dataset.view === v)));
    Flip.from(st, { duration: .85, ease: 'power3.inOut', scale: true, zIndex: 5, stagger: { amount: .22 }, onComplete: () => ScrollTrigger.refresh() });
    gsap.fromTo($$('.item:not(.is-out) :is(.item__txt,.item__pack,.item__price,.item__total,.item__add)', listEl), { opacity: 0, y: 10 }, { opacity: 1, y: 0, duration: .45, ease: 'power2.out', delay: .42, stagger: .005, clearProps: 'transform,opacity' });
    if (v === 'list') gsap.fromTo('.thead', { opacity: 0 }, { opacity: 1, duration: .5, delay: .3 });
  }
  segBtns.forEach((b) => b.addEventListener('click', () => setView(b.dataset.view)));

  /* ---------- cart */
  const head = $('.head'), req = $('#req');
  function syncCart() {
    $('#cartN').textContent = cart.size;
    $$('[data-add]').forEach((b) => { const inC = cart.has(b.dataset.add); if (b.hasAttribute('aria-pressed')) b.setAttribute('aria-pressed', String(inC)); const sp = b.dataset.lbl ? b : $('span', b); if (sp) (b.dataset.lbl ? b : sp).textContent = inC ? 'В заявке' : 'В заявку'; });
    $('#reqT').textContent = `В заявке ${pos(cart.size)}`;
    const show = cart.size && !root.classList.contains('at-foot'); gsap.to(req, { y: show ? '0%' : '140%', duration: .7, ease: show ? 'back.out(1.4)' : 'power3.in', overwrite: true });
  }
  function add(id, from) {
    if (cart.has(id)) { cart.delete(id); syncCart(); return; }
    cart.add(id);
    if (reduce) { syncCart(); return; }
    gsap.to(head, { yPercent: 0, duration: .4, overwrite: true });
    const a = from.getBoundingClientRect(), b = $('#cartN').getBoundingClientRect(), f = document.createElement('i');
    f.className = 'fly'; f.style.cssText = `left:${a.left + a.width / 2 - 28}px;top:${a.top + a.height / 2 - 28}px;background-color:${byId[id].hex};${bg(byId[id])}`; document.body.append(f);
    const dx = b.left + b.width / 2 - (a.left + a.width / 2), dy = b.top + b.height / 2 - (a.top + a.height / 2);
    gsap.timeline({ onComplete: () => { f.remove(); syncCart(); gsap.fromTo('#cartN', { scale: 1.9, backgroundColor: byId[id].hex }, { scale: 1, backgroundColor: '#cbdb72', duration: .8, ease: 'elastic.out(1,.45)' }); } })
      .fromTo(f, { scale: .2 }, { scale: 1, duration: .28, ease: 'back.out(2.4)' })
      .to(f, { x: dx, duration: .8, ease: 'power1.in' }, .18).to(f, { y: dy, duration: .8, ease: 'power3.in' }, .18).to(f, { scale: .3, duration: .8, ease: 'power2.in' }, .18);
  }
  document.addEventListener('click', (e) => {
    const a = e.target.closest('[data-add]'); if (a) { e.preventDefault(); add(a.dataset.add, a); return; }
    const o = e.target.closest('[data-open]'); if (o) { e.preventDefault(); openSheet(o.dataset.open, e); return; }
    const l = e.target.closest('a[href^="#"]'); if (l && l.getAttribute('href').length > 1) { e.preventDefault(); go(l.getAttribute('href')); }
  });
  $('#reqGo').addEventListener('click', () => window.AAELead.open([...cart], { onSent: () => { cart.clear(); syncCart(); } }));
  $('.cart').addEventListener('click', (e) => { if (!cart.size) return; e.preventDefault(); e.stopPropagation(); window.AAELead.open([...cart], { onSent: () => { cart.clear(); syncCart(); } }); });
  syncCart();

  /* ---------- product sheet: colour floods from the click point */
  const sheet = $('#sheet'); let shId = null, shPt = [innerWidth / 2, innerHeight / 2], shFrom = null;
  function openSheet(id, e) {
    const p = byId[id]; shId = id; shFrom = document.activeElement;
    shPt = e && e.clientX ? [e.clientX, e.clientY] : [innerWidth / 2, innerHeight / 2];
    sheet.style.setProperty('--c', p.hex); sheet.style.setProperty('--on', on(p.hex)); sheet.style.setProperty('--sh', shade(p.hex));
    $('.sheet__tex', sheet).style.backgroundImage = tex(p) ? `url(${tex(p, 'l')})` : 'none';
    $('#shCat').textContent = CATS[p.cat]; $('#shFull').textContent = p.name;
    $('#shName').innerHTML = [...p.short].map((c) => `<span>${SITE.esc(c)}</span>`).join('');
    $('#shPack').textContent = `${p.pack} ${p.kg} кг`; $('#shPrice').textContent = money(p.price); $('#shTotal').textContent = total(p); $('#shNote').textContent = p.note;
    $('#shAdd').dataset.add = id; $('#shAdd').dataset.lbl = '1'; syncCart();
    sheet.hidden = false; if (lenis) lenis.stop();
    if (reduce) { $('#shX').focus({ preventScroll: true }); return; }
    const r = Math.hypot(Math.max(shPt[0], innerWidth - shPt[0]), Math.max(shPt[1], innerHeight - shPt[1])) + 40;
    gsap.fromTo(sheet, { clipPath: `circle(0px at ${shPt[0]}px ${shPt[1]}px)` }, { clipPath: `circle(${r}px at ${shPt[0]}px ${shPt[1]}px)`, duration: .9, ease: 'power3.inOut', onComplete: () => gsap.set(sheet, { clipPath: 'none' }) });
    gsap.fromTo($$('#shName span'), { yPercent: 115 }, { yPercent: 0, duration: 1, ease: 'expo.out', stagger: .035, delay: .3 });
    gsap.fromTo($$('.sheet__cat,.sheet__full,.sheet__dl>div,#shAdd,.sheet__x', sheet), { y: 26, opacity: 0 }, { y: 0, opacity: 1, duration: .7, ease: 'power3.out', stagger: .05, delay: .45 });
    $('#shX').focus({ preventScroll: true });
  }
  function closeSheet() {
    if (sheet.hidden) return;
    if (reduce) { sheet.hidden = true; if (shFrom && shFrom.focus) shFrom.focus({ preventScroll: true }); return; }
    const r = Math.hypot(innerWidth, innerHeight);
    gsap.fromTo(sheet, { clipPath: `circle(${r}px at ${shPt[0]}px ${shPt[1]}px)` }, { clipPath: `circle(0px at ${shPt[0]}px ${shPt[1]}px)`, duration: .7, ease: 'power3.inOut', onComplete: () => { sheet.hidden = true; if (lenis) lenis.start(); if (shFrom && shFrom.focus) shFrom.focus({ preventScroll: true }); } });
  }
  $('#shX').addEventListener('click', closeSheet);
  addEventListener('keydown', (e) => { if (e.key === 'Escape') closeSheet(); });

  /* ---------- smooth scroll */
  if (!reduce && window.Lenis) {
    lenis = new Lenis({ lerp: .1 }); window.__lenis = lenis;
    lenis.on('scroll', ScrollTrigger.update);
    gsap.ticker.add((t) => lenis.raf(t * 1000));
  }

  /* ---------- hero: real footage of the product on the wet bands, crumbs with depth on the dry ones */
  const heroEl = $('.hero'), wallEl = $('.wall'), bandEls = $$('.band');
  /* Frame facts of each clip, in parts of the frame: the lip row and the lowest row of the product per column. */
  const FLOWS = {
    rasp: { id: 'rasp', base: '/media/flow/', vw: 688, vh: 1024, lip: .578, focus: [[.30, .504], [.56, .396]], focusSmall: .7123,
      prof: [0.598,0.599,0.603,0.606,0.679,0.69,0.695,0.699,0.7,0.701,0.701,0.7,0.697,0.693,0.686,0.636,0.61,0.606,0.604,0.603,0.603,0.603,0.603,0.603,0.604,0.606,0.608,0.61,0.612,0.616,0.741,0.761,0.768,0.771,0.774,0.776,0.777,0.777,0.777,0.776,0.773,0.77,0.763,0.752,0.666,0.631,0.62,0.618,0.616,0.616,0.616,0.618,0.622,0.624,0.626,0.628,0.63,0.632,0.636,0.649,0.733,0.822,0.858,0.865,0.872,0.875,0.878,0.879,0.88,0.88,0.88,0.878,0.876,0.872,0.867,0.859,0.811,0.724,0.64,0.632,0.628,0.626,0.624,0.624,0.622,0.622,0.62,0.619,0.618,0.618,0.62,0.624,0.679,0.695,0.701,0.704,0.706,0.706,0.706,0.705,0.703,0.699,0.69,0.63,0.61,0.606,0.604,0.604,0.604,0.604,0.604,0.606,0.608,0.611,0.618,0.639,0.749,0.762,0.769,0.772,0.775,0.777,0.777,0.777,0.776,0.775,0.772,0.768,0.759,0.715,0.636,0.616,0.61,0.608,0.606,0.604,0.604,0.603] },
    apple: { id: 'apple', base: '/media/flow/', vw: 688, vh: 1024, lip: .611, focus: [[.30, .315], [.60, .4395]], focusSmall: .0854,
      prof: [0.632,0.634,0.64,0.645,0.663,0.702,0.731,0.735,0.741,0.742,0.743,0.743,0.743,0.741,0.738,0.734,0.722,0.678,0.656,0.647,0.638,0.638,0.638,0.64,0.642,0.644,0.644,0.646,0.653,0.662,0.679,0.698,0.722,0.803,0.897,0.905,0.912,0.916,0.919,0.92,0.921,0.921,0.921,0.919,0.917,0.913,0.906,0.897,0.812,0.751,0.715,0.698,0.683,0.673,0.657,0.647,0.642,0.638,0.636,0.632,0.63,0.63,0.63,0.631,0.631,0.631,0.63,0.63,0.631,0.634,0.636,0.636,0.638,0.64,0.646,0.648,0.655,0.665,0.681,0.71,0.755,0.769,0.777,0.782,0.786,0.787,0.788,0.788,0.788,0.788,0.786,0.782,0.777,0.771,0.755,0.671,0.655,0.653,0.651,0.647,0.646,0.644,0.645,0.646,0.646,0.646,0.646,0.646,0.646,0.646,0.647,0.647,0.649,0.653,0.663,0.673,0.687,0.702,0.733,0.75,0.757,0.761,0.764,0.765,0.765,0.765,0.763,0.761,0.755,0.745,0.692,0.681,0.658,0.646,0.634,0.63,0.628,0.626] }
  };
  const flow = window.AAEFlow ? new AAEFlow.Flow(wallEl, { reduce, base: '/media/flow/' }) : null;
  if (flow) bandEls.forEach((b) => { const f = FLOWS[b.dataset.p]; if (b.dataset.flow === 'drip' && f) flow.add(b, f); });
  /* A band with footage grows on hover only as wide as its frame, so the footage is never stretched. */
  const capGrow = () => { if (!flow) return; const W = wallEl.clientWidth; flow.items.forEach((it) => { const r = Math.min(.9, flow.frameWidth(it) * .985 / W); it.band.style.setProperty('--hg', Math.max(1, Math.min(1.9, 3.2 * r / (1 - r))).toFixed(3)); }); };
  capGrow();
  const crumbs = FX && !reduce ? new FX.Crumbs($('.hero__dust'), heroEl, { max: small ? 520 : 1500 }) : null;
  if (FX) bandEls.forEach((b, i) => { const fl = b.dataset.flow, hex = byId[b.dataset.p].hex; if (fl === 'drip' && FLOWS[b.dataset.p]) return;
    const type = fl === 'seed' ? 'seed' : 'powder'; if (crumbs) crumbs.add(b, { type, hex });
    b.insertAdjacentHTML('beforeend', `<span class="band__crumb" style="background-image:url(${FX.edgeStrip(hex, type, i * 5 + 2)})"></span>`);
    if (fine && crumbs) b.addEventListener('pointerenter', () => crumbs.burst(b, type === 'seed' ? 14 : 70)); });
  if (fine) wallEl.addEventListener('pointermove', (e) => { for (const b of bandEls) { const r = b.getBoundingClientRect(); b.style.setProperty('--mx', (e.clientX - r.left) + 'px'); b.style.setProperty('--my', (e.clientY - r.top) + 'px'); } }, { passive: true });
  const heroFX = { start() { if (reduce) return; if (crumbs) crumbs.start(); }, stop() { if (crumbs) crumbs.stop(); } };
  const setLines = () => { if (crumbs) crumbs.setLines($$('.hero__title .ln__in')); };

  /* footage loop: the canvas is drawn again only when a frame, a fade or a band width changes */
  const drawFlow = () => { if (flow) flow.draw(); };
  if (flow) { flow.size(); drawFlow(); gsap.ticker.add(drawFlow); }
  let rsz; addEventListener('resize', () => { clearTimeout(rsz); rsz = setTimeout(() => { if (flow) flow.size(); capGrow(); fitWord(); setLines(); }, 200); });

  /* ---------- hero: intro. The preloader bars shrink into the bands. */
  let intro = { isActive: () => false };
  if (reduce) $('.pre').remove(); else {
  gsap.set('.hero .ln__in', { yPercent: 115 });
  gsap.set('.hero__side > *, .band__label', { y: 26, opacity: 0 });
  gsap.set(head, { yPercent: -180 });
  gsap.set('.pre__logo', { scale: .6, opacity: 0 });
  intro = gsap.timeline({ delay: .15 });
  intro.to('.pre__logo', { scale: 1, opacity: 1, duration: .55, ease: 'back.out(1.8)' })
    .to('.pre__logo', { scale: .5, opacity: 0, duration: .35, ease: 'power2.in' }, '+=.3')
    .addLabel('bars', '<.05')
    .to('.pre i', { height: () => $('.wall').offsetHeight, duration: 1, ease: 'power4.inOut', stagger: .07 }, 'bars')
    .to('.hero .ln__in', { yPercent: 0, duration: 1.15, ease: 'expo.out', stagger: .1 }, 'bars+=.6')
    .to('.hero__side > *', { y: 0, opacity: 1, duration: .8, ease: 'power3.out', stagger: .09 }, 'bars+=1')
    .to('.pre', { autoAlpha: 0, duration: .3 }, 'bars+=1.25')
    .add(() => heroFX.start(), 'bars+=1.25')
    .add(() => { if (flow) flow.play(.45); }, 'bars+=1.45')
    .to('.band__label', { y: 0, opacity: 1, duration: .8, ease: 'power3.out', stagger: .06 }, 'bars+=1.25')
    .to(head, { yPercent: 0, duration: .9, ease: 'expo.out' }, 'bars+=1.3')
    .add(setLines, 'bars+=2.3');

  /* ---------- hero: scroll */
  gsap.timeline({ scrollTrigger: { trigger: '.hero', start: 'top top', end: 'bottom top', scrub: true, onToggle: (s) => s.isActive ? heroFX.start() : heroFX.stop() } })
    .to('.hero__title .ln:nth-child(1)', { x: '-5vw', ease: 'none' }, 0)
    .to('.hero__title .ln:nth-child(2)', { x: '7vw', ease: 'none' }, 0)
    .to('.hero__title .ln:nth-child(3)', { x: '-2vw', ease: 'none' }, 0);

  }
  /* ---------- header hides on the way down */
  ScrollTrigger.create({ start: 0, end: 'max', onUpdate: (s) => { if (intro.isActive()) return; gsap.to(head, { yPercent: s.direction === 1 && s.scroll() > 240 ? -180 : 0, duration: .45, ease: 'power3.out', overwrite: true }); } });

  /* ---------- marquee reacts to scroll speed */
  const mqT = reduce ? [] : $$('.mq__row').map((row) => { const d = +row.dataset.dir; return gsap.fromTo(row, { xPercent: d < 0 ? 0 : -50 }, { xPercent: d < 0 ? -50 : 0, duration: 46, ease: 'none', repeat: -1 }); });
  if (!reduce) { const skew = gsap.quickTo('.mq__row', 'skewX', { duration: .5, ease: 'power3' }); let back;
    ScrollTrigger.create({ trigger: '.mq', start: 'top bottom', end: 'bottom top', onUpdate: (s) => { const v = s.getVelocity(); gsap.to(mqT, { timeScale: 1 + Math.min(7, Math.abs(v) / 260), duration: .3, overwrite: true }); skew(gsap.utils.clamp(-14, 14, v / -220)); clearTimeout(back); back = setTimeout(() => { gsap.to(mqT, { timeScale: 1, duration: 1.2, overwrite: true }); skew(0); }, 140); } }); }

  /* ---------- task scene: pinned, the scroll steps through the options */
  const mm = gsap.matchMedia();
  let taskST = null;
  mm.add('(min-width:900px) and (min-height:700px) and (prefers-reduced-motion:no-preference)', () => {
    taskST = ScrollTrigger.create({ trigger: taskEl, start: 'top top', end: () => '+=' + innerHeight * .46 * T.length, pin: true, anticipatePin: 1, onUpdate: (s) => setTask(Math.min(T.length - 1, Math.floor(s.progress * T.length * .999))) });
    return () => { taskST = null; };
  });
  opts.forEach((o, i) => o.addEventListener('click', () => { if (taskST && lenis) lenis.scrollTo(taskST.start + (taskST.end - taskST.start) * (i + .4) / T.length, { duration: .9 }); else setTask(i); }));

  /* ---------- statement: words fill in with the scroll */
  if (!reduce) { const tl = gsap.timeline({ scrollTrigger: { trigger: '#say', start: 'top 82%', end: 'bottom 56%', scrub: .5 } });
    $$('#say > *').forEach((el, i) => { const pl = el.classList.contains('pl'); tl.fromTo(el, { opacity: .13, scale: pl ? .3 : 1 }, { opacity: 1, scale: 1, duration: 1, ease: pl ? 'back.out(2.4)' : 'none' }, i * .5); }); }

  /* ---------- gallery: pinned, moves sideways. Names run across the seams. */
  mm.add('(min-width:900px) and (prefers-reduced-motion:no-preference)', () => {
    const track = $('#galTrack'), dist = () => track.scrollWidth - innerWidth;
    const tw = gsap.to(track, { x: () => -dist(), ease: 'none', scrollTrigger: { trigger: '.gal', start: 'top top', end: () => '+=' + dist(), pin: true, scrub: .7, anticipatePin: 1, invalidateOnRefresh: true, onUpdate: (s) => gsap.set('.gal__bar i', { scaleX: s.progress }) } });
    $$('.pan:not(.pan--intro)', track).forEach((pn) => {
      gsap.fromTo($('.pan__name', pn), { xPercent: 14 }, { xPercent: -14, ease: 'none', scrollTrigger: { trigger: pn, containerAnimation: tw, start: 'left right', end: 'right left', scrub: true } });
      gsap.fromTo($('.pan__tex', pn), { backgroundPosition: '30% 50%' }, { backgroundPosition: '70% 50%', ease: 'none', scrollTrigger: { trigger: pn, containerAnimation: tw, start: 'left right', end: 'right left', scrub: true } });
    });
  });

  /* ---------- catalogue: tiles rise in batches */
  if (!reduce) ScrollTrigger.batch(items, { start: 'top 94%', once: true, onEnter: (b) => gsap.from(b, { y: 60, opacity: 0, duration: .9, ease: 'power3.out', stagger: .07, clearProps: 'transform,opacity' }) });

  /* ---------- footer wordmark */
  const word = $('.foot__word b'); word.textContent = word.textContent.trim() || 'AlmatyAgroExport'; word.innerHTML = [...word.textContent].map((c) => `<span>${c}</span>`).join('');
  function fitWord() { word.style.fontSize = '100px'; const w = word.getBoundingClientRect().width, box = $('.foot__word').clientWidth; word.style.fontSize = (100 * box / w * .995) + 'px'; }
  fitWord();
  ScrollTrigger.create({ trigger: '.foot__word', start: 'top bottom', onToggle: (st) => { root.classList.toggle('at-foot', st.isActive); syncCart(); } });
  if (!reduce) gsap.from($$('span', word), { yPercent: 105, duration: 1.1, ease: 'expo.out', stagger: .035, scrollTrigger: { trigger: '.foot__word', start: 'top 96%', once: true } });

  /* ---------- line masks for headings */
  $$('[data-lines]').forEach((el) => {
    el.innerHTML = el.innerHTML.split(/<br\s*\/?>/i).map((s) => `<span class="ln"><span class="ln__in">${s}</span></span>`).join('');
    if (!reduce) gsap.from($$('.ln__in', el), { yPercent: 115, duration: 1.1, ease: 'expo.out', stagger: .1, scrollTrigger: { trigger: el, start: 'top 90%', once: true } });
  });

  /* ---------- pointer: follower label and magnetic buttons */
  if (fine && !reduce) {
    const cur = $('.cur'), xt = gsap.quickTo(cur, 'x', { duration: .4, ease: 'power3' }), yt = gsap.quickTo(cur, 'y', { duration: .4, ease: 'power3' });
    addEventListener('pointermove', (e) => { xt(e.clientX); yt(e.clientY); }, { passive: true });
    document.addEventListener('pointerover', (e) => { const t = e.target.closest('[data-cur]'); if (t) { cur.textContent = t.dataset.cur; cur.classList.add('on'); } else cur.classList.remove('on'); });
    $$('.mag').forEach((el) => { const mxT = gsap.quickTo(el, 'x', { duration: .5, ease: 'power3' }), myT = gsap.quickTo(el, 'y', { duration: .5, ease: 'power3' });
      el.addEventListener('pointermove', (e) => { const r = el.getBoundingClientRect(); mxT((e.clientX - r.left - r.width / 2) * .28); myT((e.clientY - r.top - r.height / 2) * .4); });
      el.addEventListener('pointerleave', () => { gsap.to(el, { x: 0, y: 0, duration: .9, ease: 'elastic.out(1,.4)', overwrite: true }); }); });
  }

  (document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve()).then(() => { fitWord(); if (flow) flow.size(); ScrollTrigger.refresh(); if (!intro.isActive()) setLines(); });
  window.__setView = setView; window.__setTask = setTask; window.__flow = flow;
}

try { if (!window.gsap || !window.ScrollTrigger || !window.Flip) throw new Error('motion libraries did not load'); init(); } catch (e) { fail(e); }
})();
