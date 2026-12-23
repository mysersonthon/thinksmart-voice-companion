import {test} from 'node:test';
import assert from 'node:assert/strict';
import {historyTopics, parseTopics, requestReply} from '../conversation.mjs';
import {markdown} from '../markdown.mjs';
import {previewTopics, previewReply} from '../preview.mjs';

test('offline preview includes headings, a scrollable table, highlighted code and a local image', async () => {
  const text = await previewReply({messages: [{role: 'user', text: '怎么拍星空？'}]});
  const html = markdown(text);
  assert.match(html, /<h2>.*<h3>/s);
  assert.match(html, /class="gm-table"[^>]*><table>/);
  assert.match(html, /class="language-python"><span class="hljs-keyword">def/);
  assert.match(html, /<img src="[^"]*\/assets\/starfield-bg.webp"/);
});

test('history is isolated from transient pending requests and rejects invalid roles', () => {
  const topics = previewTopics();
  const roundtrip = parseTopics(JSON.stringify(topics.map(topic => ({...topic, pending: true}))));
  assert.deepEqual(roundtrip, topics);
  assert.throws(() => parseTopics('[]'));
  assert.throws(() => parseTopics('[{"messages":[{"role":"script","text":"x"}]}]'));
  assert.throws(() => parseTopics('[{"messages":[{"role":"assistant","text":true}]}]'));
});

test('drafts and empty topics never create saved placeholder chats or overwrite sent messages', () => {
  const sent = previewTopics();
  const mixed = [{messages: [], draft: '草稿'}, {...sent[0], draft: '未发送'}, {messages: []}, sent[1]];
  assert.deepEqual(historyTopics(mixed), sent);
  assert.deepEqual(parseTopics(JSON.stringify(mixed)), sent);
  assert.deepEqual(parseTopics('[{"messages":[]},{"messages":[]}]'), []);
  assert.equal(mixed[0].draft, '草稿');
});

test('raw HTML, scripts and application routes cannot create active content', () => {
  const html = markdown('<iframe src="/"></iframe>\n\n[x](javascript:alert(1))\n\n![x](/actions)\n\n![x](data:text/html,hello)');
  assert.doesNotMatch(html, /<iframe|<a |<img|<button/);
  assert.match(markdown('~~~unknown\n<script>hi</script>\n~~~'), /&lt;script&gt;/);
  assert.match(markdown('~~~html\n<script>hi</script>\n~~~'), /&lt;/);
});

test('HTTPS links omit opener/referrer and remote images require a tap', () => {
  const html = markdown('[site](https://example.org/)\n\n![image](https://example.org/preview.jpg)');
  assert.match(html, /rel="noopener noreferrer"/);
  assert.match(html, /<button class="gm-photo" data-src="https:\/\/example.org\/preview.jpg"/);
  assert.doesNotMatch(html, /<img/);
});

test('reply times out even when the adapter ignores cancellation', async () => {
  const controller = new AbortController();
  await assert.rejects(requestReply(() => new Promise(() => {}), [], controller, 10), reason => reason === 'timeout');
  assert.equal(controller.signal.aborted, true);
});

test('a stopped request ignores a late answer and a subsequent request can finish', async () => {
  const controller = new AbortController();
  let complete;
  const pending = requestReply(() => new Promise(resolve => { complete = resolve; }), [], controller);
  controller.abort('cancel');
  complete('late');
  await assert.rejects(pending, reason => reason === 'cancel');
  const messages = [{role: 'user', text: 'hello'}];
  const result = await requestReply(({messages: snapshot}) => {
    assert.notEqual(snapshot, messages);
    return snapshot[0].text;
  }, messages, new AbortController());
  assert.equal(result, 'hello');
  await assert.rejects(requestReply(() => '', [], new AbortController()), /Empty/);
});
