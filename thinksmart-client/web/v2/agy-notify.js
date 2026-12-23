// Minimal high-contrast Antigravity completion alert overlay controller (1280x800, Adreno 506 friendly).
(() => {
  let agyTimer = null;

  function byId(id) {
    return typeof document !== 'undefined' ? document.getElementById(id) : null;
  }

  function pickStr(a, b) {
    return a ? a : b;
  }

  function setText(id, val) {
    const el = byId(id);
    if (el) el.textContent = val;
  }

  function hideAgyNotify() {
    clearTimeout(agyTimer);
    agyTimer = null;
    const card = byId('agyNotifyCard');
    if (card) {
      card.hidden = true;
      card.classList.remove('on', 'is-pulsing');
    }
  }

  const FIXED_TITLE = '桌面反重力任务完成';
  const FIXED_TEXT = '请查看桌面';
  const FIXED_TOAST = '桌面反重力任务完成，请查看桌面';

  function showAgyNotifyCard(n) {
    const card = byId('agyNotifyCard');
    if (!card) return;
    setText('agyNotifyTitle', FIXED_TITLE);
    setText('agyNotifyText', FIXED_TEXT);
    card.hidden = false;
    card.classList.add('on', 'is-pulsing');
    clearTimeout(agyTimer);
    const ms = Math.max(5000, Number(pickStr(n.ttl_ms, 40000)));
    agyTimer = setTimeout(hideAgyNotify, ms);
  }

  function showAgyToast() {
    if (typeof window.toast === 'function') window.toast(FIXED_TOAST);
  }

  function handleAgyNotify(raw) {
    const n = pickStr(raw, {});
    if (n.mode === 'toast') return showAgyToast(n);
    showAgyNotifyCard(n);
  }

  function bindCloseBtn() {
    const btn = byId('agyNotifyClose');
    if (!btn) return;
    btn.addEventListener('pointerdown', e => { e.preventDefault(); hideAgyNotify(); });
    btn.addEventListener('click', hideAgyNotify);
  }

  function ensureEventBus() {
    if (typeof window === 'undefined') return null;
    if (!window.thinksmartEvents) {
      const pending = [];
      window.thinksmartEvents = {
        _pending: pending,
        on(type, fn) {
          pending.push([type, fn]);
          return () => {
            const idx = pending.findIndex(item => item[0] === type && item[1] === fn);
            if (idx >= 0) pending.splice(idx, 1);
          };
        },
        emit(type, data) {
          for (const [t, fn] of pending.slice()) {
            if (t === type) fn(data);
          }
        },
      };
    }
    return window.thinksmartEvents;
  }

  function bindEvents() {
    const bus = ensureEventBus();
    if (bus && typeof bus.on === 'function') {
      bus.on('antigravity_notify', handleAgyNotify);
    }
  }

  bindCloseBtn();
  bindEvents();
  if (typeof window !== 'undefined') {
    window.AgyNotify = { show: showAgyNotifyCard, hide: hideAgyNotify, handle: handleAgyNotify };
  }
})();
