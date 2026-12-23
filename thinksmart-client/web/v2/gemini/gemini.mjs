import {historyTopics, parseTopics, requestReply} from './conversation.mjs';
import {previewTopics, previewReply} from './preview.mjs';

const panel = document.getElementById('mode-gemini');
const get = selector => panel.querySelector(selector);
const icon = path => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${path}"/></svg>`;
const menu = icon('M3 5h18M3 12h12M3 19h18');
const compose = icon('M12 4H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-7M18 3l3 3L11 16l-4 1 1-4z');
const close = icon('M5 5l14 14M5 19 19 5');
const mic = icon('M9 6a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0zM5 11a7 7 0 0 0 14 0M12 18v4');
const send = icon('M12 20V4M5 11l7-7 7 7');
const stop = icon('M6 6h12v12H6z');
const copy = icon('M8 8h12v13H8zM4 16V3h11');
const speakerOn = icon('M4 9v6h4l5 4V5L8 9H4zM16.5 8.5a5 5 0 0 1 0 7M19 6a8.5 8.5 0 0 1 0 12');
const speakerOff = icon('M4 9v6h4l5 4V5L8 9H4zM17 9l6 6M23 9l-6 6');
const star = '<span class="gm-star" aria-hidden="true"></span>';
const AUTO_SPEAK_KEY = 'gemini.autoSpeak.v1';
const STOP_SPEAK_RE = /^(停止|停下|停|别念了|不要念了|别读了|不要读了|停止朗读|别说了|闭嘴|安静|暂停朗读)$/;

// Default to the same-origin tablet backend proxy unless ?demo is requested.
// An explicit async window.thinkSmartGemini({messages, signal}) bridge still overrides it.
function createBackendAdapter(onModel) {
  return async function backendReply({messages, signal}) {
    const response = await fetch('/api/gemini/chat', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({messages}),
      signal,
    });
    let data = null;
    try {
      data = await response.json();
    } catch {
      throw new Error('Invalid Gemini response');
    }
    if (!response.ok || !data?.ok || typeof data.reply !== 'string' || !data.reply.trim()) {
      throw new Error(data?.error || 'Gemini request failed');
    }
    if (typeof onModel === 'function' && typeof data.model === 'string' && data.model.trim()) {
      onModel(data.model.trim());
    }
    return data.reply;
  };
}

function isDemoMode() {
  try {
    return new URLSearchParams(location.search).has('demo');
  } catch {
    return false;
  }
}

let started = false;
async function start() {
  if (started || panel.hidden) return;
  started = true;
  try {
    const {markdown} = await import('./markdown.mjs');
    const customBridge = typeof window.thinkSmartGemini === 'function' ? window.thinkSmartGemini : null;
    mount(markdown, customBridge, !customBridge && isDemoMode());
  } catch (error) {
    started = false;
    panel.textContent = '加载网页 Gemini 失败，请刷新页面重试。';
    console.error('Failed to load Gemini', error);
  }
}
window.addEventListener('thinksmart:modechange', start);
start();

