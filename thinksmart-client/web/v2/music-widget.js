// Compact music playback control bar (#musicBar) matching air-widget.js UMD pattern.
// Subscribes explicitly via window.thinksmartEvents (never patches window.EventSource).
(() => {
  const PLAY_SVG = '<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8 5.5v13l11-6.5z"/></svg>';
  const PAUSE_SVG = '<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="6" y="5" width="4" height="14" rx="1.2"/><rect x="14" y="5" width="4" height="14" rx="1.2"/></svg>';

  function normalizeMusic(raw) {
    if (!raw || typeof raw !== 'object') {
      return {
        state: 'stopped',
        title: '',
        artist: '',
        album: '',
        position: 0,
        index: -1,
        total: 0,
        can_prev: false,
        can_next: false,
      };
    }
    const s = String(raw.state || 'stopped').toLowerCase();
    const state = s === 'playing' || s === 'paused' || s === 'idle' || s === 'stopped' ? s : 'stopped';
    return {
      state,
      title: String(raw.title || ''),
      artist: String(raw.artist || ''),
      album: String(raw.album || ''),
      position: Math.max(0, Number(raw.position) || 0),
      index: Number.isFinite(Number(raw.index)) ? Number(raw.index) : -1,
      total: Math.max(0, Number(raw.total) || 0),
      can_prev: Boolean(raw.can_prev),
      can_next: Boolean(raw.can_next),
    };
  }

  function isBarVisible(music) {
    return Boolean(music && (music.state === 'playing' || music.state === 'paused') && music.title);
  }

  function formatTrackSub(music) {
    if (!music) return '';
    const status = music.state === 'paused' ? '已暂停' : '正在播放';
    return music.artist ? `${music.artist} · ${status}` : status;
  }

  function createMusicWidget(doc, options = {}) {
    const el = id => (doc && typeof doc.getElementById === 'function' ? doc.getElementById(id) : null);
    const postJsonFn = options.postJson || (() => Promise.resolve({ ok: false }));
    const toastFn = options.toast || (() => {});
    const events = options.events || null;

    let current = normalizeMusic(null);
    let busy = false;
    let unsubscribe = null;

    function setAttr(node, name, val) {
      if (!node) return;
      if (node.dataset && name.startsWith('data-')) {
        node.dataset[name.slice(5)] = val;
      }
      if (typeof node.setAttribute === 'function') node.setAttribute(name, val);
    }

    function render(music) {
      const bar = el('musicBar');
      if (!bar) return;
      const visible = isBarVisible(music);
      bar.hidden = !visible;
      setAttr(bar, 'data-state', music.state);
      if (doc && doc.body && doc.body.classList && typeof doc.body.classList.toggle === 'function') {
        doc.body.classList.toggle('has-music', visible);
      }
      if (!visible) return;

      const titleEl = el('musicTitle');
      if (titleEl) titleEl.textContent = music.title || '正在播放';

      const subEl = el('musicSub');
      if (subEl) subEl.textContent = formatTrackSub(music);

      const toggleBtn = el('musicToggleBtn');
      if (toggleBtn) {
        const paused = music.state === 'paused';
        toggleBtn.innerHTML = paused ? PLAY_SVG : PAUSE_SVG;
        setAttr(toggleBtn, 'aria-label', paused ? '继续播放' : '暂停播放');
        setAttr(toggleBtn, 'title', paused ? '继续播放' : '暂停播放');
      }

      const prevBtn = el('musicPrevBtn');
      if (prevBtn) prevBtn.disabled = !music.can_prev;

      const nextBtn = el('musicNextBtn');
      if (nextBtn) nextBtn.disabled = !music.can_next;
    }

    function sync(raw) {
      current = normalizeMusic(raw);
      render(current);
      return current;
    }

    async function sendAction(action) {
      if (busy) return { ok: false, skipped: true };
      busy = true;
      try {
        const res = await postJsonFn('/api/music/control', { action });
        if (res && res.music) sync(res.music);
        else if (res && res.ok === false) toastFn('音乐控制指令未送达', 'error');
        return res;
      } catch (_err) {
        toastFn('音乐控制失败', 'error');
        return { ok: false };
      } finally {
        busy = false;
      }
    }

    function attach() {
      const bindClick = (id, action) => {
        const btn = el(id);
        if (!btn || typeof btn.addEventListener !== 'function') return;
        btn.addEventListener('click', e => {
          if (e && typeof e.stopPropagation === 'function') e.stopPropagation();
          sendAction(action);
        });
      };
      bindClick('musicPrevBtn', 'prev');
      bindClick('musicToggleBtn', 'toggle');
      bindClick('musicNextBtn', 'next');
      bindClick('musicStopBtn', 'stop');

      if (events && typeof events.on === 'function' && !unsubscribe) {
        unsubscribe = events.on('music', payload => sync(payload));
      }
    }

    return {
      attach,
      sync,
      sendAction,
      getState: () => current,
    };
  }

  if (typeof window !== 'undefined' && typeof document !== 'undefined') {
    if (!window.thinksmartEvents) {
      const pending = [];
      window.thinksmartEvents = {
        _pending: pending,
        on(type, fn) {
          pending.push([type, fn]);
          return () => {};
        },
        emit() {},
      };
    }
    const widget = createMusicWidget(document, {
      events: window.thinksmartEvents,
      toast: (msg, kind) => (typeof toast === 'function' ? toast(msg, kind) : undefined),
      postJson: (url, body) => (typeof postJson === 'function'
        ? postJson(url, body)
        : fetch(url, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body || {}),
        }).then(r => r.json()).catch(() => ({ ok: false }))),
    });
    widget.attach();
    window.MusicWidget = widget;
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
      normalizeMusic,
      isBarVisible,
      formatTrackSub,
      createMusicWidget,
    };
  }
})();
