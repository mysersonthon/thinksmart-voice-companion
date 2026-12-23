// node --test projects/thinksmart-client/web/v2/test/pi-shell.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const tick = () => new Promise(resolve => setImmediate(resolve));
const laptop = 'https://laptop.example/shell/';
const desktop = 'https://desktop.example/';

function setup(saved = new Map()) {
  const fields = new Map();
  const element = () => ({
    setAttribute(key, value) { this[key] = value; },
    removeAttribute(key) { delete this[key]; },
    focus() {},
    select() {},
    remove() { this.removed = true; },
  });
  const find = key => {
    if (!fields.has(key)) fields.set(key, element());
    return fields.get(key);
  };
  const targets = ['laptop', 'desktop'].map(target => ({ ...element(), dataset: { target }, textContent: target }));
  const frames = [], requests = [], timers = new Set();
  const root = { querySelector: find, querySelectorAll: () => targets };
  const panel = { hidden: true, replaceChildren() {} };
  find('.pi-stage').append = frame => frames.push(frame);
  find('#pi-draft').hidden = true;
  const document = {
    getElementById: () => panel,
    createElement: tag => tag === 'div' ? root : element(),
    addEventListener() {},
  };
  const window = { addEventListener(type, fn) { this[type] = fn; } };
  const mode = value => window['thinksmart:modechange']({ detail: { mode: value } });
  const connect = value => {
    find('input').value = value;
    find('form').onsubmit({ preventDefault() {} });
  };
  const env = {
    document, window, URL, AbortController, location: new URL('https://tablet.example/'),
    localStorage: {
      getItem: key => saved.get(key),
      setItem: (key, value) => saved.set(key, value),
      removeItem: key => saved.delete(key),
    },
    fetch: async (url, opts) => { requests.push({ url, opts }); return { type: 'opaque' }; },
    setTimeout(fn) { timers.add(fn); return fn; },
    clearTimeout(fn) { timers.delete(fn); },
  };
  vm.runInNewContext(fs.readFileSync(require.resolve('../pi-shell.js'), 'utf8'), env);
  return { find, targets, frames, requests, timers, mode, connect, env, panel };
}

test('do not contact either target in daily mode or with an unsafe address', () => {
  const { mode, connect, find, requests } = setup();
  mode('agy');
  for (const url of ['javascript:alert(1)', 'http://mixed.example/', 'https://user:pass@host.example/',
    'https://host.example/?token=private', 'https://tablet.example/index.html']) {
    connect(url);
    assert.equal(find('input')['aria-invalid'], 'true');
  }
  assert.equal(requests.length, 0);
});

test('unsubmitted addresses stay local to each target across mode changes', () => {
  const saved = new Map([['thinksmart.pi-shell.laptop', laptop]]);
  const { find, targets, mode, requests } = setup(saved);
  const input = find('input');
  mode('agy');
  find('.pi-edit').onclick();
  input.value = 'https://new-laptop';
  input.oninput();
  mode('daily');
  mode('agy');
  assert.equal(input.value, 'https://new-laptop');
  targets[1].onclick();
  assert.equal(input.value, '');
  input.value = 'https://new-desktop';
  input.oninput();
  targets[0].onclick();
  assert.equal(input.value, 'https://new-laptop');
  assert.deepEqual(requests.map(r => r.url), [laptop]);
  assert.deepEqual([...saved.values()], [laptop]);
});

test('only the selected page can finish loading, and returning keeps it mounted', async () => {
  const saved = new Map();
  const { mode, targets, connect, frames, requests, timers, find } = setup(saved);
  mode('agy');
  connect(laptop);
  await tick();
  targets[1].onclick();
  assert.ok(requests[0].opts.signal.aborted && frames[0].removed);
  connect(desktop);
  await tick();
  frames[0].onload();
  assert.equal(frames[1].hidden, true);
  frames[1].onload();
  assert.equal(frames[1].hidden, false);
  assert.equal(find('.pi-help').hidden, true);
  assert.equal(find('.pi-retry').hidden, true);
  assert.equal(timers.size, 0);
  mode('gemini');
  mode('agy');
  assert.equal(requests.length, 2);
  const next = setup(saved);
  assert.equal(next.requests.length, 0);
  next.mode('agy');
  next.targets[1].onclick();
  await tick();
  assert.deepEqual(next.requests.map(r => r.url), [laptop, desktop]);
  assert.deepEqual(next.frames.map(frame => frame.src), [desktop]);
});

