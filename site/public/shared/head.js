/* head.js: the floating header of both layouts hides on the way down and comes back on the way up.
   It moves only when that state changes, after `turn` px of scroll one way. A new tween on every scroll event and the
   small back-steps of a touch scroll made it jerk (snapshot of the owner, 07.12). Above `top` px it always shows.
   busy(): while it is true (the intro brings the header in) the scroll does not move the header. */
(() => {
  'use strict';
  window.AAEHead = (head, { reduce = false, turn = 12, top = 240, busy = () => false } = {}) => {
    let shown = true, last = 0, run = 0;
    const show = (v) => {
      if (v === shown) return;
      shown = v;
      gsap.to(head, { yPercent: v ? 0 : -180, duration: reduce ? 0 : v ? .42 : .3, ease: v ? 'power3.out' : 'power2.in', overwrite: true });
    };
    /* y: the scroll position now. The run of one direction grows; a step the other way starts a new run. */
    const scrolled = (y) => {
      const dy = y - last; last = y;
      if (busy() || !dy) return;
      run = Math.sign(dy) === Math.sign(run) ? run + dy : dy;
      if (y < top || run < -turn) show(true); else if (run > turn) show(false);
    };
    ScrollTrigger.create({ start: 0, end: 'max', onUpdate: (s) => scrolled(s.scroll()) });
    return { show, scrolled, get shown() { return shown; } };
  };
})();
