// M2-3: Autonomous idle yard life (slow look-around, yard roam, chip nudge, mic sniff, 0ms yield).
(() => {
  const FIRST_WAIT_MIN_MS = 5200;
  const FIRST_WAIT_MAX_MS = 6800;
  const NEXT_WAIT_MIN_MS = 10000;
  const NEXT_WAIT_MAX_MS = 16000;
  const LOOK_MOVE_MS = 1450;
  const SWEEP_MOVE_MS = 1750;
  const HOLD_MIN_MS = 2500;
  const HOLD_MAX_MS = 3500;
  const SETTLE_MS = 1150;
  const ROAM_MS = 5400;
  const NUDGE_MS = 3800;
  const NUDGE_HIT_MS = 1550;
  const NUDGE_FX_MS = 950;
  const SNIFF_MS = 4200;
  const SNIFF_HIT_MS = 1250;
  const SNIFF_FX_MS = 1850;
  const STRETCH_MS = 2200;
  const HOLD_LOCK_MAX_MS = 4500;
  const TWO_STEP_PROB = 0.4;
  const CURIOUS_PROB = 0.45;

  const IDLE_CLASSES = [
    'pet-idle-look', 'pet-idle-sweep', 'pet-idle-curious', 'pet-idle-settle',
    'pet-idle-roam', 'pet-idle-nudge', 'pet-idle-sniff', 'pet-idle-stretch',
  ];
  const BLOCKING_SELECTORS = ['#mode-daily[hidden]', '#sheet.on', '#settings.on', '#wifi.on', '#powerOff.on', 'body.ringing'];
  const TOUCH_MOOD_PREFIXES = [
    'pet-bounce', 'pet-wink', 'pet-dodge', 'pet-dizzy',
    'pet-shy', 'pet-tickle', 'pet-happy', 'pet-nuzzle', 'pet-hop', 'pet-starry',
  ];
  const SLEEP_BLOCK_CLASSES = [
    'pet-sleeping', 'pet-waking', 'pet-playing',
    'pet-play-roll', 'pet-play-yawn',
  ];

  const IDLE_LOOK_POSES = [
    { id: 'look-left', side: 'l', ox: -36, oy: -6, or: -6, fx: -14, fy: 1, fr: -2, px: -3.5, py: 0 },
    { id: 'look-right', side: 'r', ox: 36, oy: -6, or: 6, fx: 14, fy: 1, fr: 2, px: 3.5, py: 0 },
    { id: 'look-up-left', side: 'l', ox: -24, oy: -18, or: -5, fx: -11, fy: -10, fr: -2, px: -2.5, py: -2.5 },
    { id: 'look-up-right', side: 'r', ox: 24, oy: -18, or: 5, fx: 11, fy: -10, fr: 2, px: 2.5, py: -2.5 },
    { id: 'look-down-left', side: 'l', ox: -26, oy: 14, or: -5, fx: -11, fy: 9, fr: -2, px: -2.5, py: 2.5 },
    { id: 'look-down-right', side: 'r', ox: 26, oy: 14, or: 5, fx: 11, fy: 9, fr: 2, px: 2.5, py: 2.5 },
  ];

  const ACTION_WEIGHTS = [
    { name: 'roam', weight: 16, needsChips: false },
    { name: 'look', weight: 20, needsChips: false },
    { name: 'nudge_bubble', weight: 22, needsChips: true },
    { name: 'sniff_mic', weight: 26, needsChips: false },
    { name: 'stretch', weight: 16, needsChips: false },
  ];

  const IDLE_VAR_KEYS = [
    '--idle-ox', '--idle-oy', '--idle-or',
    '--idle-fx', '--idle-fy', '--idle-fr',
    '--idle-px', '--idle-py',
    '--act-x', '--act-y', '--act-r1', '--act-r2',
    '--roam-x1', '--roam-y1', '--roam-r1',
    '--roam-x2', '--roam-y2', '--roam-r2',
    '--roam-x3', '--roam-y3', '--roam-r3',
    '--roam-x4', '--roam-y4', '--roam-r4',
  ];

  function randomInRange(min, max, rand = Math.random) {
    const r = typeof rand === 'function' ? rand() : Math.random();
    const clamped = Math.max(0, Math.min(0.999999, r));
    return Math.round(min + (max - min) * clamped);
  }

  function clampNum(val, min, max) {
    return Math.max(min, Math.min(max, val));
  }

  function sampleWaitMs(isColdStart, rand = Math.random) {
    return isColdStart
      ? randomInRange(FIRST_WAIT_MIN_MS, FIRST_WAIT_MAX_MS, rand)
      : randomInRange(NEXT_WAIT_MIN_MS, NEXT_WAIT_MAX_MS, rand);
  }

  function sampleHoldMs(rand = Math.random) {
    return randomInRange(HOLD_MIN_MS, HOLD_MAX_MS, rand);
  }

  function jitterPose(base, rand = Math.random) {
    const jx = randomInRange(-5, 5, rand);
    const jy = randomInRange(-4, 4, rand);
    const jr = randomInRange(-1, 1, rand);
    return {
      id: base.id,
      side: base.side,
      ox: clampNum(base.ox + jx, -48, 48),
      oy: clampNum(base.oy + jy, -26, 22),
      or: clampNum(base.or + jr, -7.5, 7.5),
      fx: clampNum(base.fx + Math.round(jx * 0.4), -18, 18),
      fy: clampNum(base.fy + Math.round(jy * 0.4), -13, 12),
      fr: clampNum(base.fr, -3, 3),
      px: base.px,
      py: base.py,
    };
  }

  function pickNextPose(lastId, rand = Math.random, requiredSide = '') {
    let pool = IDLE_LOOK_POSES.filter(p => p.id !== lastId);
    if (requiredSide) {
      const sided = pool.filter(p => p.side === requiredSide);
      if (sided.length) pool = sided;
    }
    const idx = randomInRange(0, pool.length - 1, rand);
    return jitterPose(pool[idx] || IDLE_LOOK_POSES[0], rand);
  }

  function buildLookPlan(lastId, rand = Math.random) {
    const first = pickNextPose(lastId, rand, '');
    const steps = [{ pose: first, moveMs: LOOK_MOVE_MS, holdMs: sampleHoldMs(rand), sweep: false }];
    const r = typeof rand === 'function' ? rand() : Math.random();
    if (r < TWO_STEP_PROB) {
      const oppSide = first.side === 'l' ? 'r' : 'l';
      const second = pickNextPose(first.id, rand, oppSide);
      steps.push({ pose: second, moveMs: SWEEP_MOVE_MS, holdMs: sampleHoldMs(rand), sweep: true });
    }
    const cr = typeof rand === 'function' ? rand() : Math.random();
    return { steps, curious: cr < CURIOUS_PROB };
  }

  function generateRoamWaypoints(rand = Math.random) {
    const quadrants = [
      [-1, -1], [1, -1], [-1, 1], [1, 1],
    ];
    const startShift = randomInRange(0, 3, rand);
    return [0, 1, 2, 3].map(i => {
      const [sx, sy] = quadrants[(i + startShift) % 4];
      return {
        x: sx * randomInRange(95, 200, rand),
        y: sy < 0 ? -randomInRange(14, 46, rand) : randomInRange(14, 62, rand),
        rot: (i % 2 === 0 ? -1 : 1) * randomInRange(2, 4, rand),
      };
    });
  }

  function pickNextAction(lastAction, hasChips, rand = Math.random) {
    let pool = ACTION_WEIGHTS.filter(a => (hasChips || !a.needsChips) && a.name !== lastAction);
    if (!pool.length) pool = ACTION_WEIGHTS.filter(a => !a.needsChips);
    const total = pool.reduce((sum, a) => sum + a.weight, 0);
    const r = (typeof rand === 'function' ? rand() : Math.random()) * total;
    let acc = 0;
    for (const item of pool) {
      acc += item.weight;
      if (r < acc) return item.name;
    }
    return pool[0].name;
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

  function hasBlockingFlag(doc) {
    const playActive = typeof window !== 'undefined' && window.PetPlay
      && typeof window.PetPlay.getState === 'function' && Boolean(window.PetPlay.getState().activeMode);
    return playActive
      || BLOCKING_SELECTORS.some(sel => Boolean(doc.querySelector(sel)))
      || doc.body.classList.contains('screen-off')
      || TOUCH_MOOD_PREFIXES.some(cls => doc.body.classList.contains(cls))
      || SLEEP_BLOCK_CLASSES.some(cls => doc.body.classList.contains(cls));
  }

  function domSnapshotKey(doc) {
    if (!doc || !doc.body) return '';
    const b = doc.body;
    const cl = b.classList;
    const rootStill = Boolean(doc.documentElement && doc.documentElement.classList && doc.documentElement.classList.contains('still'));
    return [
      (b.dataset && b.dataset.state) || 'idle',
      cl && cl.contains('mic-off') ? 1 : 0,
      cl && cl.contains('screen-off') ? 1 : 0,
      rootStill ? 1 : 0,
      hasBlockingFlag(doc) ? 1 : 0,
    ].join('|');
  }

  function canStartIdle(doc) {
    if (!doc || !doc.body) return false;
    const root = doc.documentElement;
    if (root && root.classList && root.classList.contains('still')) return false;
    const state = doc.body.dataset ? doc.body.dataset.state : '';
    if (state !== 'idle' || doc.body.classList.contains('mic-off')) return false;
    return !hasBlockingFlag(doc);
  }

  function setVars(body, pairs) {
    if (!body || !body.style || typeof body.style.setProperty !== 'function') return;
    pairs.forEach(([k, v]) => body.style.setProperty(k, v));
  }

  function setIdlePoseVars(body, pose) {
    setVars(body, [
      ['--idle-ox', `${pose.ox}px`], ['--idle-oy', `${pose.oy}px`], ['--idle-or', `${pose.or}deg`],
      ['--idle-fx', `${pose.fx}px`], ['--idle-fy', `${pose.fy}px`], ['--idle-fr', `${pose.fr}deg`],
      ['--idle-px', `${pose.px}px`], ['--idle-py', `${pose.py}px`],
    ]);
  }

  function setRoamVars(body, waypoints) {
    const pairs = [];
    waypoints.forEach((pt, idx) => {
      const n = idx + 1;
      pairs.push([`--roam-x${n}`, `${pt.x}px`], [`--roam-y${n}`, `${pt.y}px`], [`--roam-r${n}`, `${pt.rot}deg`]);
    });
    setVars(body, pairs);
  }

  function captureIdleTransform(doc, id) {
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

  function glideIdleBack(el, doc, opts) {
    if (!el || !el.style) return;
    const body = doc && doc.body;
    const frozen = Boolean(body && body.classList && body.classList.contains('screen-off'));
    const raf = opts && opts.rafFn;
    if ((opts && opts.immediate) || frozen || !raf) {
      el._idleGlideSeq = (el._idleGlideSeq || 0) + 1;
      if (el._idleGlideTimer && opts && opts.cancelTimer) { opts.cancelTimer(el._idleGlideTimer); el._idleGlideTimer = null; }
      el.style.transition = '';
      el.style.transform = '';
      return;
    }
    const seq = (el._idleGlideSeq = (el._idleGlideSeq || 0) + 1);
    raf(() => {
      if (el._idleGlideSeq !== seq || !el.style) return;
      if (body && body.classList && body.classList.contains('screen-off')) {
        el.style.transition = '';
        el.style.transform = '';
        return;
      }
      el.style.transition = 'transform 0.45s cubic-bezier(0.22, 1, 0.36, 1)';
      raf(() => {
        if (el._idleGlideSeq !== seq || !el.style) return;
        if (body && body.classList && body.classList.contains('screen-off')) {
          el.style.transition = '';
          el.style.transform = '';
          return;
        }
        const state = body && body.dataset ? body.dataset.state : '';
        el.style.transform = (el.id === 'face' && state === 'thinking') ? '' : 'none';
        if (opts && opts.scheduleTimer) {
          if (el._idleGlideTimer && opts.cancelTimer) opts.cancelTimer(el._idleGlideTimer);
          el._idleGlideTimer = opts.scheduleTimer(() => {
            if (el._idleGlideSeq !== seq || !el.style) return;
            el._idleGlideTimer = null;
            el.style.transition = '';
            el.style.transform = '';
          }, 470);
        }
      });
    });
  }

  function hasIdleVisuals(body) {
    return Boolean(body && body.classList && IDLE_CLASSES.some(c => body.classList.contains(c)));
  }

  function clearIdleVisuals(body, opts = {}) {
    if (!body) return;
    const doc = opts.doc;
    const active = Boolean(opts.force || opts.hadActive || hasIdleVisuals(body));
    if (!active) {
      if (opts.immediate && doc && doc.getElementById) {
        ['orb', 'face'].forEach(id => {
          const el = doc.getElementById(id);
          if (el && el._idleGlideTimer) {
            glideIdleBack(el, doc, { immediate: true, cancelTimer: opts.cancelTimer });
          }
        });
      }
      if (body.style && typeof body.style.removeProperty === 'function') {
        const getProp = typeof body.style.getPropertyValue === 'function' ? k => body.style.getPropertyValue(k) : null;
        IDLE_VAR_KEYS.forEach(k => {
          if (!getProp || getProp(k)) body.style.removeProperty(k);
        });
      }
      return;
    }
    const capture = Boolean(doc && !opts.immediate);
    const orb = capture ? captureIdleTransform(doc, 'orb') : null;
    const face = capture ? captureIdleTransform(doc, 'face') : null;
    removeClass(body, ...IDLE_CLASSES);
    if (capture) {
      glideIdleBack(orb, doc, opts);
      glideIdleBack(face, doc, opts);
    } else if (doc) {
      glideIdleBack(doc.getElementById && doc.getElementById('orb'), doc, { immediate: true, cancelTimer: opts.cancelTimer });
      glideIdleBack(doc.getElementById && doc.getElementById('face'), doc, { immediate: true, cancelTimer: opts.cancelTimer });
    }
    if (body.style && typeof body.style.removeProperty === 'function') {
      const getProp = typeof body.style.getPropertyValue === 'function' ? k => body.style.getPropertyValue(k) : null;
      IDLE_VAR_KEYS.forEach(k => {
        if (!getProp || getProp(k)) body.style.removeProperty(k);
      });
    }
  }

  function visibleChips(doc) {
    if (!doc || !doc.body || doc.body.classList.contains('has-subtitle')) return [];
    if (typeof doc.querySelectorAll !== 'function') return [];
    return Array.from(doc.querySelectorAll('#chips .chip'));
  }

  function isMicVisible(doc) {
    const mic = doc && doc.getElementById ? doc.getElementById('btnMic') : null;
    if (!mic || !doc.body) return false;
    const cl = doc.body.classList;
    const state = doc.body.dataset ? doc.body.dataset.state : '';
    if (state === 'idle' && cl && !cl.contains('hud-revealed') && !cl.contains('mic-off')) {
      return false;
    }
    if (typeof window !== 'undefined' && typeof window.getComputedStyle === 'function') {
      try {
        const cs = window.getComputedStyle(mic);
        if (cs && (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) <= 0.05)) {
          return false;
        }
      } catch (_e) { /* ignore mock DOM style errors */ }
    }
    if (typeof mic.getBoundingClientRect === 'function') {
      const r = mic.getBoundingClientRect();
      if (!r || r.width <= 0 || r.height <= 0) return false;
    }
    return true;
  }

  function baseCoreBounds(doc) {
    const stage = doc.querySelector ? doc.querySelector('.stage') : null;
    const orb = doc.getElementById('orb');
    const core = doc.getElementById('core');
    if (stage && orb && core && typeof stage.getBoundingClientRect === 'function' && orb.offsetWidth) {
      const sr = stage.getBoundingClientRect();
      const cx = sr.left + orb.offsetLeft + orb.offsetWidth / 2;
      const cy = sr.top + orb.offsetTop + orb.offsetHeight / 2;
      return { cx, bottom: cy + (core.offsetHeight || 224) / 2 };
    }
    if (!core || typeof core.getBoundingClientRect !== 'function') return null;
    const cr = core.getBoundingClientRect();
    return cr.width ? { cx: cr.left + cr.width / 2, bottom: cr.bottom } : null;
  }

  function computeRectDelta(doc, targetEl, fallback) {
    const base = doc && doc.getElementById ? baseCoreBounds(doc) : null;
    if (!base || !targetEl || typeof targetEl.getBoundingClientRect !== 'function') {
      return fallback;
    }
    const tr = targetEl.getBoundingClientRect();
    if (!tr.width) return fallback;
    const dx = Math.round((tr.left + tr.width / 2) - base.cx);
    const dy = Math.round(tr.top - base.bottom + fallback.overlap);
    return {
      x: clampNum(dx, -280, 280),
      y: clampNum(dy, 90, 325),
    };
  }

  function createPetIdle(doc, options = {}) {
    const body = doc && doc.body;
    const rand = options.rand || Math.random;
    const scheduleTimer = options.setTimeout || setTimeout;
    const cancelTimer = options.clearTimeout || clearTimeout;
    const nowFn = options.now || Date.now;
    const rafFn = options.requestAnimationFrame || (typeof requestAnimationFrame === 'function' ? requestAnimationFrame : null);

    const st = {
      phase: 'stopped',
      timer: null,
      fxTimer: null,
      fxCleanTimer: null,
      activeAction: '',
      lastAction: '',
      lastPoseId: '',
      currentPose: null,
      currentHoldMs: 0,
      lastRoamPath: null,
      activeNudgeEl: null,
      coldStart: true,
      holdUntil: 0,
      lastMutationKey: '',
      observer: null,
    };

    function clearTimers() {
      ['timer', 'fxTimer', 'fxCleanTimer'].forEach(k => {
        if (st[k] !== null) {
          cancelTimer(st[k]);
          st[k] = null;
        }
      });
    }

    function clearExternalFx() {
      removeClass(st.activeNudgeEl, 'nudge-feedback');
      st.activeNudgeEl = null;
      const ring = doc && doc.getElementById ? doc.getElementById('micRing') : null;
      removeClass(ring, 'mic-resonance');
      const mic = doc && doc.getElementById ? doc.getElementById('btnMic') : null;
      removeClass(mic, 'mic-nudge-glow');
    }

    function isBlocked() {
      return st.holdUntil > nowFn() || !canStartIdle(doc);
    }

    function yieldNow(markCold = true) {
      const hadActive = Boolean(st.activeAction || hasIdleVisuals(body));
      clearTimers();
      clearExternalFx();
      clearIdleVisuals(body, { doc, hadActive, rafFn, scheduleTimer, cancelTimer });
      st.activeAction = '';
      st.currentPose = null;
      st.currentHoldMs = 0;
      if (markCold) st.coldStart = true;
      st.phase = 'yielded';
    }

    function scheduleNext(isCold) {
      clearTimers();
      if (isBlocked()) {
        st.phase = 'paused';
        return;
      }
      st.phase = 'waiting';
      st.timer = scheduleTimer(() => {
        st.timer = null;
        startNextAction();
      }, sampleWaitMs(isCold, rand));
    }

    function finishAction() {
      clearExternalFx();
      clearIdleVisuals(body, { doc, rafFn, scheduleTimer, cancelTimer });
      st.activeAction = '';
      st.currentPose = null;
      st.currentHoldMs = 0;
      st.coldStart = false;
      scheduleNext(false);
    }

    function enterSettle() {
      if (isBlocked()) return yieldNow(true);
      st.phase = 'settling';
      clearIdleVisuals(body, { doc, immediate: true, cancelTimer });
      addClass(body, 'pet-idle-settle');
      st.timer = scheduleTimer(() => {
        st.timer = null;
        finishAction();
      }, SETTLE_MS);
    }

    function runLookStep(plan, idx) {
      if (isBlocked()) return yieldNow(true);
      if (idx >= plan.steps.length) return enterSettle();
      const step = plan.steps[idx];
      st.lastPoseId = step.pose.id;
      st.currentPose = step.pose;
      st.currentHoldMs = step.holdMs;
      st.phase = 'looking';
      clearIdleVisuals(body, { doc, immediate: true, cancelTimer });
      setIdlePoseVars(body, step.pose);
      addClass(body, 'pet-idle-look');
      if (step.sweep) addClass(body, 'pet-idle-sweep');
      if (plan.curious) addClass(body, 'pet-idle-curious');
      st.timer = scheduleTimer(() => {
        st.timer = null;
        st.phase = 'holding';
        st.timer = scheduleTimer(() => {
          st.timer = null;
          runLookStep(plan, idx + 1);
        }, step.holdMs);
      }, step.moveMs);
    }

    function startRoam() {
      const waypoints = generateRoamWaypoints(rand);
      st.lastRoamPath = waypoints;
      st.phase = 'roaming';
      clearIdleVisuals(body, { doc, immediate: true, cancelTimer });
      setRoamVars(body, waypoints);
      if (body && body.classList) body.classList.add('pet-idle-roam');
      st.timer = scheduleTimer(() => {
        st.timer = null;
        finishAction();
      }, ROAM_MS);
    }

    function startNudgeBubble() {
      const chips = visibleChips(doc);
      if (!chips.length) return startRoam();
      const targetChip = chips[randomInRange(0, chips.length - 1, rand)];
      const delta = computeRectDelta(doc, targetChip, { x: -42, y: 215, overlap: 12 });
      const leanDir = delta.x < 0 ? -1 : 1;
      st.phase = 'nudging';
      clearIdleVisuals(body, { doc, immediate: true, cancelTimer });
      setVars(body, [
        ['--act-x', `${delta.x}px`], ['--act-y', `${delta.y}px`],
        ['--act-r1', `${leanDir * 4}deg`], ['--act-r2', `${-leanDir * 6}deg`],
      ]);
      if (body && body.classList) body.classList.add('pet-idle-nudge');
      st.fxTimer = scheduleTimer(() => {
        st.fxTimer = null;
        if (!isBlocked() && targetChip.classList) {
          targetChip.classList.add('nudge-feedback');
          st.activeNudgeEl = targetChip;
          st.fxCleanTimer = scheduleTimer(() => {
            st.fxCleanTimer = null;
            clearExternalFx();
          }, NUDGE_FX_MS);
        }
      }, NUDGE_HIT_MS);
      st.timer = scheduleTimer(() => {
        st.timer = null;
        finishAction();
      }, NUDGE_MS);
    }

    function startSniffMic() {
      if (!isMicVisible(doc)) {
        st.activeAction = 'roam';
        st.lastAction = 'roam';
        return startRoam();
      }
      const mic = doc && doc.getElementById ? doc.getElementById('btnMic') : null;
      const ring = doc && doc.getElementById ? doc.getElementById('micRing') : null;
      const delta = computeRectDelta(doc, mic, { x: 0, y: 270, overlap: 14 });
      st.phase = 'sniffing';
      clearIdleVisuals(body, { doc, immediate: true, cancelTimer });
      setVars(body, [['--act-x', `${delta.x}px`], ['--act-y', `${delta.y}px`]]);
      if (body && body.classList) body.classList.add('pet-idle-sniff');
      st.fxTimer = scheduleTimer(() => {
        st.fxTimer = null;
        if (!isBlocked()) {
          if (ring && ring.classList) ring.classList.add('mic-resonance');
          if (mic && mic.classList) mic.classList.add('mic-nudge-glow');
          st.fxCleanTimer = scheduleTimer(() => {
            st.fxCleanTimer = null;
            clearExternalFx();
          }, SNIFF_FX_MS);
        }
      }, SNIFF_HIT_MS);
      st.timer = scheduleTimer(() => {
        st.timer = null;
        finishAction();
      }, SNIFF_MS);
    }

    function startStretch() {
      st.phase = 'stretching';
      clearIdleVisuals(body, { doc, immediate: true, cancelTimer });
      if (body && body.classList) body.classList.add('pet-idle-stretch');
      st.timer = scheduleTimer(() => {
        st.timer = null;
        finishAction();
      }, STRETCH_MS);
    }

    function dispatchAction(actionName) {
      st.activeAction = actionName;
      st.lastAction = actionName;
      if (actionName === 'roam') return startRoam();
      if (actionName === 'nudge_bubble') return startNudgeBubble();
      if (actionName === 'sniff_mic') return startSniffMic();
      if (actionName === 'stretch') return startStretch();
      return runLookStep(buildLookPlan(st.lastPoseId, rand), 0);
    }

    function startNextAction() {
      if (isBlocked()) return yieldNow(true);
      st.coldStart = false;
      const playShell = typeof window !== 'undefined' && Boolean(window.PetPlay);
      const chipsHidden = playShell && body && body.classList
        && body.dataset && body.dataset.state === 'idle' && !body.classList.contains('mic-off');
      const hasChips = !chipsHidden && visibleChips(doc).length > 0;
      const micVisible = isMicVisible(doc);
      let actionName = pickNextAction(st.lastAction, hasChips, rand);
      if (!micVisible && actionName === 'sniff_mic') {
        actionName = st.lastAction === 'roam' ? 'look' : 'roam';
      }
      dispatchAction(actionName);
    }

    function sync(clientState) {
      if (clientState !== 'idle' || isBlocked()) {
        yieldNow(true);
        return;
      }
      if (st.phase === 'stopped' || st.phase === 'yielded' || st.phase === 'paused') {
        scheduleNext(st.coldStart);
      }
    }

    function noteInteraction(held = false) {
      st.holdUntil = held ? (nowFn() + HOLD_LOCK_MAX_MS) : 0;
      yieldNow(true);
      if (!held && canStartIdle(doc)) {
        scheduleNext(true);
      }
    }

    function onDomMutation() {
      const key = domSnapshotKey(doc);
      if (key === st.lastMutationKey) return;
      st.lastMutationKey = key;
      if (!canStartIdle(doc)) {
        if (st.phase !== 'yielded' && st.phase !== 'stopped') yieldNow(true);
        return;
      }
      if (st.holdUntil <= nowFn() && (st.phase === 'yielded' || st.phase === 'paused')) {
        scheduleNext(true);
      }
    }

    function attach() {
      if (!doc || typeof doc.addEventListener !== 'function') return;
      doc.addEventListener('pointerdown', () => noteInteraction(true), { capture: true, passive: true });
      const release = () => noteInteraction(false);
      doc.addEventListener('pointerup', release, { capture: true, passive: true });
      doc.addEventListener('pointercancel', release, { capture: true, passive: true });
      if (typeof MutationObserver === 'function' && body) {
        st.observer = new MutationObserver(onDomMutation);
        st.observer.observe(body, { attributes: true, attributeFilter: ['data-state', 'data-mode', 'class'] });
        ['sheet', 'settings', 'wifi', 'powerOff'].forEach(id => {
          const el = doc.getElementById(id);
          if (el) st.observer.observe(el, { attributes: true, attributeFilter: ['class'] });
        });
      }
      sync(body && body.dataset ? body.dataset.state : 'idle');
    }

    function triggerAction(actionName = 'look') {
      if (!canStartIdle(doc)) return false;
      clearTimers();
      clearExternalFx();
      dispatchAction(actionName);
      return true;
    }

    function getState() {
      return {
        phase: st.phase,
        activeAction: st.activeAction,
        coldStart: st.coldStart,
        pointerHeld: st.holdUntil > nowFn(),
        lastPoseId: st.lastPoseId,
        currentPose: st.currentPose,
        currentHoldMs: st.currentHoldMs,
        lastRoamPath: st.lastRoamPath,
      };
    }

    return {
      attach, sync, noteInteraction, yieldNow, triggerAction,
      triggerLookOnce: () => triggerAction('look'), getState,
    };
  }

  if (typeof window !== 'undefined' && typeof document !== 'undefined') {
    const petIdle = createPetIdle(document);
    petIdle.attach();
    window.PetIdle = petIdle;
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
      FIRST_WAIT_MIN_MS,
      NEXT_WAIT_MIN_MS,
      NEXT_WAIT_MAX_MS,
      HOLD_MIN_MS,
      HOLD_MAX_MS,
      ROAM_MS,
      NUDGE_MS,
      SNIFF_MS,
      IDLE_LOOK_POSES,
      ACTION_WEIGHTS,
      randomInRange,
      sampleWaitMs,
      sampleHoldMs,
      pickNextPose,
      buildLookPlan,
      generateRoamWaypoints,
      pickNextAction,
      canStartIdle,
      createPetIdle,
    };
  }
})();