function mount(markdown, customBridge, preview) {
  const storageKey = preview ? 'gemini.preview.v1' : 'gemini.history.v1';
  panel.innerHTML = `
    <div class="gm-chat">
      <header class="gm-header">
        <button class="gm-action gm-menu" aria-label="会话列表" aria-expanded="false">${menu}</button>
        <b>Gemini</b>
        <small>${preview ? '本地预览' : ''}</small>
        <div class="gm-header-tools">
          <button type="button" class="gm-stop-speak" hidden aria-label="停止朗读">${stop}<span>停止朗读</span></button>
          <button type="button" class="gm-speak-toggle" aria-pressed="true" aria-label="自动朗读">${speakerOn}<span>自动朗读</span></button>
          <button type="button" class="gm-new" aria-label="新建会话">${compose}<span>新建会话</span></button>
        </div>
      </header>
      <div class="gm-scroll" tabindex="0" aria-label="会话内容">
        <div class="gm-messages" aria-live="polite"></div>
      </div>
      <div class="gm-footer">
        <div class="gm-notice" role="status"></div>
        <form class="gm-composer">
          <textarea rows="1" enterkeyhint="send" placeholder="问问 Gemini" aria-label="输入消息"></textarea>
          <button type="button" class="gm-action gm-mic" aria-label="语音输入" aria-pressed="false">${mic}</button>
          <button type="submit" class="gm-action gm-send" aria-label="发送" disabled>${send}</button>
        </form>
        <div class="gm-storage" role="status"></div>
      </div>
    </div>
    <div class="gm-overlay" hidden>
      <aside class="gm-drawer" aria-label="会话列表" hidden>
        <header>会话列表<button class="gm-action" aria-label="关闭会话列表">${close}</button></header>
        <button class="gm-new">${compose}新建会话</button>
        <div class="gm-topics"></div>
      </aside>
      <button class="gm-zoom" aria-label="关闭图片预览" hidden>${close}<img referrerpolicy="no-referrer" alt=""></button>
    </div>`;

  const input = get('textarea');
  const stream = get('.gm-scroll');
  const list = get('.gm-messages');
  const submit = get('.gm-send');
  const voice = get('.gm-mic');
  const overlay = get('.gm-overlay');
  const drawer = get('.gm-drawer');
  const zoom = get('.gm-zoom');
  const image = get('.gm-zoom img');
  const menuButton = get('.gm-menu');
  const modelLabel = get('.gm-header small');
  const autoSpeakButton = get('.gm-speak-toggle');
  const stopSpeakButton = get('.gm-stop-speak');
  let autoSpeak = true;
  try {
    const savedAuto = localStorage.getItem(AUTO_SPEAK_KEY);
    if (savedAuto === '0' || savedAuto === 'false') autoSpeak = false;
  } catch { /* ignore storage errors */ }
  let isSpeaking = false;

  function renderSpeakControls() {
    autoSpeakButton.setAttribute('aria-pressed', String(autoSpeak));
    autoSpeakButton.setAttribute('aria-label', autoSpeak ? '关闭自动朗读' : '开启自动朗读');
    autoSpeakButton.innerHTML = `${autoSpeak ? speakerOn : speakerOff}<span>${autoSpeak ? '自动朗读' : '已静音'}</span>`;
    stopSpeakButton.hidden = !isSpeaking;
  }

  async function stopSpeaking(reason = 'user') {
    isSpeaking = false;
    renderSpeakControls();
    if (preview) return;
    try {
      await fetch('/api/gemini/speak/stop', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({reason}),
      });
    } catch { /* ignore network hiccup on stop */ }
  }

  async function speakText(text) {
    const content = String(text || '').trim();
    if (!content) return;
    if (preview) {
      isSpeaking = true;
      renderSpeakControls();
      notify('本地预览：已模拟开始朗读（真机自动调用音箱）');
      return;
    }
    try {
      const r = await fetch('/api/gemini/speak', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({text: content}),
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok || !data?.ok) {
        isSpeaking = false;
        renderSpeakControls();
        if (data?.error) notify(data.error);
        return;
      }
      isSpeaking = true;
      renderSpeakControls();
    } catch {
      isSpeaking = false;
      renderSpeakControls();
      notify('语音朗读服务暂不可用');
    }
  }

  autoSpeakButton.onclick = () => {
    autoSpeak = !autoSpeak;
    try { localStorage.setItem(AUTO_SPEAK_KEY, autoSpeak ? '1' : '0'); } catch { /* ignore */ }
    if (!autoSpeak && isSpeaking) stopSpeaking('muted');
    renderSpeakControls();
    notify(autoSpeak ? '已开启回答自动朗读' : '已切换为静音（点回复下方仍可手动朗读）');
  };
  stopSpeakButton.onclick = () => { stopSpeaking('button'); };
  if (!preview) {
    window.addEventListener('thinksmart:gemini-tts', ({detail}) => {
      if (!detail) return;
      isSpeaking = detail.state === 'speaking';
      renderSpeakControls();
    });
  }
  renderSpeakControls();
  const adapter = preview
    ? previewReply
    : (customBridge || createBackendAdapter(model => { modelLabel.textContent = model; }));
  let topics = preview ? previewTopics() : [{messages: []}];
  try {
    const saved = localStorage.getItem(storageKey);
    const history = saved === null ? [] : parseTopics(saved);
    if (history.length) topics = history;
  } catch {
    get('.gm-storage').textContent = '读不到本机会话记录。';
  }

  function save() {
    try {
      const history = historyTopics(topics);
      if (history.length) localStorage.setItem(storageKey, JSON.stringify(history));
      get('.gm-storage').textContent = '';
    } catch {
      get('.gm-storage').textContent = '本机存储不可用，刷新后将丢失本次更改。';
    }
  }

  let noticeTimer;
  function notify(message) {
    const notice = get('.gm-notice');
    clearTimeout(noticeTimer);
    notice.textContent = message;
    noticeTimer = setTimeout(() => { notice.textContent = ''; }, 3500);
  }

  function updateComposer() {
    const waiting = !!topics[0].pending;
    if (!topics[0].messages.length) {
      list.querySelectorAll('.gm-intro button').forEach(button => { button.hidden = !!input.value; });
    }
    submit.disabled = !waiting && !input.value.trim();
    submit.setAttribute('aria-label', waiting ? '停止生成' : '发送');
    submit.innerHTML = waiting ? stop : send;
    input.style.height = 'auto';
    input.style.height = input.scrollHeight + 'px';
  }

  function render() {
    const {messages, pending, error} = topics[0];
    list.replaceChildren();
    if (!messages.length) {
      list.innerHTML = `<div class="gm-intro">${star}<h2>今天想聊些什么？</h2>
        ${preview ? '<button>普通相机怎么拍星空？</button><button>为什么星星会眨眼？</button>' : ''}</div>`;
      list.querySelectorAll('button').forEach(button => button.onclick = () => {
        if (!input.value) ask(button.textContent);
      });
    }
    for (const {role, text} of messages) {
      const row = document.createElement('article');
      row.className = 'gm-' + role;
      if (role === 'user') {
        row.textContent = text;
      } else {
        row.innerHTML = star + '<div class="gm-md">' + markdown(text) + '<div class="gm-msg-actions"></div></div>';
        for (const block of row.querySelectorAll('pre > code')) {
          const bar = document.createElement('div');
          bar.className = 'gm-codebar';
          bar.innerHTML = `<span></span><button>${copy}复制代码</button>`;
          bar.firstChild.textContent = block.className.slice('language-'.length) || '代码';
          bar.lastChild.onclick = () => copyCode(block);
          block.before(bar);
        }
        const actions = row.querySelector('.gm-msg-actions');
        const replayBtn = document.createElement('button');
        replayBtn.type = 'button';
        replayBtn.className = 'gm-replay';
        replayBtn.innerHTML = `${speakerOn}<span>朗读这段回答</span>`;
        replayBtn.onclick = () => speakText(text);
        actions.append(replayBtn);
      }
      list.append(row);
    }
    if (messages.at(-1)?.role === 'user') {
      const status = document.createElement('div');
      status.className = 'gm-status';
      status.innerHTML = pending ? star + '正在思考…' : '<span></span><button>重新生成</button>';
      if (!pending) {
        status.firstChild.textContent = error || '上次对话已中断';
        status.lastChild.onclick = () => ask();
      }
      list.append(status);
    }
    updateComposer();
  }

  async function copyCode(block) {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(block.textContent);
      } else {
        const range = document.createRange();
        range.selectNodeContents(block);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        if (!document.execCommand('copy')) throw new Error('Cannot copy');
        selection.removeAllRanges();
      }
      notify('代码已复制');
    } catch {
      notify('无法访问剪贴板，请选中代码手动复制。');
    }
  }

  async function ask(prompt) {
    stopVoice();
    if (isSpeaking) stopSpeaking('new_question');
    const topic = topics[0];
    if (topic.pending) return;
    if (prompt) {
      topic.messages.push({role: 'user', text: prompt});
      input.value = '';
      topic.draft = '';
      save();
    }
    const controller = new AbortController();
    topic.pending = controller;
    render();
    stream.scrollTop = stream.scrollHeight;
    let replyText = '';
    try {
      replyText = await requestReply(adapter, topic.messages, controller, preview ? 30000 : 65000);
      topic.messages.push({role: 'assistant', text: replyText});
      save();
    } catch {
      topic.error = controller.signal.reason === 'timeout' ? '等待回复超时'
        : controller.signal.aborted ? '已停止生成' : '未收到回复，请检查连接';
    } finally {
      delete topic.pending;
      if (topics[0] === topic) {
        const atEnd = stream.scrollHeight - stream.scrollTop - stream.clientHeight < 64;
        render();
        if (atEnd) stream.scrollTop = list.lastElementChild.offsetTop - list.offsetTop;
        if (replyText && autoSpeak && !panel.hidden && !preview) {
          speakText(replyText);
        }
      }
    }
  }

  function select(topic) {
    stopVoice();
    if (isSpeaking) stopSpeaking('topic_change');
    notify('');
    topics[0].draft = input.value;
    topics = [topic, ...topics.filter(item => item !== topic)];
    input.value = topic.draft || '';
    closeOverlay();
    render();
    stream.scrollTop = 0;
    save();
  }

  let opener;
  function openOverlay(element, trigger) {
    opener = trigger;
    get('.gm-chat').inert = true;
    overlay.hidden = element.hidden = false;
    (element.querySelector('button') || element).focus();
  }
  function closeOverlay() {
    if (overlay.hidden) return;
    overlay.hidden = zoom.hidden = drawer.hidden = true;
    get('.gm-chat').inert = false;
    image.removeAttribute('src');
    menuButton.setAttribute('aria-expanded', 'false');
    opener.focus({preventScroll: true});
  }

  menuButton.onclick = () => {
    const buttons = topics.map((topic, i) => {
      const button = document.createElement('button');
      button.textContent = topic.messages[0]?.text || (i === 0 ? input.value : topic.draft) || '新建会话';
      button.setAttribute('aria-current', String(i === 0));
      button.onclick = () => select(topic);
      return button;
    });
    get('.gm-topics').replaceChildren(...buttons);
    menuButton.setAttribute('aria-expanded', 'true');
    openOverlay(drawer, menuButton);
  };
  panel.querySelectorAll('.gm-new').forEach(button => button.onclick = () => {
    const empty = topics.find((topic, i) => !topic.messages.length && !(i === 0 ? input.value : topic.draft));
    select(empty || {messages: []});
  });
  list.onclick = event => {
    const button = event.target.closest('.gm-photo');
    if (!button) return;
    image.alt = button.getAttribute('aria-label') || '加载图片中…';
    image.src = button.dataset.src || button.querySelector('img').src;
    openOverlay(zoom, button);
  };
  image.onerror = () => { image.alt = '图片加载失败，请检查连接。'; };
  zoom.onclick = get('.gm-drawer header button').onclick = closeOverlay;
  overlay.onclick = event => { if (event.target === overlay) closeOverlay(); };
  panel.addEventListener('keydown', event => { if (event.key === 'Escape') closeOverlay(); });

  let recognition;
  let hwListening = false;
  function setMicActive(active, label) {
    voice.setAttribute('aria-pressed', String(active));
    voice.setAttribute('aria-label', active ? '停止语音输入' : '语音输入');
    input.placeholder = active ? (label || '正在聆听，说完自动发送…') : '直接说或点麦克风（也可唤醒小麦小麦）';
  }
  function stopVoice(abort = true) {
    if (hwListening) {
      hwListening = false;
      setMicActive(false);
      if (abort && !preview) fetch('/api/abort', {method: 'POST'}).catch(() => {});
    }
    if (!recognition) return;
    const previous = recognition;
    recognition = null;
    if (abort) previous.abort();
    setMicActive(false);
  }
  if (!preview) {
    setMicActive(false);
    window.addEventListener('thinksmart:client-state', ({detail}) => {
      if (panel.hidden || !detail) return;
      if (detail.state === 'listening' || detail.uploading) {
        hwListening = true;
        setMicActive(true, detail.recognising ? '正在识别你说的话…' : '正在聆听，说完自动发送…');
      } else if (detail.recognising) {
        setMicActive(true, '正在识别你说的话…');
      } else if (hwListening) {
        hwListening = false;
        setMicActive(false);
      }
    });
    window.addEventListener('thinksmart:gemini-voice', ({detail}) => {
      const spoken = String(detail?.text || '').trim();
      if (!spoken || panel.hidden) return;
      hwListening = false;
      setMicActive(false);
      const compact = spoken.replace(/[。！？!?，,、\s]+/g, '');
      if (STOP_SPEAK_RE.test(compact)) {
        stopSpeaking('voice_stop');
        notify('已停止朗读');
        return;
      }
      if (!topics[0].pending) ask(spoken);
      else notify('上一条还在回复中，请稍候再说');
    });
  }
  voice.onclick = async () => {
    if (isSpeaking) stopSpeaking('mic_tap');
    if (!preview) {
      if (hwListening) return stopVoice(true);
      if (topics[0].pending) {
        topics[0].pending.abort('cancel');
      }
      try {
        hwListening = true;
        setMicActive(true, '正在打开麦克风…');
        const r = await fetch('/api/wake', {method: 'POST'});
        if (!r.ok) {
          hwListening = false;
          setMicActive(false);
          notify('没能打开麦克风，请再试一次。');
        }
      } catch {
        hwListening = false;
        setMicActive(false);
        notify('连不上平板语音服务，请稍后重试。');
      }
      return;
    }
    if (recognition) return stopVoice();
    const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Speech) return notify('本地预览模式不支持浏览器语音识别，请直接输入测试。');
    try {
      const current = recognition = new Speech();
      current.lang = 'zh-CN';
      current.onresult = event => {
        if (current !== recognition) return;
        input.value += event.results[0][0].transcript;
        updateComposer();
      };
      current.onerror = () => {
        if (current !== recognition) return;
        stopVoice(false);
        notify('未能识别语音，请检查麦克风权限或用键盘输入。');
      };
      current.onend = () => { if (current === recognition) stopVoice(false); };
      current.start();
      setMicActive(true, '正在聆听…');
    } catch {
      stopVoice(false);
      notify('无法启用麦克风，请用键盘输入。');
    }
  };
  input.oninput = updateComposer;
  input.onkeydown = event => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
      event.preventDefault();
      if (!topics[0].pending && input.value.trim()) ask(input.value.trim());
    }
  };
  get('.gm-composer').onsubmit = event => {
    event.preventDefault();
    if (topics[0].pending) topics[0].pending.abort('cancel');
    else if (input.value.trim()) ask(input.value.trim());
  };
  window.addEventListener('thinksmart:modechange', () => {
    if (panel.hidden) {
      stopVoice();
      if (isSpeaking) stopSpeaking('mode_switch');
      closeOverlay();
    } else updateComposer();
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      stopVoice();
      if (isSpeaking) stopSpeaking('hidden');
    }
  });
  render();
}
