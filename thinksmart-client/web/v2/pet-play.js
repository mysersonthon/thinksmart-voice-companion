// M3: Pure idle HUD reveal toggle, 1-shot rest liveliness, and 5-mode autonomous play engine.
// Uses pre-allocated GPU-composited DOM pool + 70ms frame cap (zero 2D canvas) to prevent WebKitGTK SkRecord leaks.
(() => {
  const HUD_AUTO_HIDE_MS = 5500;
  const SCREEN_WAKE_GUARD_MS = 350;
  const FIRST_PLAY_MIN_MS = 6000;
  const FIRST_PLAY_MAX_MS = 10000;
  const PLAY_WAIT_MIN_MS = 16000;
  const PLAY_WAIT_MAX_MS = 26000;
  const BALL_DURATION_MS = 6200;
  const BUBBLE_DURATION_MS = 11200;
  const FIREFLY_DURATION_MS = 6400;
  const ROLL_DURATION_MS = 2680;
  const YAWN_DURATION_MS = 3120;
  const FRAME_MIN_MS = 33;
  const TRACK_MIN_MS = 33;
  const BLINK_MIN_MS = 4500;
  const BLINK_MAX_MS = 6500;
  const BLINK_DURATION_MS = 220;
  const MICRO_MIN_MS = 8000;
  const MICRO_MAX_MS = 15000;
  const GLANCE_DURATION_MS = 1200;
  const SIGH_DURATION_MS = 1400;
  const NOD_DURATION_MS = 1200;
  const MAX_BUBBLES = 6;
  const MAX_SPARKLES = 10;

  const PLAY_MODES = ['ball', 'bubbles', 'firefly', 'roll', 'stretch_yawn'];
  const MICRO_MODES = ['glance', 'sigh', 'nod'];
  const PLAY_CLASSES = [
    'pet-playing', 'pet-play-curious', 'pet-play-happy',
    'pet-play-boop', 'pet-play-roll', 'pet-play-yawn',
  ];
  const REST_PULSE_CLASSES = ['pet-blink', 'pet-sigh', 'pet-nod'];
  const PLAY_VARS = ['--roll-dir'];
  const BLOCKING_SELECTORS = ['#mode-daily[hidden]', '#sheet.on', '#settings.on', '#wifi.on', '#airSheet.on', '#powerOff.on', 'body.ringing'];
  const BLOCKING_BODY_CLASSES = [
    'mic-off', 'screen-off', 'pet-sleeping', 'pet-waking',
    'pet-bounce', 'pet-wink', 'pet-dodge', 'pet-dizzy', 'pet-shy',
    'pet-pout', 'pet-tickle', 'pet-happy', 'pet-nuzzle', 'pet-hop', 'pet-starry',
  ];
  const IDLE_MOTION_CLASSES = [
    'pet-idle-look', 'pet-idle-roam', 'pet-idle-nudge', 'pet-idle-sniff', 'pet-idle-stretch',
  ];
  const HUD_IGNORE_SELECTOR = '.mode-switcher, #statusRail, .status-rail, #airCard, #musicBar, .music-bar, #btnMic, .top, .controls .ctl, .top-alerts, .sheet, .ring, .power-off, .toast, .hud, .subtitle-dock';

  const DEFAULT_TRACK_BOUNDS = { maxX: 185, minY: -56, maxY: 62, yRatio: 0.52, ease: 0.16, maxStep: 9 };
  const BALL_TRACK_BOUNDS = { maxX: 240, minY: -75, maxY: 110, yRatio: 0.72, ease: 0.13, maxStep: 11 };
  const BUBBLE_TRACK_BOUNDS = { maxX: 300, minY: -90, maxY: 135, yRatio: 1.0, ease: 0.082, maxStep: 6.5 };
  const BUBBLE_PAUSE_BOUNDS = { maxX: 300, minY: -90, maxY: 135, yRatio: 1.0, ease: 0.045, maxStep: 1.8 };
  const FIREFLY_TRACK_BOUNDS = { maxX: 220, minY: -70, maxY: 85, yRatio: 0.75, ease: 0.10, maxStep: 7.5 };
  const FIREFLY_LUNGE_BOUNDS = { maxX: 310, minY: -95, maxY: 120, yRatio: 0.95, ease: 0.14, maxStep: 11.5 };

  const PALETTES = {
    dad: { ballMid: 'rgba(143, 240, 255, 0.88)', sparkles: ['#ffffff', '#9bf2ff', '#ffd98a', '#b6c8ff'] },
    crab: { ballMid: 'rgba(255, 196, 235, 0.90)', sparkles: ['#ffffff', '#ffc4eb', '#e4b4ff', '#ffd4c4'] },
  };

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  function randRange(min, max, rand = Math.random) {
    const r = clamp(typeof rand === 'function' ? rand() : Math.random(), 0, 0.999999);
    return min + (max - min) * r;
  }

  function samplePlayWaitMs(isFirst, rand = Math.random) {
    return Math.round(isFirst
      ? randRange(FIRST_PLAY_MIN_MS, FIRST_PLAY_MAX_MS, rand)
      : randRange(PLAY_WAIT_MIN_MS, PLAY_WAIT_MAX_MS, rand));
  }

  function sampleBlinkWaitMs(rand = Math.random) {
    return Math.round(randRange(BLINK_MIN_MS, BLINK_MAX_MS, rand));
  }

  function sampleMicroWaitMs(rand = Math.random) {
    return Math.round(randRange(MICRO_MIN_MS, MICRO_MAX_MS, rand));
  }

  function pickNextPlayMode(lastMode, rand = Math.random) {
    const pool = PLAY_MODES.filter(m => m !== lastMode);
    return pool[Math.floor(randRange(0, pool.length, rand))] || PLAY_MODES[0];
  }

  function getThemePalette(role) {
    return role === 'crab' ? PALETTES.crab : PALETTES.dad;
  }

  function addClass(el, ...list) {
    if (!el || !el.classList) return;
    for (const c of list) {
      if (!el.classList.contains(c)) el.classList.add(c);
    }
  }

  function removeClass(el, ...list) {
    if (!el || !el.classList) return;
    for (const c of list) {
      if (el.classList.contains(c)) el.classList.remove(c);
    }
  }

  function hasBlockingModal(doc) {
    return Boolean(doc && doc.querySelector && BLOCKING_SELECTORS.some(sel => Boolean(doc.querySelector(sel))));
  }

  function isBlocked(doc) {
    if (!doc || !doc.body || doc.hidden) return true;
    const root = doc.documentElement;
    if (root && root.classList && root.classList.contains('still')) return true;
    const state = doc.body.dataset ? doc.body.dataset.state : '';
    if (state !== 'idle') return true;
    if (BLOCKING_BODY_CLASSES.some(c => doc.body.classList.contains(c))) return true;
    return hasBlockingModal(doc);
  }

  function isIdleMotionActive(doc) {
    return Boolean(doc && doc.body && doc.body.classList
      && IDLE_MOTION_CLASSES.some(c => doc.body.classList.contains(c)));
  }

  function domSnapshotKey(doc) {
    if (!doc || !doc.body) return '';
    const b = doc.body;
    const cl = b.classList;
    const rootStill = Boolean(doc.documentElement && doc.documentElement.classList && doc.documentElement.classList.contains('still'));
    const blockedModal = BLOCKING_SELECTORS.some(sel => Boolean(doc.querySelector && doc.querySelector(sel)));
    const blockedBody = BLOCKING_BODY_CLASSES.filter(c => Boolean(cl && cl.contains(c))).join(',');
    return [
      (b.dataset && b.dataset.state) || 'idle',
      doc.hidden ? 1 : 0,
      rootStill ? 1 : 0,
      blockedBody,
      blockedModal ? 1 : 0,
    ].join('|');
  }

  function shouldToggleHudOnTarget(target, doc) {
    if (!doc || !doc.body) return false;
    const state = (doc.body.dataset && doc.body.dataset.state) || 'idle';
    if (doc.body.classList.contains('mic-off') || doc.body.classList.contains('screen-off')) return false;
    if (doc.body.classList.contains('pet-sleeping') || doc.body.classList.contains('pet-waking')) return false;
    if (hasBlockingModal(doc)) return false;
    if (!target || typeof target.closest !== 'function') return true;
    if (state === 'idle' && target.closest('#core')) return false;
    return !target.closest(HUD_IGNORE_SELECTOR);
  }

  function getVarTarget(doc) {
    const orb = doc && doc.getElementById ? doc.getElementById('orb') : null;
    return (orb && orb.style) ? orb : (doc && doc.body);
  }

  function setPupilTransform(doc, value) {
    if (!doc || typeof doc.querySelectorAll !== 'function') return;
    const pupils = doc.querySelectorAll('.eye u');
    for (let i = 0; i < pupils.length; i++) {
      if (pupils[i] && pupils[i].style && pupils[i].style.transform !== value) {
        pupils[i].style.transform = value;
      }
    }
  }

  function captureElTransform(doc, id) {
    const el = doc && doc.getElementById ? doc.getElementById(id) : null;
    if (!el || !el.style) return null;
    const cs = (typeof window !== 'undefined' && typeof window.getComputedStyle === 'function')
      ? window.getComputedStyle(el) : null;
    const cur = (cs && cs.transform) || el.style.transform || '';
    if (!cur || cur === 'none') {
      if (el.style.transform) el.style.transform = '';
      if (el.style.transition) el.style.transition = '';
      return null;
    }
    el.style.transition = 'none';
    el.style.transform = cur;
    return el;
  }

  function glideElBack(el, doc, opts) {
    if (!el || !el.style) return;
    const body = doc && doc.body;
    const still = Boolean(doc && doc.documentElement && doc.documentElement.classList && doc.documentElement.classList.contains('still'));
    const frozen = Boolean(body && body.classList && body.classList.contains('screen-off'));
    const raf = opts && opts.rafFn;
    if ((opts && opts.immediate) || still || frozen || !raf) {
      el._glideSeq = (el._glideSeq || 0) + 1;
      if (el._glideTimer && opts && opts.cancelTimer) { opts.cancelTimer(el._glideTimer); el._glideTimer = null; }
      el.style.transition = '';
      el.style.transform = '';
      return;
    }
    const seq = (el._glideSeq = (el._glideSeq || 0) + 1);
    raf(() => {
      if (el._glideSeq !== seq || !el.style) return;
      if (body && body.classList && body.classList.contains('screen-off')) {
        el.style.transition = '';
        el.style.transform = '';
        return;
      }
      el.style.transition = 'transform 0.45s cubic-bezier(0.22, 1, 0.36, 1)';
      raf(() => {
        if (el._glideSeq !== seq || !el.style) return;
        if (body && body.classList && body.classList.contains('screen-off')) {
          el.style.transition = '';
          el.style.transform = '';
          return;
        }
        const state = body && body.dataset ? body.dataset.state : '';
        el.style.transform = (el.id === 'face' && state === 'thinking') ? '' : 'none';
        if (opts && opts.scheduleTimer) {
          if (el._glideTimer && opts.cancelTimer) opts.cancelTimer(el._glideTimer);
          el._glideTimer = opts.scheduleTimer(() => {
            if (el._glideSeq !== seq || !el.style) return;
            el._glideTimer = null;
            el.style.transition = '';
            el.style.transform = '';
          }, 470);
        }
      });
    });
  }

  function hasPlayVisuals(doc) {
    const body = doc && doc.body;
    return Boolean(body && body.classList && PLAY_CLASSES.some(c => body.classList.contains(c)));
  }

  function clearPlayVisuals(doc, opts = {}) {
    const body = doc && doc.body;
    const active = Boolean(opts.force || opts.hadActive || hasPlayVisuals(doc));
    if (!active) {
      if (opts.immediate && doc && doc.getElementById) {
        ['orb', 'face'].forEach(id => {
          const el = doc.getElementById(id);
          if (el && el._glideTimer) {
            glideElBack(el, doc, { immediate: true, cancelTimer: opts.cancelTimer });
          }
        });
      }
      const target = getVarTarget(doc);
      if (target && target.style && typeof target.style.removeProperty === 'function') {
        const getProp = typeof target.style.getPropertyValue === 'function' ? k => target.style.getPropertyValue(k) : null;
        PLAY_VARS.forEach(k => {
          if (!getProp || getProp(k)) target.style.removeProperty(k);
        });
      }
      return;
    }
    const orb = captureElTransform(doc, 'orb');
    const face = captureElTransform(doc, 'face');
    removeClass(body, ...PLAY_CLASSES);
    glideElBack(orb, doc, opts);
    glideElBack(face, doc, opts);
    setPupilTransform(doc, '');
    const target = getVarTarget(doc);
    if (target && target.style && typeof target.style.removeProperty === 'function') {
      const getProp = typeof target.style.getPropertyValue === 'function' ? k => target.style.getPropertyValue(k) : null;
      PLAY_VARS.forEach(k => {
        if (!getProp || getProp(k)) target.style.removeProperty(k);
      });
    }
  }

  function setPlayVars(doc, pairs) {
    const target = getVarTarget(doc);
    if (!target || !target.style || typeof target.style.setProperty !== 'function') return;
    pairs.forEach(([k, v]) => target.style.setProperty(k, v));
  }

  function clearIdleSiblingGlide(doc, cancelTimer) {
    if (!doc || !doc.getElementById) return;
    ['orb', 'face'].forEach(id => {
      const el = doc.getElementById(id);
      if (!el || !el.style) return;
      if (el._idleGlideSeq !== undefined) el._idleGlideSeq += 1;
      if (el._idleGlideTimer && cancelTimer) {
        cancelTimer(el._idleGlideTimer);
        el._idleGlideTimer = null;
      }
      if (el.style.transition) el.style.transition = '';
      if (el.style.transform) el.style.transform = '';
    });
  }

  function readOrbAnchor(doc, viewW, viewH) {
    const stage = doc && doc.querySelector ? doc.querySelector('.stage') : null;
    const orb = doc && doc.getElementById ? doc.getElementById('orb') : null;
    const core = doc && doc.getElementById ? doc.getElementById('core') : null;
    if (stage && orb && core && typeof stage.getBoundingClientRect === 'function' && orb.offsetWidth > 0) {
      const sr = stage.getBoundingClientRect();
      if (sr.width > 0) {
        return {
          x: sr.left + orb.offsetLeft + orb.offsetWidth / 2,
          y: sr.top + orb.offsetTop + orb.offsetHeight / 2,
          r: (core.offsetWidth || 224) / 2,
        };
      }
    }
    if (core && typeof core.getBoundingClientRect === 'function') {
      const r = core.getBoundingClientRect();
      if (r.width > 0) return { x: r.left + r.width / 2, y: r.top + r.height / 2, r: r.width / 2 };
    }
    return { x: viewW * 0.5, y: viewH * 0.48, r: 112 };
  }

  function makePoolNode(doc, layer, className) {
    const el = doc.createElement('span');
    el.className = `pp-node ${className}`;
    layer.appendChild(el);
    return { el, shown: false, lastOpacity: '0', lastTransform: 'translate3d(-200px,-200px,0)' };
  }

  function createDomPool(doc) {
    const layer = doc && doc.getElementById ? doc.getElementById('petPlayLayer') : null;
    if (!layer || typeof doc.createElement !== 'function' || typeof layer.appendChild !== 'function') return null;
    layer.textContent = '';
    return {
      layer,
      ball: makePoolNode(doc, layer, 'pp-ball'),
      bubbles: Array.from({ length: MAX_BUBBLES }, (_, i) => makePoolNode(doc, layer, `pp-bubble t${i % 3}`)),
      firefly: makePoolNode(doc, layer, 'pp-firefly'),
      ring: makePoolNode(doc, layer, 'pp-ring'),
      sparkles: Array.from({ length: MAX_SPARKLES }, (_, i) => makePoolNode(doc, layer, `pp-spark c${i % 4}`)),
    };
  }

  function hideNode(slot) {
    if (!slot || !slot.shown) return;
    slot.shown = false;
    if (slot.lastOpacity !== '0') {
      slot.lastOpacity = '0';
      slot.el.style.opacity = '0';
    }
    const off = 'translate3d(-200px,-200px,0)';
    if (slot.lastTransform !== off) {
      slot.lastTransform = off;
      slot.el.style.transform = off;
    }
  }

  function placeNode(slot, x, y, scale, alpha) {
    if (!slot) return;
    if (alpha <= 0.01) {
      hideNode(slot);
      return;
    }
    slot.shown = true;
    const opStr = alpha.toFixed(2);
    if (slot.lastOpacity !== opStr) {
      slot.lastOpacity = opStr;
      slot.el.style.opacity = opStr;
    }
    const tfStr = `translate3d(${x.toFixed(1)}px,${y.toFixed(1)}px,0) scale(${scale.toFixed(2)})`;
    if (slot.lastTransform !== tfStr) {
      slot.lastTransform = tfStr;
      slot.el.style.transform = tfStr;
    }
  }

  function hideAllPool(pool) {
    if (!pool) return;
    hideNode(pool.ball);
    hideNode(pool.firefly);
    hideNode(pool.ring);
    pool.bubbles.forEach(hideNode);
    pool.sparkles.forEach(hideNode);
  }

  function spawnBallProp(w, rand) {
    const fromLeft = randRange(0, 1, rand) < 0.5;
    return {
      x: fromLeft ? randRange(120, 260, rand) : randRange(w - 260, w - 120, rand),
      y: randRange(150, 260, rand),
      vx: (fromLeft ? 1 : -1) * randRange(145, 195, rand),
      vy: randRange(-135, -75, rand),
      r: 26,
      age: 0,
      duration: BALL_DURATION_MS / 1000,
      boopCd: 0,
    };
  }

  function spawnBubbleProps(anchor, w, h, rand) {
    const count = Math.round(randRange(5, MAX_BUBBLES, rand));
    const minX = Math.max(180, anchor.x - 300);
    const maxX = Math.min(w - 180, anchor.x + 300);
    const baseY = clamp(h - 90, anchor.y + 240, h - 50);
    return Array.from({ length: count }, (_, i) => ({
      slot: i,
      alive: true,
      x: randRange(minX, maxX, rand),
      y: baseY + i * 32,
      vx: randRange(-10, 10, rand),
      vy: -randRange(32, 50, rand),
      r: randRange(20, 32, rand),
      phase: randRange(0, Math.PI * 2, rand),
      sway: randRange(12, 22, rand),
      alpha: 0,
      age: 0,
      duration: BUBBLE_DURATION_MS / 1000,
    }));
  }

  function spawnFireflyProp(anchor, w, h, rand) {
    const dir = randRange(0, 1, rand) < 0.5 ? 1 : -1;
    return {
      cx: anchor.x,
      cy: clamp(anchor.y - 48, 170, h * 0.46),
      rx: Math.min(340, w * 0.28),
      ry: Math.min(135, h * 0.17),
      t: randRange(0, Math.PI, rand),
      dir,
      x: anchor.x + dir * 240,
      y: anchor.y - 80,
      age: 0,
      duration: FIREFLY_DURATION_MS / 1000,
      lungeAt: 4.1,
      lunged: false,
      caught: false,
    };
  }

  function createSparkle(x, y, rand) {
    const ang = randRange(0, Math.PI * 2, rand);
    const spd = randRange(24, 110, rand);
    return {
      x, y,
      vx: Math.cos(ang) * spd,
      vy: Math.sin(ang) * spd - randRange(8, 34, rand),
      scale: randRange(0.55, 1.15, rand),
      life: 0,
      maxLife: randRange(0.48, 0.88, rand),
    };
  }

  function createPetPlay(doc, options = {}) {
    const body = doc && doc.body;
    const rand = options.rand || Math.random;
    const nowFn = options.now || Date.now;
    const scheduleTimer = options.setTimeout || setTimeout;
    const cancelTimer = options.clearTimeout || clearTimeout;
    const rafFn = options.requestAnimationFrame || (typeof requestAnimationFrame === 'function' ? requestAnimationFrame : null);
    const cafFn = options.cancelAnimationFrame || (typeof cancelAnimationFrame === 'function' ? cancelAnimationFrame : null);

    const st = {
      hudRevealed: false,
      hudTimer: null,
      hudPointerActive: false,
      hitResetTimer: null,
      wasScreenOff: Boolean(body && body.classList && body.classList.contains('screen-off')),
      wakeGuardUntil: 0,
      playTimer: null,
      endTimer: null,
      boopTimer: null,
      moodTimer: null,
      blinkTimer: null,
      blinkEndTimer: null,
      microTimer: null,
      microEndTimer: null,
      microMode: '',
      microIdx: 0,
      rafId: 0,
      lastFrameAt: 0,
      lastTrackAt: 0,
      lastTrackKey: '',
      lastMutationKey: '',
      activeMode: '',
      lastMode: '',
      firstRun: true,
      hitHandled: false,
      destroyed: false,
      pool: null,
      viewW: 1280,
      viewH: 800,
      baseAnchor: { x: 640, y: 380, r: 112 },
      curOx: 0,
      curOy: 0,
      curFx: 0,
      curFy: 0,
      curPx: 0,
      curPy: 0,
      bubblePauseLeft: 0,
      bubblePaused: false,
      ball: null,
      bubbles: [],
      firefly: null,
      sparkles: new Array(MAX_SPARKLES).fill(null),
      sparkleCursor: 0,
      ring: null,
      observer: null,
      onVis: null,
      onResize: null,
    };

    function clearTimer(key) {
      if (st[key] !== null) {
        cancelTimer(st[key]);
        st[key] = null;
      }
    }

    function clearAllPlayTimers() {
      clearTimer('playTimer');
      clearTimer('endTimer');
      clearTimer('boopTimer');
      clearTimer('moodTimer');
    }

    function stopRestPulses() {
      clearTimer('blinkTimer');
      clearTimer('blinkEndTimer');
      clearTimer('microTimer');
      clearTimer('microEndTimer');
      st.microMode = '';
      removeClass(body, ...REST_PULSE_CLASSES);
      if (!st.activeMode && !isIdleMotionActive(doc)) setPupilTransform(doc, '');
    }

    function triggerPulse(mode) {
      if (st.destroyed || st.activeMode || isBlocked(doc)) return false;
      if (mode === 'blink') {
        clearTimer('blinkEndTimer');
        addClass(body, 'pet-blink');
        st.blinkEndTimer = scheduleTimer(() => {
          st.blinkEndTimer = null;
          removeClass(body, 'pet-blink');
          if (!st.destroyed && !st.activeMode && !isBlocked(doc)) scheduleBlink();
        }, BLINK_DURATION_MS);
        return true;
      }
      if (isIdleMotionActive(doc)) return false;
      clearTimer('microEndTimer');
      removeClass(body, 'pet-sigh', 'pet-nod');
      if (mode === 'glance') {
        st.microMode = 'glance';
        const gx = (randRange(0, 1, rand) < 0.5 ? -2.4 : 2.4).toFixed(1);
        const gy = randRange(-1.4, 1.4, rand).toFixed(1);
        setPupilTransform(doc, `translate(${gx}px,${gy}px)`);
        st.microEndTimer = scheduleTimer(() => {
          st.microEndTimer = null;
          st.microMode = '';
          if (!st.activeMode && !isIdleMotionActive(doc)) setPupilTransform(doc, '');
          if (!st.destroyed && !st.activeMode && !isBlocked(doc)) scheduleMicroPulse();
        }, GLANCE_DURATION_MS);
        return true;
      }
      if (mode === 'sigh' || mode === 'nod') {
        st.microMode = mode;
        const cls = mode === 'sigh' ? 'pet-sigh' : 'pet-nod';
        const dur = mode === 'sigh' ? SIGH_DURATION_MS : NOD_DURATION_MS;
        addClass(body, cls);
        st.microEndTimer = scheduleTimer(() => {
          st.microEndTimer = null;
          st.microMode = '';
          removeClass(body, cls);
          if (!st.destroyed && !st.activeMode && !isBlocked(doc)) scheduleMicroPulse();
        }, dur);
        return true;
      }
      return false;
    }

    function scheduleBlink() {
      clearTimer('blinkTimer');
      if (st.destroyed || st.activeMode || isBlocked(doc)) return;
      st.blinkTimer = scheduleTimer(() => {
        st.blinkTimer = null;
        if (!st.destroyed && !st.activeMode && !isBlocked(doc)) triggerPulse('blink');
      }, sampleBlinkWaitMs(rand));
    }

    function scheduleMicroPulse() {
      clearTimer('microTimer');
      if (st.destroyed || st.activeMode || isBlocked(doc)) return;
      st.microTimer = scheduleTimer(() => {
        st.microTimer = null;
        if (st.destroyed || st.activeMode || isBlocked(doc)) return;
        if (isIdleMotionActive(doc)) {
          scheduleMicroPulse();
          return;
        }
        const mode = MICRO_MODES[st.microIdx % MICRO_MODES.length];
        st.microIdx += 1;
        triggerPulse(mode);
      }, sampleMicroWaitMs(rand));
    }

    function ensureRestPulses() {
      if (st.destroyed || st.activeMode || isBlocked(doc)) {
        stopRestPulses();
        return;
      }
      if (st.blinkTimer === null && st.blinkEndTimer === null) scheduleBlink();
      if (st.microTimer === null && st.microEndTimer === null) scheduleMicroPulse();
    }

    function updateScreenWakeGuard() {
      const isOff = Boolean(body && body.classList && body.classList.contains('screen-off'));
      if (st.wasScreenOff && !isOff) {
        st.wakeGuardUntil = nowFn() + SCREEN_WAKE_GUARD_MS;
      }
      st.wasScreenOff = isOff;
    }

    function isHudBusy() {
      if (st.hudPointerActive) return true;
      const mic = doc && doc.getElementById ? doc.getElementById('btnMic') : null;
      return Boolean(mic && mic.classList && (mic.classList.contains('hold') || mic.classList.contains('ptt')));
    }

    function hideHud() {
      clearTimer('hudTimer');
      st.hudRevealed = false;
      st.hudPointerActive = false;
      removeClass(body, 'hud-revealed');
    }

    function resetHudTimer() {
      clearTimer('hudTimer');
      if (!st.hudRevealed || hasBlockingModal(doc)) return;
      st.hudTimer = scheduleTimer(() => {
        st.hudTimer = null;
        if (!st.hudRevealed || hasBlockingModal(doc)) return;
        if (isHudBusy()) {
          resetHudTimer();
          return;
        }
        hideHud();
      }, HUD_AUTO_HIDE_MS);
    }

    function revealHud() {
      if (st.destroyed || !body || !body.classList) return false;
      if (body.classList.contains('mic-off') || body.classList.contains('screen-off')) return false;
      st.hudRevealed = true;
      addClass(body, 'hud-revealed');
      resetHudTimer();
      return true;
    }

    function toggleHud() {
      return st.hudRevealed ? (hideHud(), false) : revealHud();
    }

    function syncViewport() {
      st.viewW = (typeof window !== 'undefined' && window.innerWidth) || 1280;
      st.viewH = (typeof window !== 'undefined' && window.innerHeight) || 800;
    }

    function stopRaf() {
      if (st.rafId && cafFn) cafFn(st.rafId);
      st.rafId = 0;
      st.lastFrameAt = 0;
      hideAllPool(st.pool);
    }

    function hasActiveVisuals() {
      return Boolean(
        st.ball
        || st.bubbles.some(b => b && b.alive)
        || (st.firefly && !st.firefly.caught)
        || st.sparkles.some(Boolean)
        || st.ring
      );
    }

    function emitBurst(x, y, count, ringR) {
      const cap = Math.min(count, MAX_SPARKLES);
      for (let i = 0; i < cap; i++) {
        st.sparkles[st.sparkleCursor] = createSparkle(x, y, rand);
        st.sparkleCursor = (st.sparkleCursor + 1) % MAX_SPARKLES;
      }
      if (ringR > 0) st.ring = { x, y, r: ringR, life: 0, maxLife: 0.42 };
    }

    function setMood(cls, ms) {
      clearTimer('moodTimer');
      if (!body || !body.classList) return;
      removeClass(body, 'pet-play-curious', 'pet-play-happy');
      if (cls) addClass(body, cls);
      if (ms > 0) {
        st.moodTimer = scheduleTimer(() => {
          st.moodTimer = null;
          removeClass(body, cls);
        }, ms);
      }
    }

    function triggerBoop() {
      clearTimer('boopTimer');
      if (!body || !body.classList) return;
      addClass(body, 'pet-play-boop');
      st.boopTimer = scheduleTimer(() => {
        st.boopTimer = null;
        removeClass(body, 'pet-play-boop');
      }, 460);
    }

    function stepCoord(cur, target, ease, maxStep) {
      let delta = (target - cur) * ease;
      if (maxStep > 0) delta = clamp(delta, -maxStep, maxStep);
      return cur + delta;
    }

    function trackTarget(tx, ty, moveFactor, now, bounds = DEFAULT_TRACK_BOUNDS) {
      if (now && st.lastTrackAt && now - st.lastTrackAt < TRACK_MIN_MS - 4) return;
      st.lastTrackAt = now || st.lastTrackAt;
      const dx = tx - st.baseAnchor.x;
      const dy = ty - st.baseAnchor.y;
      const targetOx = clamp(dx * moveFactor, -bounds.maxX, bounds.maxX);
      const targetOy = clamp(dy * (moveFactor * bounds.yRatio), bounds.minY, bounds.maxY);
      st.curOx = stepCoord(st.curOx, targetOx, bounds.ease, bounds.maxStep || 0);
      st.curOy = stepCoord(st.curOy, targetOy, bounds.ease, bounds.maxStep || 0);
      const faceEase = Math.min(0.32, bounds.ease * 1.8);
      const targetFx = clamp(dx * 0.06, -18, 18);
      const targetFy = clamp(dy * 0.05, -13, 13);
      st.curFx = stepCoord(st.curFx, targetFx, faceEase, 2.2);
      st.curFy = stepCoord(st.curFy, targetFy, faceEase, 1.8);
      const targetPx = clamp(dx * 0.015, -4, 4);
      const targetPy = clamp(dy * 0.015, -3.5, 3.5);
      st.curPx = stepCoord(st.curPx, targetPx, faceEase, 0.8);
      st.curPy = stepCoord(st.curPy, targetPy, faceEase, 0.7);
      const ox = st.curOx;
      const oy = st.curOy;
      const fx = st.curFx;
      const fy = st.curFy;
      const px = st.curPx.toFixed(1);
      const py = st.curPy.toFixed(1);
      const key = `${ox.toFixed(1)},${oy.toFixed(1)},${fx.toFixed(1)},${fy.toFixed(1)}`;
      if (key === st.lastTrackKey) return;
      st.lastTrackKey = key;
      const or = clamp(ox * 0.045, -8, 8);
      const orb = doc && doc.getElementById ? doc.getElementById('orb') : null;
      if (orb && orb.style) orb.style.transform = `translate3d(${ox.toFixed(1)}px,${oy.toFixed(1)}px,0) rotate(${or.toFixed(1)}deg)`;
      const face = doc && doc.getElementById ? doc.getElementById('face') : null;
      if (face && face.style) face.style.transform = `translate3d(${fx.toFixed(1)}px,${fy.toFixed(1)}px,0) rotate(${(or * 0.4).toFixed(1)}deg)`;
      setPupilTransform(doc, `translate3d(${px}px,${py}px,0)`);
    }

    function stepParticles(dt) {
      for (let i = 0; i < st.sparkles.length; i++) {
        const sp = st.sparkles[i];
        if (!sp) continue;
        sp.life += dt;
        sp.x += sp.vx * dt;
        sp.y += sp.vy * dt;
        sp.vy += 42 * dt;
        sp.vx *= 0.96;
        if (sp.life >= sp.maxLife) st.sparkles[i] = null;
      }
      if (st.ring) {
        st.ring.life += dt;
        if (st.ring.life >= st.ring.maxLife) st.ring = null;
      }
    }

    function stepBall(dt, now) {
      const b = st.ball;
      if (!b) return;
      b.age += dt;
      b.boopCd = Math.max(0, b.boopCd - dt);
      b.vy += 240 * dt;
      b.x += b.vx * dt;
      b.y += b.vy * dt;
      if (b.x < 100) { b.x = 100; b.vx = Math.abs(b.vx) * 0.92; }
      if (b.x > st.viewW - 100) { b.x = st.viewW - 100; b.vx = -Math.abs(b.vx) * 0.92; }
      if (b.y < 100) { b.y = 100; b.vy = Math.abs(b.vy) * 0.85; }
      if (b.y > st.viewH - 104) { b.y = st.viewH - 104; b.vy = -Math.max(195, Math.abs(b.vy) * 0.86); }
      trackTarget(b.x, b.y, 0.72, now, BALL_TRACK_BOUNDS);
      const ox = st.baseAnchor.x + st.curOx;
      const oy = st.baseAnchor.y + st.curOy;
      const dist = Math.hypot(b.x - ox, b.y - oy);
      if (dist <= st.baseAnchor.r + b.r && b.boopCd <= 0) {
        const nx = (b.x - ox) / (dist || 1);
        b.vx = clamp(nx * 220 + randRange(-45, 45, rand), -250, 250);
        b.vy = -randRange(235, 300, rand);
        b.boopCd = 0.55;
        triggerBoop();
        setMood('pet-play-happy', 850);
        emitBurst(b.x, b.y, 8, b.r);
      }
      if (b.age >= b.duration) {
        emitBurst(b.x, b.y, 10, b.r);
        st.ball = null;
      }
    }

    function stepBubbles(dt, now) {
      if (!st.bubbles.length) return;
      const oxCur = st.baseAnchor.x + st.curOx;
      const oyCur = st.baseAnchor.y + st.curOy;
      let anyAlive = false;
      let nearest = null;
      let bestDist = Infinity;
      for (let i = 0; i < st.bubbles.length; i++) {
        const b = st.bubbles[i];
        if (!b || !b.alive) continue;
        b.age += dt;
        b.phase += dt * 1.15;
        b.x = clamp(b.x + (b.vx + Math.sin(b.phase) * b.sway) * dt, 120, st.viewW - 120);
        b.y += b.vy * dt;
        const fadeIn = Math.min(0.92, (b.alpha || 0) + dt * 2.0);
        const fadeOut = Math.min(1, Math.max(0, (b.duration - b.age) / 0.85));
        b.alpha = fadeIn * fadeOut;
        if (b.y + b.r <= 40 || b.age >= b.duration) {
          b.alive = false;
          continue;
        }
        anyAlive = true;
        const d = Math.hypot(b.x - oxCur, b.y - oyCur);
        if (d < bestDist && b.y > 90 && b.y < st.viewH - 40) {
          bestDist = d;
          nearest = b;
        }
      }
      if (!anyAlive) {
        st.bubbles = [];
        st.bubblePauseLeft = 0;
        st.bubblePaused = false;
        return;
      }
      if (st.bubblePauseLeft > 0) {
        st.bubblePauseLeft = Math.max(0, st.bubblePauseLeft - dt);
        trackTarget(st.baseAnchor.x + st.curOx * 0.94, st.baseAnchor.y + st.curOy * 0.94, 1.0, now, BUBBLE_PAUSE_BOUNDS);
      } else {
        if (st.bubblePaused) {
          st.bubblePaused = false;
          setMood('pet-play-curious', 0);
        }
        if (nearest) trackTarget(nearest.x, nearest.y, 1.0, now, BUBBLE_TRACK_BOUNDS);
      }
      const ox = st.baseAnchor.x + st.curOx;
      const oy = st.baseAnchor.y + st.curOy;
      for (let i = 0; i < st.bubbles.length; i++) {
        const b = st.bubbles[i];
        if (!b || !b.alive) continue;
        const d = Math.hypot(b.x - ox, b.y - oy);
        if (d <= st.baseAnchor.r + b.r - 2) {
          b.alive = false;
          st.bubblePauseLeft = randRange(0.60, 0.72, rand);
          st.bubblePaused = true;
          triggerBoop();
          setMood('pet-play-happy', 750);
          const inv = 1 / (d || 1);
          const cx = (ox + (b.x - ox) * inv * Math.min(st.baseAnchor.r, d) + b.x) * 0.5;
          const cy = (oy + (b.y - oy) * inv * Math.min(st.baseAnchor.r, d) + b.y) * 0.5;
          emitBurst(cx, cy, 8, b.r);
        }
      }
      if (!st.bubbles.some(b => b && b.alive)) {
        st.bubbles = [];
        st.bubblePauseLeft = 0;
        st.bubblePaused = false;
      }
    }

    function stepFirefly(dt, now) {
      const ff = st.firefly;
      if (!ff || ff.caught) return;
      ff.age += dt;
      ff.t += dt * 0.85 * ff.dir;
      ff.x = ff.cx + Math.sin(ff.t) * ff.rx;
      ff.y = ff.cy + Math.sin(ff.t * 2) * ff.ry;
      if (randRange(0, 1, rand) < 0.14) emitBurst(ff.x, ff.y, 1, 0);
      const lunging = ff.age >= ff.lungeAt;
      trackTarget(ff.x, ff.y, lunging ? 0.95 : 0.42, now, lunging ? FIREFLY_LUNGE_BOUNDS : FIREFLY_TRACK_BOUNDS);
      if (lunging && !ff.lunged) {
        ff.lunged = true;
        triggerBoop();
      }
      const ox = st.baseAnchor.x + st.curOx;
      const oy = st.baseAnchor.y + st.curOy;
      const touched = lunging && Math.hypot(ff.x - ox, ff.y - oy) <= st.baseAnchor.r + 18;
      if (touched || ff.age >= ff.duration - 0.55) {
        ff.caught = true;
        triggerBoop();
        setMood('pet-play-happy', 1100);
        emitBurst(ff.x, ff.y, 10, 24);
      }
    }

    function renderPool() {
      const pool = st.pool;
      if (!pool) return;
      if (st.ball) {
        const b = st.ball;
        const a = Math.min(1, b.age / 0.35) * Math.min(1, Math.max(0, (b.duration - b.age) / 0.7));
        placeNode(pool.ball, b.x, b.y, 1, a);
      } else hideNode(pool.ball);

      for (let i = 0; i < pool.bubbles.length; i++) {
        const b = st.bubbles[i];
        if (b && b.alive) placeNode(pool.bubbles[i], b.x, b.y, b.r / 28, b.alpha);
        else hideNode(pool.bubbles[i]);
      }

      if (st.firefly && !st.firefly.caught) {
        const ff = st.firefly;
        const a = Math.min(1, ff.age / 0.45) * Math.min(1, Math.max(0, (ff.duration - ff.age) / 0.6));
        placeNode(pool.firefly, ff.x, ff.y, 0.90 + 0.15 * Math.sin(ff.age * 8), a);
      } else hideNode(pool.firefly);

      if (st.ring) {
        const p = st.ring.life / st.ring.maxLife;
        placeNode(pool.ring, st.ring.x, st.ring.y, (st.ring.r / 28) * (1 + p * 1.1), Math.max(0, (1 - p) * 0.6));
      } else hideNode(pool.ring);

      for (let i = 0; i < pool.sparkles.length; i++) {
        const sp = st.sparkles[i];
        if (sp) {
          const p = sp.life / sp.maxLife;
          const a = p < 0.2 ? p / 0.2 : Math.max(0, 1 - (p - 0.2) / 0.8);
          placeNode(pool.sparkles[i], sp.x, sp.y, sp.scale * (1 - p * 0.35), a * 0.9);
        } else hideNode(pool.sparkles[i]);
      }
    }

    function tickLoop(now) {
      st.rafId = 0;
      if (st.destroyed || !hasActiveVisuals()) {
        hideAllPool(st.pool);
        return;
      }
      if (st.lastFrameAt && now - st.lastFrameAt < FRAME_MIN_MS - 4) {
        if (rafFn) st.rafId = rafFn(tickLoop);
        return;
      }
      const dt = st.lastFrameAt ? Math.min(0.08, (now - st.lastFrameAt) / 1000) : 0.045;
      st.lastFrameAt = now;
      stepBall(dt, now);
      stepBubbles(dt, now);
      stepFirefly(dt, now);
      stepParticles(dt);
      renderPool();

      if (hasActiveVisuals()) {
        if (rafFn) st.rafId = rafFn(tickLoop);
      } else {
        hideAllPool(st.pool);
        if (st.activeMode && st.activeMode !== 'roll' && st.activeMode !== 'stretch_yawn') {
          finishPlay();
        }
      }
    }

    function startRaf() {
      if (st.rafId || !rafFn || st.destroyed) return;
      st.lastFrameAt = 0;
      st.rafId = rafFn(tickLoop);
    }

    function notifySiblingIdle(action) {
      if (typeof window === 'undefined' || !window.PetIdle) return;
      if (action === 'yield' && typeof window.PetIdle.yieldNow === 'function') {
        window.PetIdle.yieldNow(false);
      } else if (action === 'sync' && typeof window.PetIdle.sync === 'function') {
        const state = (body && body.dataset && body.dataset.state) || 'idle';
        window.PetIdle.sync(state);
      }
    }

    function resetProps() {
      st.ball = null;
      st.bubbles = [];
      st.firefly = null;
      st.sparkles = new Array(MAX_SPARKLES).fill(null);
      st.sparkleCursor = 0;
      st.ring = null;
      st.activeMode = '';
      st.curOx = 0;
      st.curOy = 0;
      st.curFx = 0;
      st.curFy = 0;
      st.curPx = 0;
      st.curPy = 0;
      st.bubblePauseLeft = 0;
      st.bubblePaused = false;
      st.lastTrackAt = 0;
      st.lastTrackKey = '';
    }

    function yieldNow(resetSchedule = true) {
      const hadActive = Boolean(st.activeMode || st.lastTrackKey || hasPlayVisuals(doc));
      clearAllPlayTimers();
      stopRestPulses();
      resetProps();
      stopRaf();
      clearPlayVisuals(doc, { immediate: st.destroyed, hadActive, rafFn, scheduleTimer, cancelTimer });
      if (!st.destroyed && resetSchedule && !isBlocked(doc)) {
        scheduleNext();
        ensureRestPulses();
      }
    }

    function finishPlay() {
      const hadActive = Boolean(st.activeMode || st.lastTrackKey || hasPlayVisuals(doc));
      clearAllPlayTimers();
      st.ball = null;
      st.bubbles = [];
      st.firefly = null;
      st.activeMode = '';
      st.curOx = 0;
      st.curOy = 0;
      st.curFx = 0;
      st.curFy = 0;
      st.curPx = 0;
      st.curPy = 0;
      st.bubblePauseLeft = 0;
      st.bubblePaused = false;
      st.lastTrackAt = 0;
      st.lastTrackKey = '';
      clearPlayVisuals(doc, { hadActive, rafFn, scheduleTimer, cancelTimer });
      if (!hasActiveVisuals()) stopRaf();
      if (!st.destroyed && !isBlocked(doc)) {
        scheduleNext();
        ensureRestPulses();
        notifySiblingIdle('sync');
      }
    }

    function startPlayMode(mode) {
      if (st.destroyed || isBlocked(doc)) return false;
      notifySiblingIdle('yield');
      clearAllPlayTimers();
      stopRestPulses();
      st.ball = null;
      st.bubbles = [];
      st.firefly = null;
      st.activeMode = mode;
      st.lastMode = mode;
      st.firstRun = false;
      syncViewport();
      clearIdleSiblingGlide(doc, cancelTimer);
      clearPlayVisuals(doc, { immediate: true, cancelTimer });
      st.baseAnchor = readOrbAnchor(doc, st.viewW, st.viewH);
      st.curOx = 0;
      st.curOy = 0;
      st.curFx = 0;
      st.curFy = 0;
      st.curPx = 0;
      st.curPy = 0;
      st.bubblePauseLeft = 0;
      st.bubblePaused = false;
      st.lastTrackAt = 0;
      st.lastTrackKey = '';
      st.lastFrameAt = 0;
      addClass(body, 'pet-playing');

      if (mode === 'ball') {
        st.ball = spawnBallProp(st.viewW, rand);
        setMood('pet-play-curious', 0);
        startRaf();
        st.endTimer = scheduleTimer(() => finishPlay(), BALL_DURATION_MS + 900);
        return true;
      }
      if (mode === 'bubbles') {
        st.bubbles = spawnBubbleProps(st.baseAnchor, st.viewW, st.viewH, rand);
        setMood('pet-play-curious', 0);
        startRaf();
        st.endTimer = scheduleTimer(() => finishPlay(), BUBBLE_DURATION_MS + 300);
        return true;
      }
      if (mode === 'firefly') {
        st.firefly = spawnFireflyProp(st.baseAnchor, st.viewW, st.viewH, rand);
        setMood('pet-play-curious', 0);
        startRaf();
        st.endTimer = scheduleTimer(() => finishPlay(), FIREFLY_DURATION_MS + 900);
        return true;
      }
      if (mode === 'roll') {
        const dir = randRange(0, 1, rand) < 0.5 ? 1 : -1;
        setPlayVars(doc, [['--roll-dir', String(dir)]]);
        addClass(body, 'pet-play-roll', 'pet-play-happy');
        emitBurst(st.baseAnchor.x + dir * 40, st.baseAnchor.y + 10, 8, 0);
        startRaf();
        st.endTimer = scheduleTimer(() => finishPlay(), ROLL_DURATION_MS);
        return true;
      }
      if (mode === 'stretch_yawn') {
        addClass(body, 'pet-play-yawn');
        st.endTimer = scheduleTimer(() => finishPlay(), YAWN_DURATION_MS);
        return true;
      }
      clearPlayVisuals(doc);
      st.activeMode = '';
      return false;
    }

    function scheduleNext() {
      clearTimer('playTimer');
      if (st.destroyed || st.activeMode || isBlocked(doc)) return;
      st.playTimer = scheduleTimer(() => {
        st.playTimer = null;
        if (!st.destroyed && !isBlocked(doc)) startPlayMode(pickNextPlayMode(st.lastMode, rand));
      }, samplePlayWaitMs(st.firstRun, rand));
    }

    function hitTest(x, y) {
      if (st.ball && Math.hypot(x - st.ball.x, y - st.ball.y) <= st.ball.r + 36) {
        const dx = st.baseAnchor.x - st.ball.x;
        st.ball.vx = clamp(dx * 0.9 + randRange(-80, 80, rand), -300, 300);
        st.ball.vy = -randRange(270, 340, rand);
        st.ball.duration = Math.min(BALL_DURATION_MS / 1000 + 2.5, st.ball.duration + 1.2);
        emitBurst(st.ball.x, st.ball.y, 8, st.ball.r);
        setMood('pet-play-happy', 700);
        return true;
      }
      for (let i = st.bubbles.length - 1; i >= 0; i--) {
        const b = st.bubbles[i];
        if (b && b.alive && Math.hypot(x - b.x, y - b.y) <= b.r + 30) {
          b.alive = false;
          st.bubblePauseLeft = 0.65;
          st.bubblePaused = true;
          emitBurst(b.x, b.y, 8, b.r);
          setMood('pet-play-happy', 700);
          if (!st.bubbles.some(item => item && item.alive)) {
            st.bubbles = [];
            st.bubblePauseLeft = 0;
            st.bubblePaused = false;
          }
          return true;
        }
      }
      if (st.firefly && !st.firefly.caught && Math.hypot(x - st.firefly.x, y - st.firefly.y) <= 46) {
        st.firefly.caught = true;
        emitBurst(st.firefly.x, st.firefly.y, 10, 26);
        setMood('pet-play-happy', 1000);
        return true;
      }
      return false;
    }

    function onPointerDown(e) {
      clearTimer('hitResetTimer');
      st.hitHandled = false;
      if (!e || st.destroyed) return;
      if (st.hudRevealed && e.target && typeof e.target.closest === 'function' && e.target.closest('.top, .controls')) {
        st.hudPointerActive = true;
        resetHudTimer();
      } else {
        st.hudPointerActive = false;
      }
      if (hasActiveVisuals() && hitTest(e.clientX, e.clientY)) {
        st.hitHandled = true;
      }
    }

    function onPointerUp() {
      if (st.destroyed) return;
      if (st.hudPointerActive) {
        st.hudPointerActive = false;
        if (st.hudRevealed) resetHudTimer();
      }
      if (st.hitHandled) {
        clearTimer('hitResetTimer');
        st.hitResetTimer = scheduleTimer(() => {
          st.hitResetTimer = null;
          st.hitHandled = false;
        }, 0);
      }
    }

    function onPointerCancel() {
      if (st.destroyed) return;
      if (st.hudPointerActive) {
        st.hudPointerActive = false;
        if (st.hudRevealed) resetHudTimer();
      }
      clearTimer('hitResetTimer');
      st.hitHandled = false;
    }

    function onClick(e) {
      clearTimer('hitResetTimer');
      if (st.hitHandled) {
        st.hitHandled = false;
        return;
      }
      if (!e || st.destroyed) return;
      updateScreenWakeGuard();
      if (nowFn() < st.wakeGuardUntil) return;
      if (st.hudRevealed && e.target && typeof e.target.closest === 'function') {
        if (e.target.closest('.top, .controls')) {
          resetHudTimer();
          return;
        }
      }
      if (shouldToggleHudOnTarget(e.target, doc)) toggleHud();
    }

    function sync(clientState) {
      if (st.destroyed) return;
      updateScreenWakeGuard();
      const micOff = Boolean(body && body.classList && body.classList.contains('mic-off'));
      const screenOff = Boolean(body && body.classList && body.classList.contains('screen-off'));
      if (micOff || screenOff) {
        hideHud();
        yieldNow(false);
        return;
      }
      if (clientState !== 'idle' || isBlocked(doc)) {
        yieldNow(false);
        if (st.hudRevealed) {
          if (hasBlockingModal(doc)) clearTimer('hudTimer');
          else if (st.hudTimer === null) resetHudTimer();
        }
        return;
      }
      if (st.hudRevealed && st.hudTimer === null) resetHudTimer();
      if (!st.activeMode && st.playTimer === null) scheduleNext();
      ensureRestPulses();
    }

    function onDomMutation() {
      const key = domSnapshotKey(doc);
      if (key === st.lastMutationKey) return;
      st.lastMutationKey = key;
      updateScreenWakeGuard();
      const state = (body && body.dataset && body.dataset.state) || 'idle';
      if (hasBlockingModal(doc)) {
        if (st.hudRevealed) clearTimer('hudTimer');
        yieldNow(false);
        return;
      }
      sync(state);
    }

    function attach() {
      st.destroyed = false;
      syncViewport();
      st.pool = createDomPool(doc);
      if (doc && typeof doc.addEventListener === 'function' && !st.onVis) {
        st.onVis = () => sync((body && body.dataset && body.dataset.state) || 'idle');
        doc.addEventListener('pointerdown', onPointerDown);
        doc.addEventListener('pointerup', onPointerUp);
        doc.addEventListener('pointercancel', onPointerCancel);
        doc.addEventListener('click', onClick);
        doc.addEventListener('visibilitychange', st.onVis);
      }
      if (typeof window !== 'undefined' && typeof window.addEventListener === 'function' && !st.onResize) {
        st.onResize = () => syncViewport();
        window.addEventListener('resize', st.onResize);
      }
      if (typeof MutationObserver === 'function' && body && !st.observer) {
        st.observer = new MutationObserver(onDomMutation);
        st.observer.observe(body, { attributes: true, attributeFilter: ['data-state', 'data-mode', 'class'] });
        ['sheet', 'settings', 'wifi', 'airSheet', 'powerOff'].forEach(id => {
          const el = doc.getElementById && doc.getElementById(id);
          if (el) st.observer.observe(el, { attributes: true, attributeFilter: ['class'] });
        });
      }
      sync((body && body.dataset && body.dataset.state) || 'idle');
    }

    function destroy() {
      st.destroyed = true;
      clearTimer('hitResetTimer');
      st.hitHandled = false;
      hideHud();
      yieldNow(false);
      if (doc && typeof doc.removeEventListener === 'function') {
        doc.removeEventListener('pointerdown', onPointerDown);
        doc.removeEventListener('pointerup', onPointerUp);
        doc.removeEventListener('pointercancel', onPointerCancel);
        doc.removeEventListener('click', onClick);
        if (st.onVis) {
          doc.removeEventListener('visibilitychange', st.onVis);
          st.onVis = null;
        }
      }
      if (typeof window !== 'undefined' && typeof window.removeEventListener === 'function' && st.onResize) {
        window.removeEventListener('resize', st.onResize);
        st.onResize = null;
      }
      if (st.observer) {
        if (typeof st.observer.disconnect === 'function') st.observer.disconnect();
        st.observer = null;
      }
      if (st.pool && st.pool.layer) st.pool.layer.textContent = '';
      st.pool = null;
    }

    function getState() {
      return {
        hudRevealed: st.hudRevealed,
        activeMode: st.activeMode,
        lastMode: st.lastMode,
        microMode: st.microMode,
        rafActive: st.rafId !== 0,
        hasBall: Boolean(st.ball),
        bubbleCount: st.bubbles.filter(b => b && b.alive).length,
        bubblePaused: st.bubblePaused,
        hasFirefly: Boolean(st.firefly && !st.firefly.caught),
        sparkleCount: st.sparkles.filter(Boolean).length,
        hasPlayTimer: st.playTimer !== null,
        hasBlinkTimer: st.blinkTimer !== null,
        hasMicroTimer: st.microTimer !== null,
        hasHudTimer: st.hudTimer !== null,
      };
    }

    return {
      attach, destroy, sync, yieldNow, triggerPlay: startPlayMode, triggerPulse,
      revealHud, hideHud, toggleHud, hitTest, onPointerDown, onPointerUp, onPointerCancel, onClick, getState,
    };
  }

  if (typeof window !== 'undefined' && typeof document !== 'undefined') {
    const petPlay = createPetPlay(document);
    petPlay.attach();
    window.PetPlay = petPlay;
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
      HUD_AUTO_HIDE_MS,
      BLINK_MIN_MS,
      BLINK_MAX_MS,
      MICRO_MIN_MS,
      MICRO_MAX_MS,
      BUBBLE_DURATION_MS,
      BUBBLE_TRACK_BOUNDS,
      ROLL_DURATION_MS,
      YAWN_DURATION_MS,
      FRAME_MIN_MS,
      PLAY_MODES,
      MICRO_MODES,
      readOrbAnchor,
      samplePlayWaitMs,
      sampleBlinkWaitMs,
      sampleMicroWaitMs,
      pickNextPlayMode,
      getThemePalette,
      isBlocked,
      shouldToggleHudOnTarget,
      createPetPlay,
    };
  }
})();
