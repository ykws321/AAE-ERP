/* Макет «По задаче»: человек выбирает, что он производит. В центре стола — изделие, вокруг — чаши
   с сырьём. Ниже изделие собирается на глазах: настоящее видео или смена кадра. */
(() => {
'use strict';
const root = document.documentElement, A = window.AAE;
if (!A || !window.gsap || !window.ScrollTrigger || !A.T.length) { root.classList.add('ready'); return; }
const { $, $$, reduce, fine, P, byId, T, CATS, esc, money, pos, bowl } = A;
gsap.registerPlugin(ScrollTrigger);
A.initScroll(); A.grain($('.grain'));
const hero = $('.hero'), head = $('.head');
let headCtl = null;
const BASE = '/media/task/scene/';
/* сцены с видео превращения; у остальных — смена кадра */
/* top: первая строка кадра (из 720), где струя уже чёткая. Выше струя идёт до верха раздела: льют сверху, из-за кадра. */
const SCENES = { cakes: { video: true, top: 82 }, bread: { video: true, top: 64 }, meat: { video: true }, cafe: { video: false }, trade: { video: false } };
const scene = (t) => SCENES[t.scene] ? Object.assign({ id: t.scene }, SCENES[t.scene]) : null;
const still = (s, n) => `${BASE}${s.id}-${n}.webp`;
const fromPrice = (ids) => { const v = ids.map((id) => byId[id].price).filter((x) => x != null); return v.length ? money(Math.min(...v)) : 'по запросу'; };
let cur = -1, view = 'task', q = '';

/* ---------- выбор задачи: светлая капсула едет к выбору */
const tasksEl = $('#tasks');
tasksEl.insertAdjacentHTML('beforeend', T.map((t, i) => { const s = scene(t); const icon = s ? `background-image:url(${still(s, 1)})` : `background-color:${t.hex}`; return `<button class="task" role="tab" data-i="${i}" aria-selected="false"><i style="${icon}"></i>${esc(t.title)}</button>`; }).join(''));
const taskBtns = $$('.task', tasksEl), hl = $('.tasks__hl');
const moveHl = (i, now) => { const b = taskBtns[i]; if (!b) return; const o = { x: b.offsetLeft, y: b.offsetTop, width: b.offsetWidth, height: b.offsetHeight }; if (now || reduce) gsap.set(hl, o); else gsap.to(hl, Object.assign({ duration: .65, ease: 'power3.inOut' }, o)); };
taskBtns.forEach((b, i) => b.addEventListener('click', () => setTask(i)));

/* ---------- стол: изделие в центре, чаши вокруг */
const satsEl = $('#sats'), linesEl = $('#lines'), dishEl = $('#dish');
function dish(t, first) {
  const s = scene(t), url = s ? still(s, 1) : '';
  const el = document.createElement('i'); if (url) el.style.backgroundImage = `url(${url})`;
  const old = $$('i', dishEl); dishEl.append(el);
  if (first || reduce) { old.forEach((o) => o.remove()); return; }
  gsap.fromTo(el, { opacity: 0, scale: .86, rotation: -10 }, { opacity: 1, scale: 1, rotation: 0, duration: .9, ease: 'expo.out' });
  old.forEach((o) => gsap.to(o, { opacity: 0, scale: 1.06, duration: .45, ease: 'power2.in', onComplete: () => o.remove() }));
}
/* up: a bowl above the dish, its label goes over it */
const layout = (t) => { const n = t.ids.length, R = 40, s = n <= 3 ? 25 : n <= 5 ? 22 : n <= 7 ? 19 : 16.5; return t.ids.map((id, k) => { const a = (-90 + 180 / n + 360 / n * k) * Math.PI / 180; return { id, x: 50 + Math.cos(a) * R, y: 50 + Math.sin(a) * R, s, a, up: Math.sin(a) < -.35 }; }); };
/* Labels and lines follow the real size of the stage, so they are placed again whenever it changes.
   A label never runs past the page margin: near a side of a phone it moves in. A bowl above the dish has its label over
   it (sat--up): under it the label lay on the dish and its line cut the words (snapshot of the owner, 07.12). So every
   line runs from the dish to the edge of its bowl and meets no label. */
let curL = null;
function place() {
  const L = curL, st = $('#stage').getBoundingClientRect(), labs = $$('.sat__lab', satsEl); if (!L || !st.width) return;
  const vw = document.documentElement.clientWidth, m = 16;
  /* from the end positions of the layout, not from the screen: the bowls may still be flying in */
  labs.forEach((lb, i) => { const o = L[i], w = lb.offsetWidth, cx = st.left + st.width * o.x / 100; const dx = Math.max(0, m - (cx - w / 2)) - Math.max(0, cx + w / 2 - (vw - m)); lb.style.setProperty('--nx', dx.toFixed(1) + 'px'); });
  linesEl.innerHTML = L.map((o) => {
    const c = Math.cos(o.a), s = Math.sin(o.a), r = 40 - o.s / 2 + 1;
    return `<line pathLength="1" x1="${50 + c * 26}" y1="${50 + s * 26}" x2="${50 + c * r}" y2="${50 + s * r}"/>`;
  }).join('');
}
if (window.ResizeObserver) new ResizeObserver(() => place()).observe($('#stage'));
if (document.fonts && document.fonts.ready) document.fonts.ready.then(place);
function drawSats(t, first) {
  const L = layout(t);
  satsEl.innerHTML = L.map((o) => { const p = byId[o.id]; return `<button class="sat rb${o.up ? ' sat--up' : ''}" data-open="${o.id}" data-cur="Открыть" aria-label="${esc(p.name)}, ${money(p.price)} за кг" style="left:${o.x}%;top:${o.y}%;width:${o.s}%">${bowl(p).replace(/^<span class="rb[^>]*>|<\/span>$/g, '')}<span class="sat__lab">${esc(p.name)}<span>${money(p.price)}${p.price == null ? '' : ' за кг'}</span></span></button>`; }).join('');
  curL = L; place();
  if (first || reduce) return;
  gsap.from('.sat', { scale: 0, left: '50%', top: '50%', duration: 1.1, ease: 'elastic.out(1,.62)', stagger: .05 });
  gsap.fromTo('#lines line', { strokeDashoffset: 1 }, { strokeDashoffset: 0, duration: .7, ease: 'power2.out', stagger: .05, delay: .3 });
  gsap.fromTo('.sat__lab', { opacity: 0, y: 10 }, { opacity: 1, y: 0, duration: .5, stagger: .05, delay: .45 });
}

function setTask(i, first) {
  if (i === cur || !T[i]) return; const t = T[i]; cur = i;
  taskBtns.forEach((b, k) => b.setAttribute('aria-selected', String(k === i))); moveHl(i, first);
  $('#cnt').textContent = pos(t.ids.length); $('#from').textContent = fromPrice(t.ids);
  if (first || reduce) hero.style.setProperty('--glow', t.hex); else gsap.to(hero, { '--glow': t.hex, duration: .9 });
  dish(t, first);
  if (first || reduce) drawSats(t, true);
  else { gsap.to('#lines line', { opacity: 0, duration: .2 }); gsap.to('.sat', { scale: 0, left: '50%', top: '50%', duration: .34, ease: 'back.in(1.6)', stagger: .02, onComplete: () => drawSats(t) }); }
  drawBuild(); drawRows(first);
}

/* ---------- состав: изделие собирается на глазах */
const sceneEl = $('#scene'), legEl = $('#legend');
let un = null, vid = null, playing = false, built = false, buildTw = null;
function legend(t) {
  return t.groups.map(([g, ids]) => ids.map((id) => { const p = byId[id]; return `<div class="leg" data-id="${id}">${bowl(p)}<div><b>${esc(p.name)}</b><span>${esc(g)}</span></div><em>${money(p.price)}</em></div>`; }).join('')).join('');
}
function drawBuild() {
  const t = T[cur], s = scene(t);
  stopVideo(); built = false;
  legEl.innerHTML = legend(t);
  $('#baseName').textContent = t.base || '';
  $('#basePart').hidden = !t.base;
  sceneEl.className = 'scene' + (s ? '' : ' scene--bowls');
  if (!s) { sceneEl.innerHTML = t.ids.map((id) => bowl(byId[id])).join(''); return; }
  sceneEl.innerHTML = `<i class="scene__a" style="background-image:url(${still(s, 0)})"></i><canvas></canvas><i class="scene__b" style="background-image:url(${still(s, 1)})"></i>`;
  $$('.leg', legEl).forEach((el) => el.classList.add('is-dim'));
  if (reduce) return finish(true);
  if (ScrollTrigger.isInViewport(sceneEl, .35)) playBuild();
}
function finish(now) {
  built = true; playing = false;
  const b = $('.scene__b', sceneEl), a = $('.scene__a', sceneEl), cv = $('canvas', sceneEl);
  $$('.leg', legEl).forEach((el) => el.classList.remove('is-dim'));
  if (!b) return;
  if (now) { gsap.set(b, { opacity: 1, clipPath: 'none' }); if (a) gsap.set(a, { opacity: 0 }); if (cv) gsap.set(cv, { opacity: 0 }); return; }
  gsap.to(b, { opacity: 1, duration: .5, ease: 'power2.out' });
  if (cv) gsap.to(cv, { opacity: 0, duration: .5, delay: .1 });
}
function stopVideo() { playing = false; if (buildTw) { buildTw.kill(); buildTw = null; } if (vid) { vid.pause(); vid.removeAttribute('src'); vid.load(); vid = null; } }
/* строки состава загораются по ходу сборки */
function lightLegend(k) { const legs = $$('.leg', legEl); legs.forEach((el, i) => el.classList.toggle('is-dim', i >= Math.ceil(k * legs.length))); }
function playBuild() {
  const t = T[cur], s = scene(t); if (!s || built || playing) return;
  playing = true;
  const cv = $('canvas', sceneEl), b = $('.scene__b', sceneEl), a = $('.scene__a', sceneEl);
  if (!s.video || !window.AAEFlow) {
    gsap.set(b, { opacity: 1, clipPath: 'circle(0% at 50% 50%)' });
    buildTw = gsap.to(b, { clipPath: 'circle(75% at 50% 50%)', duration: 1.8, ease: 'power2.inOut', onUpdate() { lightLegend(this.progress()); }, onComplete: () => { gsap.set(a, { opacity: 0 }); finish(true); } });
    return;
  }
  if (!un) { const u = new AAEFlow.Unpack(720, 720, { edge: 1.6, lo: .3 }); un = u.ok ? u : false; }
  if (!un) return finish(true);
  /* струя: холст тянется вверх до верха раздела; раздел режет его по своему краю */
  const box = sceneEl.closest('.build__in') || sceneEl, k = 720 / (sceneEl.clientWidth || 720);
  const ext = s.top ? Math.max(0, Math.round((sceneEl.getBoundingClientRect().top - box.getBoundingClientRect().top) * k)) : 0;
  cv.width = 720; cv.height = 720 + ext; const x = cv.getContext('2d');
  if (ext) { cv.style.top = -(ext / k) + 'px'; cv.style.height = `calc(100% + ${ext / k}px)`; }
  vid = document.createElement('video'); vid.muted = true; vid.playsInline = true; vid.setAttribute('playsinline', ''); vid.preload = 'auto'; vid.src = `${BASE}${s.id}.mp4`;
  const v = vid;
  const fail = () => { if (v !== vid) return; stopVideo(); finish(false); };
  v.addEventListener('error', fail, { once: true });
  v.addEventListener('ended', () => { if (v === vid) finish(false); }, { once: true });
  v.addEventListener('playing', () => {
    if (v !== vid) return;
    gsap.to(a, { opacity: 0, duration: .25, delay: .05 });
    const tick = () => {
      if (v !== vid || !playing) return;
      if (un.frame(v)) {
        x.clearRect(0, 0, 720, 720 + ext);
        if (!s.top) x.drawImage(un.cv, 0, ext);
        else {
          /* кадр без затухающего верха; над ним — чёткая строка струи, вытянутая вверх (2 раза: струя плотная) */
          x.drawImage(un.cv, 0, s.top, 720, 720 - s.top, 0, ext + s.top, 720, 720 - s.top);
          for (let i = 0; i < 2; i++) x.drawImage(un.cv, 0, s.top, 720, 2, 0, 0, 720, ext + s.top + 1);
        }
      }
      if (v.duration) lightLegend(v.currentTime / v.duration);
      requestAnimationFrame(tick);
    };
    tick();
  }, { once: true });
  const p = v.play(); if (p && p.catch) p.catch(fail);
}
ScrollTrigger.create({ trigger: sceneEl, start: 'top 65%', onEnter: playBuild, onEnterBack: playBuild });
$('#addAll').addEventListener('click', (e) => { const n = A.addMany(T[cur].ids); if (!n && !reduce) gsap.fromTo(e.currentTarget, { x: -6 }, { x: 0, duration: .5, ease: 'elastic.out(1,.3)' }); });

/* ---------- каталог: подборка под задачу или весь прайс */
const catEl = $('#catalog'), rowsEl = $('#rowsIn'), rowsHl = $('.rows__hl');
const rowHTML = (id) => { const p = byId[id]; return `<div class="row" data-id="${id}"><button class="row__b" data-open="${id}" data-cur="Открыть" aria-label="Открыть товар: ${esc(p.name)}">${bowl(p)}</button><div class="row__n">${esc(p.name)}<span>${esc(p.note)}</span></div><div class="row__k">${esc(p.pack)} ${p.kg} кг</div><div class="row__p">${money(p.price)}</div><div class="row__t">${p.price == null ? '' : A.total(p) + ' за упаковку'}</div><button class="row__add" data-add="${id}" data-lbl aria-pressed="false" aria-label="В заявку: ${esc(p.name)}">В заявку</button></div>`; };
function drawRows(first) {
  const t = T[cur], ok = (p) => !q || (p.name + ' ' + p.note).toLowerCase().includes(q); let html = '';
  if (view === 'task') t.groups.forEach(([g, ids]) => { const l = ids.filter((id) => ok(byId[id])); if (l.length) html += `<h3 class="gh">${esc(g)}</h3>` + l.map(rowHTML).join(''); });
  else Object.entries(CATS).forEach(([c, name]) => { const l = P.filter((p) => p.cat === c && ok(p)); if (l.length) html += `<h3 class="gh">${esc(name)}</h3>` + l.map((p) => rowHTML(p.id)).join(''); });
  rowsEl.innerHTML = html || '<p class="empty">Ничего не найдено. Измените запрос.</p>'; A.sync(); gsap.set(rowsHl, { opacity: 0 });
  if (!first && !reduce) gsap.fromTo($$('.row,.gh', rowsEl), { opacity: 0, y: 22 }, { opacity: 1, y: 0, duration: .5, ease: 'power3.out', stagger: .025, clearProps: 'transform,opacity', onComplete: () => ScrollTrigger.refresh() }); else ScrollTrigger.refresh();
}
$$('.seg button').forEach((b) => b.addEventListener('click', () => { if (view === b.dataset.view) return; view = b.dataset.view; catEl.dataset.view = view; $$('.seg button').forEach((x) => x.setAttribute('aria-pressed', String(x === b))); drawRows(); }));
$('#q').addEventListener('input', (e) => { q = e.target.value.trim().toLowerCase(); drawRows(); });
if (fine && !reduce) { rowsEl.addEventListener('pointerover', (e) => { const r = e.target.closest('.row'); if (r) gsap.to(rowsHl, { y: r.offsetTop, height: r.offsetHeight, opacity: 1, duration: .4, ease: 'power3.out', overwrite: true }); }); $('#rows').addEventListener('pointerleave', () => gsap.to(rowsHl, { opacity: 0, duration: .3, overwrite: true })); }

/* ---------- полоса заявки */
const req = $('#req'); let atFoot = false;
const openLead = () => window.AAELead.open([...A.cart], { onSent: () => { A.cart.clear(); A.sync(); } });
A.onCart((c) => { $('#reqT').textContent = `В заявке ${pos(c.size)}`; const show = c.size && !atFoot; gsap.to(req, { y: show ? '0%' : '140%', duration: .7, ease: show ? 'back.out(1.4)' : 'power3.in', overwrite: true }); if (c.size && headCtl) headCtl.show(true); });
$('#reqGo').addEventListener('click', openLead);
$('.cart').addEventListener('click', (e) => { if (!A.cart.size) return; e.preventDefault(); e.stopPropagation(); openLead(); });

/* ---------- запуск */
const h1 = A.lines($('#h1'));
setTask(0, true);
root.classList.add('ready');
let intro = { isActive: () => false };
if (!reduce) {
  gsap.set(head, { yPercent: -180 });
  intro = gsap.timeline({ delay: .1 })
    .from(h1, { yPercent: 115, duration: 1.2, ease: 'expo.out', stagger: .1 })
    .from('#dish i', { scale: .7, rotation: -25, opacity: 0, duration: 1.4, ease: 'expo.out' }, .15)
    .from('.task', { scale: .6, opacity: 0, duration: .7, ease: 'back.out(1.8)', stagger: .06 }, .45)
    .from(hl, { opacity: 0, duration: .4 }, .8)
    .from('.sat', { scale: 0, left: '50%', top: '50%', duration: 1.2, ease: 'elastic.out(1,.6)', stagger: .06 }, .7)
    .fromTo('#lines line', { strokeDashoffset: 1 }, { strokeDashoffset: 0, duration: .7, ease: 'power2.out', stagger: .05 }, 1.05)
    .from('.sat__lab', { opacity: 0, y: 10, duration: .5, stagger: .05 }, 1.2)
    .from('.pick > *', { y: 22, opacity: 0, duration: .7, ease: 'power3.out', stagger: .08 }, .9)
    .to(head, { yPercent: 0, duration: .9, ease: 'expo.out' }, 1);
  gsap.to('#dish', { yPercent: -8, scale: 1.04, ease: 'none', scrollTrigger: { trigger: hero, start: 'top top', end: 'bottom top', scrub: true } });
  gsap.to('#sats, #lines', { yPercent: 6, ease: 'none', scrollTrigger: { trigger: hero, start: 'top top', end: 'bottom top', scrub: true } });
}
/* the header hides on the way down and comes back on the way up (shared/head.js) */
headCtl = window.AAEHead(head, { reduce, busy: () => intro.isActive() });

A.reveal('[data-lines]');
if (!reduce) {
  gsap.fromTo('.steps__line', { scaleX: 0 }, { scaleX: 1, ease: 'none', scrollTrigger: { trigger: '.steps', start: 'top 80%', end: 'top 35%', scrub: .6 } });
  gsap.from('.step', { y: 60, opacity: 0, duration: .9, ease: 'power3.out', stagger: .14, scrollTrigger: { trigger: '.steps', start: 'top 78%', once: true } });
}
const word = $('.foot__word b'); word.textContent = word.textContent.trim() || 'AlmatyAgroExport'; word.innerHTML = [...word.textContent].map((c) => `<span>${esc(c)}</span>`).join('');
const fit = () => { word.style.fontSize = '100px'; word.style.fontSize = (100 * $('.foot__word').clientWidth / word.getBoundingClientRect().width * .995) + 'px'; };
fit(); ScrollTrigger.create({ trigger: '.foot__word', start: 'top bottom', onToggle: (s) => { atFoot = s.isActive; A.sync(); } });
if (!reduce) gsap.from($$('span', word), { yPercent: 105, duration: 1.1, ease: 'expo.out', stagger: .035, scrollTrigger: { trigger: '.foot__word', start: 'top 96%', once: true } });
A.pointer(); A.sync();
let rz; addEventListener('resize', () => { clearTimeout(rz); rz = setTimeout(() => { fit(); moveHl(cur, true); }, 200); });
(document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve()).then(() => { fit(); moveHl(cur, true); ScrollTrigger.refresh(); });
window.__setTask = setTask;
})();