test('failed probes and stalled frames fall back to a retryable state', async () => {
  const { mode, connect, env, frames, timers, find } = setup();
  mode('agy');
  const probe = env.fetch;
  env.fetch = async () => { throw new Error('offline'); };
  connect(laptop);
  await tick();
  assert.match(find('h2').textContent, /无法连接/);
  assert.equal(frames.length, 0);
  env.fetch = probe;
  connect(laptop);
  await tick();
  [...timers][0]();
  frames[0].onload();
  assert.match(find('h2').textContent, /无法连接/);
  assert.ok(frames[0].removed);
  connect(laptop);
  await tick();
  frames[1].onload();
  assert.equal(find('.pi-placeholder').hidden, true);
  env.window.offline();
  assert.match(find('h2').textContent, /无法连接/);
});

test('dictation stops on exit and a late result cannot leak into another draft', () => {
  const { mode, targets, env, find } = setup();
  let current;
  env.window.SpeechRecognition = class {
    start() { current = this; }
    abort() { this.aborted = true; }
  };
  mode('agy');
  find('.pi-dictate').onclick();
  const old = current;
  find('textarea').value = '检查文档';
  mode('daily');
  assert.ok(old.aborted);
  mode('agy');
  targets[1].onclick();
  find('.pi-dictate').onclick();
  const result = { resultIndex: 0, results: [[{ transcript: '运行测试' }]] };
  old.onresult(result);
  assert.equal(find('textarea').value, '');
  current.onresult(result);
  assert.equal(find('textarea').value, '运行测试');
  targets[0].onclick();
  find('.pi-dictate').onclick();
  assert.equal(find('textarea').value, '检查文档');
});

test('continuous voice dictation auto-sends on finish phrase or 4s silence and falls back safely', async () => {
  const { mode, connect, env, frames, timers, find, panel } = setup();
  const posted = [];
  panel.hidden = false;
  mode('agy');
  connect(laptop);
  await tick();
  frames[0].contentWindow = {
    postMessage: (msg, origin) => posted.push({ msg, origin }),
  };
  frames[0].onload();

  // 1. Multi-sentence append starts 4s silence timer; finish phrase strips suffix & sends immediately
  env.window['thinksmart:agy-voice']({ detail: { text: '帮我检查一下登录页面' } });
  assert.equal(find('#pi-draft').hidden, false);
  assert.equal(find('textarea').value, '帮我检查一下登录页面');
  assert.ok(timers.size >= 1);

  env.window['thinksmart:agy-voice']({ detail: { text: '顺便跑一下测试，我的话说完了直接发送' } });
  await tick();
  assert.equal(posted.length, 1);
  assert.equal(posted[0].origin, 'https://laptop.example');
  assert.equal(posted[0].msg.type, 'pi-shell:submit-prompt');
  assert.equal(posted[0].msg.text, '帮我检查一下登录页面，顺便跑一下测试');

  // Matching ack clears draft and collapses strip back to full screen
  env.window.message({
    source: frames[0].contentWindow,
    origin: 'https://laptop.example',
    data: { type: 'pi-shell:submit-ack', requestId: posted[0].msg.requestId, ok: true },
  });
  assert.equal(find('#pi-draft').hidden, true);
  assert.equal(find('textarea').value, '');

  // 2. Cancel phrase discards draft without sending
  env.window['thinksmart:agy-voice']({ detail: { text: '改一下配色' } });
  assert.equal(find('textarea').value, '改一下配色');
  env.window['thinksmart:agy-voice']({ detail: { text: '算了' } });
  assert.equal(find('#pi-draft').hidden, true);
  assert.equal(find('textarea').value, '');
  assert.equal(posted.length, 1);

  // 3. Silence timer fires auto-send without explicit finish phrase
  env.window['thinksmart:agy-voice']({ detail: { text: '把顶部栏再调紧凑一点' } });
  const pendingTimer = [...timers].at(-1);
  pendingTimer();
  await tick();
  assert.equal(posted.length, 2);
  assert.equal(posted[1].msg.text, '把顶部栏再调紧凑一点');
  // Ack timeout preserves text cleanly instead of dropping it
  const ackTimer = [...timers].at(-1);
  ackTimer();
  await tick();
  assert.equal(find('textarea').value, '把顶部栏再调紧凑一点');
  assert.match(find('#pi-draft small').textContent, /自动复制|手动复制/);
});
