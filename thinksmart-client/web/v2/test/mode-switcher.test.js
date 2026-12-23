// Run with node --test projects/thinksmart-client/web/v2/test/mode-switcher.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { shouldToggleHudOnTarget } = require('../pet-play.js');

function setup() {
  const changes = [];
  const panels = {};
  const buttons = ['daily', 'gemini', 'agy'].map(mode => {
    panels['mode-' + mode] = { hidden: mode !== 'daily' };
    const attrs = { 'aria-controls': 'mode-' + mode, 'aria-pressed': String(mode === 'daily') };
    return {
      dataset: { mode },
      getAttribute: key => attrs[key],
      setAttribute: (key, value) => { attrs[key] = value; },
      addEventListener(type, fn) { this[type] = fn; },
    };
  });
  const document = {
    body: { dataset: { mode: 'daily', state: 'idle', role: 'crab' }, classList: { contains: () => false } },
    querySelectorAll: () => buttons,
    getElementById: id => panels[id],
    querySelector: selector => selector === '#mode-daily[hidden]' && panels['mode-daily'].hidden,
  };
  const window = { dispatchEvent: event => changes.push([event.type, event.detail.mode]) };
  class CustomEvent {
    constructor(type, { detail }) { this.type = type; this.detail = detail; }
  }
  vm.runInNewContext(fs.readFileSync(require.resolve('../mode-switcher.js'), 'utf8'),
    { document, window, CustomEvent });
  return { buttons, panels, changes, document, switchMode: window.switchMode };
}

test('tap and voice share one switch, retain the daily session and emit only real changes', () => {
  const { buttons, panels, changes, document, switchMode } = setup();
  const daily = panels['mode-daily'];
  const check = mode => {
    assert.equal(document.body.dataset.mode, mode);
    for (const b of buttons) {
      const active = b.dataset.mode === mode;
      assert.equal(b.getAttribute('aria-pressed'), String(active));
      assert.equal(panels[b.getAttribute('aria-controls')].hidden, !active);
    }
  };
  buttons[1].click();
  check('gemini');
  assert.equal(switchMode('unknown'), false);
  assert.equal(switchMode('gemini'), true);
  check('gemini');
  assert.equal(switchMode('agy'), true);
  check('agy');
  buttons[0].click();
  check('daily');
  assert.equal(panels['mode-daily'], daily);
  assert.equal(document.body.dataset.role, 'crab');
  assert.deepEqual(changes, ['gemini', 'agy', 'daily'].map(mode => ['thinksmart:modechange', mode]));
});

test('only a daily background tap reveals the pet controls', () => {
  const { document, switchMode } = setup();
  const background = { closest: () => null };
  const icon = { closest: selector => selector.includes('.mode-switcher') };
  assert.equal(shouldToggleHudOnTarget(icon, document), false);
  switchMode('gemini');
  assert.equal(shouldToggleHudOnTarget(background, document), false);
  switchMode('daily');
  assert.equal(shouldToggleHudOnTarget(background, document), true);
});
