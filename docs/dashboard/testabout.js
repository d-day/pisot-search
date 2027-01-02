// Test-run about popups of docs/dashboard.html: testAboutOpen, hideTestAbout,
// showTestAbout, refreshTestAbout, testAboutTarget and the tooltip document
// listeners. The page loads this file before its main script block, and
// analysis/dashboard_page.js runs the same file the same way, so the two never
// drift. testAbout and $ stay on the page and resolve when the popups run,
// after every script has loaded; document, innerWidth and innerHeight come from
// the browser.
let testAboutOpen = '';
function hideTestAbout() {
  if (!testAboutOpen) return;
  testAboutOpen = '';
  const tip = $('heatTooltip');
  tip.classList.remove('about'); tip.style.opacity = 0; tip.style.maxWidth = '';
}
function showTestAbout(target) {
  const id = target.dataset.testAbout, html = testAbout.get(id);
  if (!html) return;
  const tip = $('heatTooltip'), r = target.getBoundingClientRect();
  testAboutOpen = id;
  tip.classList.add('about');
  tip.innerHTML = html;
  const edge = document.body.getBoundingClientRect().left, room = edge - 16, beside = room >= 240;
  tip.style.left = '8px';
  tip.style.maxWidth = (beside ? Math.min(400, room) : Math.min(400, innerWidth - 16)) + 'px';
  const w = tip.offsetWidth, h = tip.offsetHeight;
  const top = beside ? Math.min(r.top, innerHeight - h - 8)
    : r.bottom + 8 + h > innerHeight - 8 ? r.top - h - 8 : r.bottom + 8;
  tip.style.left = (beside ? edge - 8 - w : Math.max(8, Math.min(r.left, innerWidth - w - 8))) + 'px';
  tip.style.top = Math.max(8, top) + 'px';
  tip.style.opacity = 1;
}
function refreshTestAbout() {
  if (!testAboutOpen) return;
  const html = testAbout.get(testAboutOpen);
  if (html) $('heatTooltip').innerHTML = html; else hideTestAbout();
}
const testAboutTarget = e => e.target && e.target.closest ? e.target.closest('[data-test-about]') : null;
document.addEventListener('mouseover', e => {
  const target = testAboutTarget(e);
  if (target) showTestAbout(target); else hideTestAbout();
});
document.addEventListener('mouseleave', hideTestAbout);
document.addEventListener('focusin', e => {
  const target = testAboutTarget(e);
  if (target) showTestAbout(target); else hideTestAbout();
});
document.addEventListener('click', e => {
  const target = testAboutTarget(e);
  if (target) showTestAbout(target); else hideTestAbout();
});
document.addEventListener('keydown', e => { if (e.key === 'Escape') hideTestAbout(); });
// Node unit tests (testabout.test.js) load this file directly; browsers skip this line.
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { hideTestAbout, showTestAbout, refreshTestAbout, testAboutTarget };
}
