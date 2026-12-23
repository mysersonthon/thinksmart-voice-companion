// pi-shell owns its own sessions and all task execution. This panel only selects a web page.
(() => {
  'use strict';
  const panel = document.getElementById('mode-agy');
  if (!panel || window.self !== window.top) return;

  const icon = path => `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8"><path d="${path}"/></svg>`;
  const mic = icon('M9 6a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0zM5 11v1a7 7 0 0 0 14 0v-1M12 19v3');
  const reload = icon('M20 10a8.4 8.4 0 1 0-1 7M20 4v6h-6');
  const connect = icon('M4 12h16m-6-6 6 6-6 6');
  const root = document.createElement('div');
  root.className = 'pi-workspace';
  root.innerHTML = `
    <div class="pi-bar">
      <div class="pi-targets" role="group" aria-label="目标电脑">
        <button data-target="laptop">${icon('M4 16V6q0-1 1-1h14q1 0 1 1v10M2 17h20l-1 2H3z')}华为笔记本</button>
        <button data-target="desktop">${icon('M4 4h16q2 0 2 2v9q0 2-2 2H4q-2 0-2-2V6q0-2 2-2zM12 17v4M8 21h8')}家里台式机</button>
      </div>
      <small class="pi-help" hidden>网页显示异常时，请检查嵌入权限后重连。</small>
      <div class="pi-tools">
        <button class="pi-dictate" aria-controls="pi-draft" aria-expanded="false">${mic}语音输入</button>
        <button class="pi-retry" hidden>${reload}重新连接</button>
        <button class="pi-edit" aria-label="更改地址" title="更改地址">${icon('M9 15l6-6M10 7l2-2a5 5 0 0 1 7 7l-2 2M14 17l-2 2a5 5 0 0 1-7-7l2-2')}</button>
      </div>
    </div>
    <small role="status" class="pi-storage" hidden>浏览器限制了本机存储，地址变更仅在当前页面有效。</small>
    <div class="pi-stage">
      <div class="pi-placeholder">
        <form novalidate>
          <svg class="pi-art" viewBox="0 0 220 128" fill="none" aria-hidden="true">
            <ellipse cx="110" cy="65" rx="102" ry="32" transform="rotate(-19 110 65)" stroke="currentColor" opacity=".32"/>
            <circle cx="39" cy="110" r="4" fill="currentColor"/>
            <circle cx="159" cy="20" r="3" fill="currentColor"/>
            <path d="M62 97V45q0-8 8-8h80q8 0 8 8v52M52 97h116l-4 6q-2 3-7 3H63q-5 0-7-3z"
              fill="var(--bg1)" stroke="currentColor" stroke-width="3" stroke-linejoin="round"/>
            <path d="M90 55l13 12-13 12m21 0h18" stroke="currentColor" stroke-width="4" stroke-linejoin="round" stroke-linecap="round"/>
          </svg>
          <div role="status"><h2></h2><p></p></div>
          <div class="pi-fields">
            <input aria-label="pi-shell 网页地址" type="url" placeholder="pi-shell 网页地址" autocomplete="off" spellcheck="false">
            <button type="submit"></button>
          </div>
          <small role="alert"></small>
          <button class="pi-clear" type="button">清除这台电脑的地址</button>
        </form>
      </div>
    </div>
    <div id="pi-draft" hidden>
      <textarea rows="2" aria-label="任务草稿" placeholder="点语音输入或直接喊小麦小麦，停顿 4 秒或说「说完了直接发送」自动发出"></textarea>
      <button class="pi-mic">${mic}<span>继续口述</span></button>
      <button class="pi-send-now">立即发送</button>
      <button class="pi-copy">复制</button>
      <button class="pi-close" aria-label="取消口述">${icon('M6 6l12 12M18 6 6 18')}</button>
      <small role="status"></small>
    </div>`;
  panel.replaceChildren(root);

  const find = selector => root.querySelector(selector);
  const targets = [...root.querySelectorAll('[data-target]')];
  const input = find('input');
  const submit = find('[type=submit]');
  const notice = find('form small');
  const draft = find('#pi-draft');
  const task = find('textarea');
  const hint = find('#pi-draft small');
  const addresses = new Map();
  const addressEdits = new Map();
  const drafts = new Map();
  let target = targets[0];
  let pending, frame, speech, speechTimeout;

  function address(value) {
    const raw = value.trim();
    if (!/^https?:\/\//i.test(raw)) return null;
    let url;
    try { url = new URL(raw); } catch { return null; }
    if (url.username || url.password || url.search || url.hash) return null;
    if (location.protocol === 'https:' && url.protocol === 'http:') return null;
    const entry = path => path.replace(/\/index\.html$/, '/');
    if (url.origin === location.origin && entry(url.pathname) === entry(location.pathname)) return null;
    return url.href;
  }

  const injectedDefaults = (typeof window !== 'undefined' && window.__PI_SHELL_DEFAULTS__) || {};
  const storageKey = button => 'thinksmart.pi-shell.' + button.dataset.target;
  for (const button of targets) {
    try {
      const saved = address(localStorage.getItem(storageKey(button)) || '');
      if (saved) addresses.set(button, saved);
    } catch { /* Storage blocked. Keep the settings in this tab. */ }
    if (!addresses.has(button)) {
      const seed = address(String(injectedDefaults[button.dataset.target] || ''));
      if (seed) addresses.set(button, seed);
    }
    button.onclick = () => {
      if (button === target) return;
      closeDraft();
      target = button;
      openTarget();
    };
  }

  function save(url) {
    addressEdits.delete(target);
    if (url) addresses.set(target, url);
    else addresses.delete(target);
    try {
      if (url) localStorage.setItem(storageKey(target), url);
      else localStorage.removeItem(storageKey(target));
    } catch {
      find('.pi-storage').hidden = false;
    }
  }

  function cancelConnection() {
    pending?.abort();
    pending = null;
    frame?.remove();
    frame = null;
  }

  function show(state) {
    const name = target.textContent.trim();
    const saved = addresses.get(target);
    const [title, subtitle] = {
      setup: [`连接${name}`, '在电脑上启动 pi-shell，然后输入它的网页地址。'],
      offline: [`暂时无法连接${name}`, '请检查电脑的网络和 pi-shell 服务，或更改下方地址。'],
      loading: [`正在连接${name}…`, '正在打开 pi-shell 网页。'],
      page: ['', '']
    }[state];
    for (const button of targets) button.setAttribute('aria-pressed', String(button === target));
    find('.pi-placeholder').hidden = state === 'page';
    find('.pi-help').hidden = true;
    find('.pi-retry').hidden = true;
    find('.pi-edit').hidden = state !== 'page' && state !== 'loading';
    find('.pi-fields').hidden = notice.hidden = state === 'loading';
    find('.pi-clear').hidden = !saved || state === 'loading';
    find('h2').textContent = title;
    find('p').textContent = subtitle;
    input.value = addressEdits.get(target) ?? saved ?? '';
    input.removeAttribute('aria-invalid');
    submit.innerHTML = state === 'offline' ? reload + '重新连接' : '连接' + connect;
    notice.textContent = '地址仅保存在本机，请勿包含账号或密钥。';
  }

  async function openTarget() {
    cancelConnection();
    const url = addresses.get(target);
    if (!url || addressEdits.has(target)) return show('setup');
    show('loading');
    const attempt = pending = new AbortController();
    const failed = () => {
      if (pending !== attempt) return;
      cancelConnection();
      show('offline');
    };
    const timer = setTimeout(failed, 10000);
    attempt.signal.onabort = () => clearTimeout(timer);
    // An iframe fires "load" even for connection failures. Probe only the configured
    // web address. An opaque response proves reachability, not login or frame permission.
    try {
      const response = await fetch(url, {
        method: 'HEAD', mode: 'no-cors', credentials: 'omit', cache: 'no-store',
        referrerPolicy: 'no-referrer', signal: attempt.signal
      });
      if (response.type !== 'opaque' && !response.ok && ![401, 403, 405, 501].includes(response.status)) {
        return failed();
      }
    } catch { return failed(); }
    if (pending !== attempt) return;
    frame = document.createElement('iframe');
    frame.hidden = true;
    frame.title = target.textContent.trim() + ' · pi-shell';
    frame.referrerPolicy = 'no-referrer';
    frame.sandbox = 'allow-forms allow-scripts allow-same-origin allow-downloads';
    frame.onload = () => {
      if (pending !== attempt) return;
      clearTimeout(timer);
      pending = null;
      frame.hidden = false;
      show('page');
    };
    frame.onerror = failed;
    frame.src = url;
    find('.pi-stage').append(frame);
  }

  // Unsubmitted addresses stay in this tab and never trigger a network request.
  input.oninput = () => addressEdits.set(target, input.value);
  find('form').onsubmit = event => {
    event.preventDefault();
    const url = address(input.value);
    if (!url) {
      input.setAttribute('aria-invalid', 'true');
      notice.textContent = location.protocol === 'https:'
        ? '请输入完整的 HTTPS 网页地址，不含账号、参数或片段。'
        : '请输入完整的 HTTP 或 HTTPS 网页地址，不含账号、参数或片段。';
      input.focus();
      return;
    }
    save(url);
    openTarget();
  };
  find('.pi-clear').onclick = () => { save(null); openTarget(); };
  find('.pi-edit').onclick = () => {
    cancelConnection();
    show('setup');
    find('p').textContent = '如果页面没有显示，请检查网页地址和 pi-shell 的嵌入权限。';
    input.focus();
  };
  find('.pi-retry').onclick = openTarget;
  window.addEventListener('offline', () => {
    if (!frame && !pending) return;
    cancelConnection();
    show('offline');
  });

  // Continuous long-task voice dictation -> direct auto-submit to embedded pi-shell via postMessage.
  const AUTO_SEND_MS = 4000;
  const SEND_ACK_TIMEOUT_MS = 1500;
  const CANCEL_CMD_RE = /^(取消|算了|别发了|不要发了|清空|重新说)$/;
  const SEND_ONLY_RE = /^(我的话说完了|我说完了|说完了|直接发送|发送吧|发送|发吧|好了|就这些|开始执行|提交)$/;
  const SEND_SUFFIX_RE = /[，,。！？!?\s]*(?:我的话说完了|我说完了|说完了)?[，,\s]*(?:直接发送|发送吧|发送|发吧|开始执行|提交|好了|就这些)[。！!？?\s]*$/;
  const TRAILING_PUNCT_RE = /[，。！？；：、,.!?;:…]$/;

  function joinDraftText(prev, next) {
    const a = String(prev || '').trim();
    const b = String(next || '').trim();
    if (!a) return b;
    if (!b) return a;
    return TRAILING_PUNCT_RE.test(a) ? (a + b) : (a + '，' + b);
  }

  function classifyDictationUtterance(rawText) {
    const text = String(rawText || '').trim();
    if (!text) return { action: 'ignore', text: '' };
    const compact = text.replace(/[，,。！？!?\s]+/g, '');
    if (CANCEL_CMD_RE.test(compact)) return { action: 'cancel', text: '' };
    if (SEND_ONLY_RE.test(compact)) return { action: 'send', text: '' };
    if (SEND_SUFFIX_RE.test(text)) {
      const stripped = text.replace(SEND_SUFFIX_RE, '').trim();
      return { action: 'send', text: stripped };
    }
    return { action: 'append', text };
  }

  let hwListening = false;
  let autoSendTimer = null;
  let autoSendTickTimer = null;
  let autoSendDeadline = 0;
  let sendSeq = 0;
  let pendingAck = null;
  let sendingNow = false;

  function clearAutoSendTimer() {
    if (autoSendTimer) { clearTimeout(autoSendTimer); autoSendTimer = null; }
    if (autoSendTickTimer) { clearInterval(autoSendTickTimer); autoSendTickTimer = null; }
    autoSendDeadline = 0;
  }

  function clearPendingAck() {
    if (pendingAck?.timer) clearTimeout(pendingAck.timer);
    pendingAck = null;
  }

  function stopSpeech({ abortHw = true } = {}) {
    clearTimeout(speechTimeout);
    clearAutoSendTimer();
    if (hwListening) {
      hwListening = false;
      if (abortHw) fetch('/api/abort', {method: 'POST'}).catch(() => {});
    }
    const current = speech;
    speech = null;
    current?.abort();
    find('.pi-mic span').textContent = '继续口述';
  }

  function closeDraft({ keepDraft = true, abortHw = true } = {}) {
    clearAutoSendTimer();
    if (draft.hidden) return;
    stopSpeech({ abortHw });
    if (keepDraft) drafts.set(target, task.value);
    else { task.value = ''; drafts.delete(target); }
    draft.hidden = true;
    find('.pi-dictate').setAttribute('aria-expanded', 'false');
  }

  function updateCountdownHint() {
    if (!autoSendDeadline) return;
    const left = Math.max(1, Math.ceil((autoSendDeadline - Date.now()) / 1000));
    hint.textContent = `停顿 ${left} 秒后自动发给 pi-shell（继续说会延长，或说「说完了直接发送」）`;
  }

  function scheduleAutoSend(owner) {
    clearAutoSendTimer();
    if (!task.value.trim() || sendingNow || panel.hidden) return;
    autoSendDeadline = Date.now() + AUTO_SEND_MS;
    updateCountdownHint();
    autoSendTimer = setTimeout(() => {
      clearAutoSendTimer();
      if (owner === target && !panel.hidden && task.value.trim()) {
        void submitDraftToPiShell('auto_silence');
      }
    }, AUTO_SEND_MS);
    if (typeof setInterval === 'function') {
      autoSendTickTimer = setInterval(updateCountdownHint, 500);
    }
  }

  function reopenHwMic() {
    if (panel.hidden || sendingNow) return;
    hwListening = true;
    find('.pi-mic span').textContent = '结束口述';
    fetch('/api/wake', {method: 'POST'}).then(r => {
      if (!r.ok && hwListening) {
        hwListening = false;
        find('.pi-mic span').textContent = '继续口述';
      }
    }).catch(() => {
      if (hwListening) {
        hwListening = false;
        find('.pi-mic span').textContent = '继续口述';
      }
    });
  }

  async function copyDraftText(owner, fallbackMsg) {
    if (!task.value.trim()) {
      task.focus();
      return;
    }
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(task.value);
      } else {
        // Some tablets serve the UI over LAN HTTP without the async Clipboard API.
        task.select();
        if (!document.execCommand('copy')) throw new Error('Copy unavailable');
      }
      if (owner === target) {
        hint.textContent = fallbackMsg || '已复制，请在 pi-shell 中粘贴并发送。';
      }
    } catch {
      if (owner !== target || draft.hidden) return;
      task.select();
      hint.textContent = fallbackMsg ? `${fallbackMsg}（请手动复制）` : '浏览器无法自动复制，请手动复制所选内容。';
    }
  }

  function submitDraftToPiShell(reason = 'manual') {
    const owner = target;
    const text = task.value.trim();
    if (!text) return Promise.resolve(false);
    stopSpeech({ abortHw: true });
    if (!frame || !frame.contentWindow || !frame.src) {
      return copyDraftText(owner, 'pi-shell 尚未连接，已自动复制文字');
    }
    let targetOrigin = '';
    try { targetOrigin = new URL(frame.src).origin; } catch { targetOrigin = ''; }
    if (!targetOrigin || targetOrigin === 'null') {
      return copyDraftText(owner, '无法确认目标窗口地址，已自动复制文字');
    }
    clearPendingAck();
    sendingNow = true;
    const requestId = `ts-${++sendSeq}-${Date.now()}`;
    hint.textContent = '正在直接发给 pi-shell…';
    return new Promise(resolve => {
      const timer = setTimeout(() => {
        if (pendingAck?.requestId !== requestId) return;
        pendingAck = null;
        sendingNow = false;
        void copyDraftText(owner, '该电脑 pi-shell 尚未支持直发，已自动复制文字');
        resolve(false);
      }, SEND_ACK_TIMEOUT_MS);
      pendingAck = { requestId, owner, targetOrigin, timer, reason, resolve };
      try {
        frame.contentWindow.postMessage({ type: 'pi-shell:submit-prompt', requestId, text }, targetOrigin);
      } catch {
        clearPendingAck();
        sendingNow = false;
        void copyDraftText(owner, '直发受阻，已自动复制文字');
        resolve(false);
      }
    });
  }

  window.addEventListener('message', ev => {
    if (!pendingAck || !frame || ev.source !== frame.contentWindow) return;
    if (ev.origin !== pendingAck.targetOrigin) return;
    const data = ev.data;
    if (!data || data.type !== 'pi-shell:submit-ack' || data.requestId !== pendingAck.requestId) return;
    const { owner, resolve } = pendingAck;
    clearPendingAck();
    sendingNow = false;
    if (data.ok) {
      if (owner === target) {
        closeDraft({ keepDraft: false, abortHw: false });
        if (typeof window.toast === 'function') window.toast('已直接发送给 pi-shell');
      }
      resolve(true);
    } else {
      hint.textContent = data.error ? `发送失败：${data.error}` : '发送失败，内容已保留在草稿框';
      resolve(false);
    }
  });

  function applySpokenTask(text) {
    const decision = classifyDictationUtterance(text);
    if (decision.action === 'ignore') return;
    hwListening = false;
    find('.pi-mic span').textContent = '继续口述';

    if (decision.action === 'cancel') {
      closeDraft({ keepDraft: false, abortHw: true });
      if (typeof window.toast === 'function') window.toast('已取消口述');
      return;
    }

    if (draft.hidden) {
      draft.hidden = false;
      find('.pi-dictate').setAttribute('aria-expanded', 'true');
      task.value = drafts.get(target) || '';
    }
    if (decision.text) {
      task.value = joinDraftText(task.value, decision.text);
      drafts.set(target, task.value);
    }
    if (decision.action === 'send') {
      void submitDraftToPiShell('voice_command');
      return;
    }
    // More sentences may follow: keep listening and auto-send after 4s of silence.
    scheduleAutoSend(target);
    reopenHwMic();
  }

  window.addEventListener('thinksmart:agy-voice', ({detail}) => {
    if (!panel.hidden && detail?.text) applySpokenTask(detail.text);
  });
  window.addEventListener('thinksmart:mic-activity', () => {
    if (!panel.hidden && !draft.hidden && autoSendDeadline && task.value.trim()) {
      scheduleAutoSend(target);
    }
  });
  window.addEventListener('thinksmart:client-state', ({detail}) => {
    if (panel.hidden || !detail) return;
    if (detail.state === 'listening' || detail.uploading) {
      hwListening = true;
      find('.pi-mic span').textContent = '结束口述';
      if (detail.recognising) {
        clearAutoSendTimer();
        hint.textContent = '正在识别你说的话…';
      } else if (!autoSendDeadline) {
        hint.textContent = '正在听，说完停顿 4 秒或说「说完了直接发送」…';
      }
    } else if (detail.recognising) {
      clearAutoSendTimer();
      hint.textContent = '正在识别你说的话…';
    } else if (hwListening) {
      hwListening = false;
      find('.pi-mic span').textContent = '继续口述';
    }
  });

  function dictate() {
    if (speech) {
      speech.stop();
      return;
    }
    if (hwListening) {
      stopSpeech();
      hint.textContent = '已停止口述。';
      return;
    }
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Recognition) {
      hwListening = true;
      hint.textContent = '正在打开平板麦克风，请说出任务要求…';
      find('.pi-mic span').textContent = '结束口述';
      fetch('/api/wake', {method: 'POST'}).then(r => {
        if (!r.ok && hwListening) {
          hwListening = false;
          find('.pi-mic span').textContent = '开始口述';
          hint.textContent = '没能打开麦克风，请再试一次。';
        }
      }).catch(() => {
        if (hwListening) {
          hwListening = false;
          find('.pi-mic span').textContent = '开始口述';
          hint.textContent = '连不上平板语音服务，请稍后重试。';
        }
      });
      return;
    }
    try {
      const current = speech = new Recognition();
      current.lang = 'zh-CN';
      current.onresult = event => {
        if (current !== speech) return;
        task.value += event.results[event.resultIndex][0].transcript;
        hint.textContent = '核对草稿后，复制到 pi-shell 发送。';
        stopSpeech();
      };
      current.onerror = () => {
        if (current !== speech) return;
        hint.textContent = '无法识别语音，请检查麦克风权限或直接输入。';
        stopSpeech();
      };
      current.onend = () => {
        if (current !== speech) return;
        hint.textContent = '没有听清，请重新口述或直接输入。';
        stopSpeech();
      };
      current.start();
      hint.textContent = '正在听，请说出任务要求…';
      find('.pi-mic span').textContent = '结束口述';
      speechTimeout = setTimeout(current.onend, 30000);
    } catch { stopSpeech(); }
  }

  find('.pi-dictate').onclick = () => {
    if (!draft.hidden) return closeDraft();
    draft.hidden = false;
    find('.pi-dictate').setAttribute('aria-expanded', 'true');
    task.value = drafts.get(target) || '';
    dictate();
  };
  find('.pi-close').onclick = () => closeDraft({ keepDraft: false, abortHw: true });
  find('.pi-mic').onclick = dictate;
  find('.pi-send-now').onclick = () => { void submitDraftToPiShell('button'); };
  find('.pi-copy').onclick = () => { void copyDraftText(target); };

  function deactivate() {
    closeDraft();
    if (pending) cancelConnection();
  }
  window.addEventListener('thinksmart:modechange', ({detail}) => {
    if (detail.mode !== 'agy') deactivate();
    else if (!frame && !pending) openTarget();
  });
  window.addEventListener('pagehide', deactivate);
  window.addEventListener('pageshow', event => {
    if (event.persisted && !panel.hidden && !frame) openTarget();
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) closeDraft();
  });
  if (!panel.hidden) openTarget();
})();
