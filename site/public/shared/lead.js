/* Заявка с сайта: окно с полями, отправка на /api/lead. Заявка приходит в CRM (D-145). */
(() => {
  'use strict';
  const S = window.SITE || { texts: {}, byId: {}, esc: (v) => String(v) };
  const t = (k, d) => (S.texts && S.texts[k]) || d;
  const phone = () => ((S.content && S.content.contacts) || {}).phone || '';
  const ERR = {
    phone: 'Проверьте номер: нужен полный, с кодом. Например, 8 701 000 00 00.',
    captcha: 'Подтвердите, что вы не робот, и отправьте ещё раз.',
    too_many: 'Сегодня заявок слишком много. Позвоните нам.',
  };
  let box = null, opts = {}, items = [], widget = null;

  function turnstile() {
    const key = S.content && S.content.turnstile;
    const slot = box.querySelector('.lead__cap');
    if (!key || !slot) return;
    const draw = () => { if (window.turnstile && widget === null) widget = window.turnstile.render(slot, { sitekey: key, theme: 'light' }); };
    if (window.turnstile) return draw();
    const sc = document.createElement('script');
    sc.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
    sc.async = true; sc.onload = draw; document.head.append(sc);
  }

  function build() {
    box = document.createElement('div');
    box.className = 'lead'; box.hidden = true;
    box.setAttribute('role', 'dialog'); box.setAttribute('aria-modal', 'true'); box.setAttribute('aria-labelledby', 'leadT');
    box.innerHTML = `<div class="lead__back" data-close></div>
<form class="lead__card" novalidate>
  <button type="button" class="lead__x" data-close aria-label="Закрыть"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 5l14 14M19 5L5 19"/></svg></button>
  <h2 class="lead__t" id="leadT">${S.esc(t('lead.title', 'Заявка'))}</h2>
  <p class="lead__lead">${S.esc(t('lead.lead', ''))}</p>
  <ul class="lead__items"></ul>
  <label class="lead__f"><span>Телефон</span><input name="phone" type="tel" inputmode="tel" autocomplete="tel" required maxlength="30"></label>
  <label class="lead__f"><span>Имя</span><input name="name" autocomplete="name" maxlength="80"></label>
  <label class="lead__f"><span>Компания</span><input name="company" autocomplete="organization" maxlength="120"></label>
  <label class="lead__f"><span>Комментарий</span><textarea name="comment" rows="3" maxlength="1000"></textarea></label>
  <label class="lead__trap" aria-hidden="true">Сайт <input name="website" tabindex="-1" autocomplete="off"></label>
  <div class="lead__cap"></div>
  <p class="lead__err" role="alert" hidden></p>
  <button class="lead__go" type="submit">${S.esc(t('lead.send', 'Отправить заявку'))}</button>
</form>
<div class="lead__done" hidden><p>${S.esc(t('lead.done', 'Заявка отправлена.'))}</p><button type="button" class="lead__go" data-close>Хорошо</button></div>`;
    document.body.append(box);
    box.addEventListener('click', (e) => { if (e.target.closest('[data-close]')) close(); });
    addEventListener('keydown', (e) => { if (e.key === 'Escape' && !box.hidden) close(); });
    box.querySelector('form').addEventListener('submit', send);
  }

  function open(ids, o = {}) {
    if (!box) build();
    opts = o; items = (ids || []).filter((id) => S.byId[id]);
    const list = box.querySelector('.lead__items');
    list.innerHTML = items.map((id) => `<li>${S.esc(S.byId[id].name)}</li>`).join('');
    list.hidden = !items.length;
    box.querySelector('form').hidden = false; box.querySelector('.lead__done').hidden = true;
    box.querySelector('.lead__err').hidden = true;
    box.hidden = false; document.documentElement.classList.add('lead-open');
    if (window.__lenis) window.__lenis.stop();
    turnstile();
    setTimeout(() => box.querySelector('input[name=phone]').focus(), 30);
  }

  function close() {
    if (!box || box.hidden) return;
    box.hidden = true; document.documentElement.classList.remove('lead-open');
    if (window.__lenis) window.__lenis.start();
  }

  async function send(e) {
    e.preventDefault();
    const f = e.target, err = box.querySelector('.lead__err'), btn = f.querySelector('.lead__go');
    const data = Object.fromEntries(new FormData(f).entries());
    const body = { name: data.name, phone: data.phone, company: data.company, comment: data.comment, website: data.website, items: items.map((id) => ({ id })), layout: S.layout };
    const cf = f.querySelector('[name="cf-turnstile-response"]'); if (cf) body.turnstile = cf.value;
    btn.disabled = true; err.hidden = true;
    try {
      const res = await fetch('/api/lead', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
      const out = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(out.error || 'network');
      f.reset(); f.hidden = true; box.querySelector('.lead__done').hidden = false;
      if (opts.onSent) opts.onSent();
    } catch (x) {
      const code = x && x.message;
      err.textContent = ERR[code] || `Не удалось отправить заявку.${phone() ? ' Позвоните нам: ' + phone() : ' Попробуйте ещё раз.'}`;
      err.hidden = false;
      if (window.turnstile && widget !== null) window.turnstile.reset(widget);
    } finally { btn.disabled = false; }
  }

  window.AAELead = { open, close };
})();
