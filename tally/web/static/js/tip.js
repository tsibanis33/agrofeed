/* One tooltip for the page: any element with data-tip shows it on hover, keyboard focus or tap. Escape closes it. */
(() => {
  const tip = Object.assign(document.createElement('div'), {id: 'tip', hidden: true});
  tip.setAttribute('role', 'tooltip');
  document.body.append(tip);
  let host = null, timer;

  const hide = () => { clearTimeout(timer); host?.removeAttribute('aria-describedby'); host = null; tip.hidden = true; };
  const show = el => {
    clearTimeout(timer);
    if (el === host) return;
    hide();
    host = el;
    tip.textContent = el.dataset.tip;
    tip.hidden = false;
    el.setAttribute('aria-describedby', 'tip');
    const a = el.getBoundingClientRect(), t = tip.getBoundingClientRect(), gap = 6;
    const below = a.bottom + gap + t.height <= innerHeight;
    tip.style.left = Math.max(8, Math.min(a.left, document.documentElement.clientWidth - t.width - 8)) + 'px';
    tip.style.top = Math.max(8, below ? a.bottom + gap : a.top - gap - t.height) + 'px';
  };
  const of = e => e.target.closest?.('[data-tip]');

  document.addEventListener('mouseover', e => {
    if (e.target === tip) return clearTimeout(timer);
    const el = of(e);
    clearTimeout(timer);
    timer = el ? setTimeout(show, host ? 0 : 120, el) : setTimeout(hide, 120);
  });
  document.addEventListener('focusin', e => { const el = of(e); el && el.matches(':focus-visible') ? show(el) : hide(); });
  document.addEventListener('click', e => { const el = of(e); el && !el.closest('a[href], tbody button, .icon-btn') ? show(el) : e.target !== tip && hide(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') hide(); });
  addEventListener('scroll', hide, {capture: true, passive: true});
})();
