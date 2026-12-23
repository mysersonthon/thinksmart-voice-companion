// M2-1: Floating subtitle controller with active-turn tracking and smooth post-speech fade-out.
(() => {
  const FADE_DELAY_MS = 4500;
  const HIDE_AFTER_FADE_MS = 900;
  const elDock = document.getElementById('subtitleDock');
  const elUser = document.getElementById('subUser');
  const elBot = document.getElementById('subBot');
  if (!elDock || !elUser || !elBot) return;

  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const st = {
    active: false, visible: false, tailId: null, lastState: 'idle',
    fadeTimer: null, hideTimer: null, userKey: '', botKey: '',
  };

  function setClass(el, cls, on) {
    if (!el || !el.classList) return;
    if (el.classList.contains(cls) !== Boolean(on)) el.classList.toggle(cls, Boolean(on));
  }

  function clearTimers() {
    clearTimeout(st.fadeTimer);
    clearTimeout(st.hideTimer);
    st.fadeTimer = st.hideTimer = null;
  }

  function lastMsgId(ui) {
    const msgs = (ui.thread && ui.thread.messages) || [];
    return msgs.length ? msgs[msgs.length - 1].id : null;
  }

  function hideNow(ui) {
    clearTimers();
    st.active = st.visible = false;
    if (ui) st.tailId = lastMsgId(ui);
    if (st.userKey) {
      st.userKey = '';
      elUser.textContent = '';
    }
    if (st.botKey) {
      st.botKey = '';
      elBot.textContent = '';
    }
    setClass(elDock, 'on', false);
    setClass(elDock, 'fading', false);
    setClass(document.body, 'has-subtitle', false);
  }

  function scheduleFade(ui) {
    if (!st.visible || st.fadeTimer) return;
    st.fadeTimer = setTimeout(() => {
      st.fadeTimer = null;
      if (st.lastState !== 'idle') return;
      setClass(elDock, 'fading', true);
      setClass(elDock, 'on', false);
      st.hideTimer = setTimeout(() => hideNow(ui), HIDE_AFTER_FADE_MS);
    }, FADE_DELAY_MS);
  }

  function showDock() {
    clearTimers();
    st.visible = true;
    setClass(elDock, 'fading', false);
    setClass(elDock, 'on', true);
    setClass(document.body, 'has-subtitle', true);
  }

  function latestTurn(messages) {
    let slice = messages;
    if (st.tailId !== null) {
      const idx = messages.findIndex(m => m.id === st.tailId);
      slice = idx >= 0 ? messages.slice(idx + 1) : messages;
    }
    let user = null, bot = null;
    for (let i = slice.length - 1; i >= 0; i--) {
      if (!bot && slice[i].role === 'bot') bot = slice[i];
      if (slice[i].role === 'user') { user = slice[i]; break; }
    }
    return { user, bot };
  }

  function renderUserLine(user) {
    if (user && user.text) {
      const key = `text:${user.text}`;
      if (st.userKey !== key) {
        st.userKey = key;
        elUser.textContent = `你：${user.text}`;
      }
      return true;
    }
    if (st.userKey) {
      st.userKey = '';
      elUser.textContent = '';
    }
    return false;
  }

  function renderBotLine(bot) {
    if (bot && bot.text) {
      const key = `text:${bot.text}|${bot.interrupted ? 1 : 0}`;
      if (st.botKey !== key) {
        st.botKey = key;
        elBot.innerHTML = esc(bot.text) + (bot.interrupted ? '<span class="cut">已打断</span>' : '');
        elBot.scrollTop = elBot.scrollHeight;
      }
      return true;
    }
    if (st.botKey) {
      st.botKey = '';
      elBot.textContent = '';
    }
    return false;
  }

  function sync(ui, state, opts = {}) {
    const prev = st.lastState;
    st.lastState = state;
    if (opts.snapshot && state === 'idle') {
      hideNow(ui);
      return;
    }
    if (state === 'listening' && prev === 'speaking') {
      st.tailId = lastMsgId(ui);
    }
    const live = state === 'listening' || state === 'thinking' || state === 'speaking' || !!ui.status.recognising;
    if (live) st.active = true;
    if (!st.active && !st.visible) {
      if (state === 'idle') st.tailId = lastMsgId(ui);
      return;
    }
    if (state === 'idle' && !live && !st.visible) {
      st.active = false;
      st.tailId = lastMsgId(ui);
      return;
    }
    const { user, bot } = latestTurn((ui.thread && ui.thread.messages) || []);
    const hasUser = renderUserLine(user);
    const hasBot = renderBotLine(bot);
    if (live && (hasUser || hasBot)) {
      showDock();
    } else if (live && !hasUser && !hasBot && st.visible) {
      hideNow(ui);
      st.active = true;
    } else if (state === 'idle' && st.visible) {
      if (!hasUser && !hasBot) hideNow(ui);
      else scheduleFade(ui);
    }
  }

  function level(v, p) {
    elUser.querySelectorAll('.wave b').forEach((b, i) => {
      b.style.transform = `scaleY(${(.22 + v * (.5 + .5 * Math.sin(p * 3 + i * 1.3))).toFixed(3)})`;
    });
  }

  window.PetSubtitle = { sync, level, hideNow };
})();
