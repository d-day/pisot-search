// Unit tests for the test-run about popups in docs/dashboard/testabout.js.
// Run: node docs/dashboard/testabout.test.js
// (analysis/test_dashboard_testabout_unit.py runs this file in CI). The page's
// globals ($, testAbout, document, innerWidth/innerHeight) are stubbed on
// globalThis as the page provides them; testAboutOpen is the module's own state.
const assert = require('assert');

function fakeEl() {
  const classes = new Set();
  return { innerHTML: '', style: {}, dataset: {},
    offsetWidth: 262, offsetHeight: 300,
    classList: { add: c => classes.add(c), remove: (...cs) => cs.forEach(c => classes.delete(c)),
      contains: c => classes.has(c) },
    _classes: classes,
    getBoundingClientRect: () => ({ left: 50, top: 100, right: 100, bottom: 120 }) };
}
const tip = fakeEl();
globalThis.$ = id => (id === 'heatTooltip' ? tip : null);
globalThis.testAbout = new Map([['run-1', '<b>run one</b>']]);
let bodyLeft = 290;
const docListeners = {};
globalThis.document = { body: { getBoundingClientRect: () => ({ left: bodyLeft }) },
  addEventListener: (t, fn) => { docListeners[t] = fn; } };
globalThis.innerWidth = 1400;
globalThis.innerHeight = 900;
const ta = require('./testabout.js');

let t = 0;
function eq(actual, want, label) {
  t++;
  assert.strictEqual(actual, want, label);
}

const aboutBtn = { dataset: { testAbout: 'run-1' },
  getBoundingClientRect: () => ({ left: 50, top: 100, right: 100, bottom: 120 }) };
const plainBtn = { dataset: {},
  getBoundingClientRect: () => ({ left: 50, top: 100, right: 100, bottom: 120 }) };

// Finding the about button from an event.
eq(ta.testAboutTarget({ target: { closest: sel => sel === '[data-test-about]' ? aboutBtn : null } }),
  aboutBtn, 'an event on the button finds it');
eq(ta.testAboutTarget({ target: { closest: () => null } }), null, 'an event elsewhere finds nothing');
eq(ta.testAboutTarget({ target: {} }), null, 'a target without closest finds nothing');
eq(ta.testAboutTarget({}), null, 'an event without a target finds nothing');

// Hiding with nothing open touches nothing.
ta.hideTestAbout();
eq(tip.style.opacity, undefined, 'hiding while closed leaves the tooltip alone');

// Opening an unknown run touches nothing.
ta.showTestAbout(plainBtn);
eq(tip.innerHTML, '', 'an unknown run opens no popup');

// Opening a known run fills and places the tooltip left of the page.
ta.showTestAbout(aboutBtn);
eq(tip.innerHTML, '<b>run one</b>', 'the popup shows the run text');
eq(tip.classList.contains('about'), true, 'the popup takes the about style');
eq(tip.style.opacity, 1, 'the popup turns visible');
eq(tip.style.left, '20px', 'the popup sits left of the page');
eq(tip.style.maxWidth, '274px', 'the popup is no wider than the space there');

// A narrow page puts the popup beside the button instead.
bodyLeft = 100;
ta.showTestAbout(aboutBtn);
eq(tip.style.maxWidth, '400px', 'a narrow page lets the popup run full width');
bodyLeft = 290;

// A button near the bottom opens the popup above it.
const lowBtn = { dataset: { testAbout: 'run-1' },
  getBoundingClientRect: () => ({ left: 50, top: 800, right: 100, bottom: 820 }) };
bodyLeft = 100;
ta.showTestAbout(lowBtn);
eq(tip.style.top, '492px', 'a low button opens the popup above it');
bodyLeft = 290;

// Refreshing follows the notes; losing them closes the popup.
globalThis.testAbout.set('run-1', '<b>run one, retold</b>');
ta.refreshTestAbout();
eq(tip.innerHTML, '<b>run one, retold</b>', 'a refresh shows the new text');
globalThis.testAbout.delete('run-1');
ta.refreshTestAbout();
eq(tip.style.opacity, 0, 'a run without text closes the popup');
eq(tip.classList.contains('about'), false, 'a closed popup drops the about style');
globalThis.testAbout.set('run-1', '<b>run one</b>');

// The document listeners wire hover, focus, click, leave and Escape.
eq(Object.keys(docListeners).sort().join(', '),
  'click, focusin, keydown, mouseleave, mouseover', 'the tooltip listens for hover, focus, click, leave and Escape');
docListeners.mouseover({ target: { closest: () => aboutBtn } });
eq(tip.style.opacity, 1, 'hovering the button opens the popup');
docListeners.mouseover({ target: { closest: () => null } });
eq(tip.style.opacity, 0, 'moving off the button closes the popup');
docListeners.focusin({ target: { closest: () => aboutBtn } });
eq(tip.style.opacity, 1, 'focusing the button opens the popup');
docListeners.click({ target: { closest: () => null } });
eq(tip.style.opacity, 0, 'clicking elsewhere closes the popup');
docListeners.click({ target: { closest: () => aboutBtn } });
eq(tip.style.opacity, 1, 'clicking the button opens the popup');
docListeners.keydown({ key: 'Enter' });
eq(tip.style.opacity, 1, 'another key leaves the popup open');
docListeners.keydown({ key: 'Escape' });
eq(tip.style.opacity, 0, 'Escape closes the popup');
docListeners.mouseleave();
eq(tip.style.opacity, 0, 'leaving the page keeps the popup closed');

console.log(`all ${t} testabout unit checks passed`);
