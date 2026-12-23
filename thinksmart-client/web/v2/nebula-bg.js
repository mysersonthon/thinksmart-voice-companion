/**
 * Full-screen unified starfield particle pool & WebKitGTK GPU-composited 'Astra' controller.
 * 160 pre-allocated DOM stars across 1280x800 (142 word + 18 ambient), 0 rAF, 0 infinite animations:
 * dormant static sky -> 32ms commit + ~3.2s staggered gather -> 3.8s static hold -> ~2.6s scatter back.
 */
(() => {
  const SKY_ID = 'nebulaBg';
  const SCREEN_W = 1280;
  const SCREEN_H = 800;
  const WORD_TEXT = 'Astra';
  const WORD_BOX = { x: 180, y: 54, w: 920, h: 216 };
  const AMBIENT_COUNT = 18;
  const TOTAL_STARS = 160;

  const TIMING = {
    bootDelayMs: 1500,
    commitMs: 32,
    gatherMs: 3200,
    holdMs: 3800,
    disperseMs: 2600,
    yieldMs: 440,
    sparseIntervalMs: 26000,
    wakeCooldownMs: 12000,
  };

  const GLYPHS = {
    A: {
      w: 180,
      strokes: [
        { count: 14, segs: [{ kind: 'line', pts: [[0.06, 1.00], [0.50, 0.02]] }] },
        { count: 13, segs: [{ kind: 'line', pts: [[0.52, 0.07], [0.94, 1.00]] }] },
        { count: 6, segs: [{ kind: 'line', pts: [[0.28, 0.65], [0.72, 0.65]] }] },
      ],
    },
    s: {
      w: 128,
      strokes: [
        {
          count: 27,
          segs: [
            { kind: 'cubic', pts: [[0.82, 0.40], [0.68, 0.27], [0.20, 0.29], [0.20, 0.47]] },
            { kind: 'cubic', pts: [[0.20, 0.47], [0.20, 0.63], [0.84, 0.63], [0.84, 0.81]] },
            { kind: 'cubic', pts: [[0.84, 0.81], [0.84, 0.99], [0.28, 1.02], [0.15, 0.88]] },
          ],
        },
      ],
    },
    t: {
      w: 112,
      strokes: [
        {
          count: 17,
          segs: [
            { kind: 'line', pts: [[0.46, 0.08], [0.46, 0.80]] },
            { kind: 'cubic', pts: [[0.46, 0.80], [0.46, 0.97], [0.62, 1.00], [0.86, 0.94]] },
          ],
        },
        { count: 8, segs: [{ kind: 'line', pts: [[0.12, 0.34], [0.80, 0.34]] }] },
      ],
    },
    r: {
      w: 118,
      strokes: [
        { count: 12, segs: [{ kind: 'line', pts: [[0.24, 0.30], [0.24, 1.00]] }] },
        { count: 11, segs: [{ kind: 'cubic', pts: [[0.29, 0.48], [0.38, 0.29], [0.70, 0.27], [0.88, 0.38]] }] },
      ],
    },
    a: {
      w: 154,
      oval: { cx: 0.41, cy: 0.65, rx: 0.28, ry: 0.33, count: 22 },
      strokes: [
        {
          count: 12,
          segs: [
            { kind: 'line', pts: [[0.75, 0.32], [0.75, 0.78]] },
            { kind: 'cubic', pts: [[0.75, 0.78], [0.75, 0.91], [0.84, 0.97], [0.97, 1.00]] },
          ],
        },
      ],
    },
  };

  function lerp(a, b, t) {
    return a + (b - a) * t;
  }

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  function roundNum(v, scale = 10) {
    return Math.round(v * scale) / scale;
  }

  function makeRng(seed = 20261202) {
    let s = seed >>> 0;
    return () => {
      s = (s + 0x6d2b79f5) | 0;
      let t = Math.imul(s ^ (s >>> 15), 1 | s);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function evalCubicPoint(pts, t) {
    const u = 1 - t;
    const u2 = u * u;
    const t2 = t * t;
    const a = u2 * u;
    const b = 3 * u2 * t;
    const c = 3 * u * t2;
    const d = t2 * t;
    return [
      a * pts[0][0] + b * pts[1][0] + c * pts[2][0] + d * pts[3][0],
      a * pts[0][1] + b * pts[1][1] + c * pts[2][1] + d * pts[3][1],
    ];
  }

  function evalSegmentDense(seg, steps = 20) {
    if (seg.kind === 'line') return seg.pts.map(p => p.slice());
    const out = [];
    for (let i = 0; i <= steps; i++) out.push(evalCubicPoint(seg.pts, i / steps));
    return out;
  }

  function resamplePath(segs, count) {
    if (!segs.length || count <= 0) return [];
    const dense = [];
    for (const seg of segs) {
      const pts = evalSegmentDense(seg);
      for (let i = dense.length ? 1 : 0; i < pts.length; i++) dense.push(pts[i]);
    }
    if (dense.length <= 1 || count === 1) return [dense[0].slice()];
    const cum = [0];
    for (let i = 1; i < dense.length; i++) {
      cum.push(cum[i - 1] + Math.hypot(dense[i][0] - dense[i - 1][0], dense[i][1] - dense[i - 1][1]));
    }
    const total = cum[cum.length - 1] || 1;
    const out = [];
    for (let k = 0; k < count; k++) {
      const dist = (k / (count - 1)) * total;
      let seg = 0;
      while (seg < cum.length - 2 && cum[seg + 1] < dist) seg++;
      const f = (dist - cum[seg]) / (cum[seg + 1] - cum[seg] || 1);
      out.push([lerp(dense[seg][0], dense[seg + 1][0], f), lerp(dense[seg][1], dense[seg + 1][1], f)]);
    }
    return out;
  }

  function sampleOval(oval) {
    const out = [];
    for (let i = 0; i < oval.count; i++) {
      const ang = -0.25 * Math.PI + (i / oval.count) * Math.PI * 2;
      out.push([oval.cx + Math.cos(ang) * oval.rx, oval.cy + Math.sin(ang) * oval.ry]);
    }
    return out;
  }

  function buildWordTargets(word = WORD_TEXT) {
    const chars = Array.from(word).filter(ch => Boolean(GLYPHS[ch]));
    const gap = 56;
    const jitterRng = makeRng(20261203);
    const totalW = chars.reduce((acc, ch, i) => acc + GLYPHS[ch].w + (i > 0 ? gap : 0), 0);
    let cursorX = WORD_BOX.x + (WORD_BOX.w - totalW) * 0.5;
    const targets = [];

    for (let ci = 0; ci < chars.length; ci++) {
      const ch = chars[ci];
      const spec = GLYPHS[ch];
      const groups = spec.oval ? [sampleOval(spec.oval)] : [];
      for (const st of spec.strokes) groups.push(resamplePath(st.segs, st.count));
      for (const pts of groups) {
        for (const [nx, ny] of pts) {
          const jx = (jitterRng() * 2 - 1) * 1.1;
          const jy = (jitterRng() * 2 - 1) * 1.1;
          targets.push({
            letterIdx: ci,
            letter: ch,
            x: roundNum(cursorX + nx * spec.w + jx, 10),
            y: roundNum(WORD_BOX.y + ny * WORD_BOX.h + jy, 10),
          });
        }
      }
      cursorX += spec.w + gap;
    }
    return targets;
  }

  function isExcludedPoint(x, y) {
    if (x < 24 || x > SCREEN_W - 24 || y < 24 || y > SCREEN_H - 24) return true;
    if (Math.hypot(x - 640, y - 363) < 155) return true;
    if (x >= 530 && x <= 750 && y >= 551 && y <= 607) return true;
    return x > 858 && y < 76;
  }

  function isFarEnough(pts, x, y, minDist) {
    for (const p of pts) {
      if (Math.hypot(p.x - x, p.y - y) < minDist) return false;
    }
    return true;
  }

  function sampleSkyPoints(rng, count) {
    const pts = [];
    let guard = 0;
    while (pts.length < count && guard < 12000) {
      guard += 1;
      const x = roundNum(24 + rng() * (SCREEN_W - 48), 10);
      const y = roundNum(24 + rng() * (SCREEN_H - 48), 10);
      if (isExcludedPoint(x, y)) continue;
      const minDist = guard < 4000 ? 40 : guard < 8000 ? 24 : 0;
      if (minDist > 0 && !isFarEnough(pts, x, y, minDist)) continue;
      pts.push({ x, y });
    }
    return pts;
  }

  function pickAmbientDrift(rng, sx, sy) {
    for (let k = 0; k < 12; k++) {
      const ang = rng() * Math.PI * 2;
      const dist = 14 + rng() * 18;
      const tx = roundNum(sx + Math.cos(ang) * dist, 10);
      const ty = roundNum(sy + Math.sin(ang) * dist, 10);
      if (!isExcludedPoint(tx, ty)) return { tx, ty };
    }
    return { tx: sx, ty: sy };
  }

  function pickStarTier(idx) {
    const m = idx % 20;
    if (m === 0 || m === 10) return 'hero';
    if (m < 19 && m % 2 === 1) return 'mid';
    return 'dim';
  }

  function makeStarSpec(idx, skyPt, target, rng) {
    const tier = pickStarTier(idx);
    const isAmbient = !target;
    const drift = isAmbient ? pickAmbientDrift(rng, skyPt.x, skyPt.y) : null;
    const gatherDelay = Math.round(rng() * 500);
    const gatherDuration = Math.round(lerp(2400, Math.min(3100, TIMING.gatherMs - gatherDelay), rng()));
    const disperseDelay = Math.round(rng() * 400);
    const disperseDuration = Math.round(lerp(1800, Math.min(2200, TIMING.disperseMs - disperseDelay), rng()));
    const dormantScale = roundNum(tier === 'hero' ? lerp(0.72, 0.90, rng()) : lerp(0.70, 0.92, rng()), 100);
    const dormantOpacity = roundNum(
      tier === 'hero' ? lerp(0.56, 0.72, rng()) : tier === 'mid' ? lerp(0.46, 0.64, rng()) : lerp(0.38, 0.54, rng()),
      100,
    );
    const activeScale = isAmbient
      ? roundNum(Math.min(1.05, dormantScale * 1.08), 100)
      : roundNum(tier === 'hero' ? lerp(1.14, 1.28, rng()) : lerp(1.04, 1.20, rng()), 100);
    const activeOpacity = isAmbient
      ? roundNum(Math.min(0.82, dormantOpacity + 0.10), 100)
      : roundNum(
        tier === 'hero' ? lerp(0.88, 0.98, rng()) : tier === 'mid' ? lerp(0.82, 0.94, rng()) : lerp(0.76, 0.88, rng()),
        100,
      );

    return {
      idx,
      tier,
      isAmbient,
      letter: isAmbient ? '' : target.letter,
      sx: skyPt.x,
      sy: skyPt.y,
      tx: isAmbient ? drift.tx : target.x,
      ty: isAmbient ? drift.ty : target.y,
      dormantScale,
      dormantOpacity,
      activeScale,
      activeOpacity,
      gatherDelay,
      gatherDuration,
      disperseDelay,
      disperseDuration,
    };
  }

  function buildStarPool() {
    const rng = makeRng(20261202);
    const targets = buildWordTargets(WORD_TEXT);
    const skyPts = sampleSkyPoints(rng, TOTAL_STARS);
    const order = skyPts.map((_, i) => i);
    for (let i = order.length - 1; i > 0; i--) {
      const j = Math.floor(rng() * (i + 1));
      const tmp = order[i];
      order[i] = order[j];
      order[j] = tmp;
    }
    const stars = [];
    for (let i = 0; i < TOTAL_STARS; i++) {
      const skyPt = skyPts[order[i]];
      const target = i < targets.length ? targets[i] : null;
      stars.push(makeStarSpec(i, skyPt, target, rng));
    }
    return stars;
  }

  function addClass(el, cls) {
    if (el && el.classList && !el.classList.contains(cls)) el.classList.add(cls);
  }

  function removeClass(el, cls) {
    if (el && el.classList && el.classList.contains(cls)) el.classList.remove(cls);
  }

  function hasClass(el, cls) {
    return Boolean(el && el.classList && el.classList.contains(cls));
  }

  function readState(doc) {
    return (doc && doc.body && doc.body.dataset && doc.body.dataset.state) || 'idle';
  }

  function isNonDailyMode(doc) {
    const mode = doc && doc.body && doc.body.dataset && doc.body.dataset.mode;
    return Boolean(mode && mode !== 'daily');
  }

  function isHardPaused(doc, manualPause) {
    if (manualPause || !doc || !doc.body || doc.hidden || isNonDailyMode(doc)) return true;
    const b = doc.body;
    return hasClass(b, 'screen-off') || hasClass(b, 'is-blank') || hasClass(b, 'pet-sleeping') || hasClass(b, 'mic-off');
  }

  function isVoiceActive(doc) {
    return readState(doc) !== 'idle';
  }

  function isPausedState(doc, manualPause) {
    return isHardPaused(doc, manualPause) || isVoiceActive(doc);
  }

  function isStillMode(doc) {
    return Boolean(doc && hasClass(doc.documentElement, 'still'));
  }

  function isWordQueryActive(doc) {
    const search = doc && doc.defaultView && doc.defaultView.location && doc.defaultView.location.search;
    return Boolean(search && /[?&](?:word|astra)=1\b/i.test(search));
  }

  function setStyleVar(el, name, val) {
    if (el && el.style && typeof el.style.setProperty === 'function') {
      el.style.setProperty(name, val);
    }
  }

  function applyStarPose(starEls, stars, pose) {
    const isWord = pose === 'word';
    for (let i = 0; i < starEls.length; i++) {
      const el = starEls[i];
      const s = stars[i];
      if (!el || !el.style) continue;
      const x = isWord ? s.tx : s.sx;
      const y = isWord ? s.ty : s.sy;
      const scale = isWord ? s.activeScale : s.dormantScale;
      const opacity = isWord ? s.activeOpacity : s.dormantOpacity;
      el.style.transform = `translate3d(${x}px, ${y}px, 0) scale(${scale})`;
      el.style.opacity = String(opacity);
    }
  }

  function createStarNodes(doc, container, stars) {
    if (!doc || typeof doc.createElement !== 'function' || !container || typeof container.appendChild !== 'function') {
      return null;
    }
    container.textContent = '';
    const host = typeof doc.createDocumentFragment === 'function' ? doc.createDocumentFragment() : container;
    const starEls = [];
    for (const s of stars) {
      const span = doc.createElement('span');
      if (!span) return null;
      span.className = `astra-star astra-star--${s.tier}`;
      if (!span.style) span.style = {};
      setStyleVar(span, '--gd', `${s.gatherDuration}ms`);
      setStyleVar(span, '--gl', `${s.gatherDelay}ms`);
      setStyleVar(span, '--dd', `${s.disperseDuration}ms`);
      setStyleVar(span, '--dl', `${s.disperseDelay}ms`);
      starEls.push(span);
      host.appendChild(span);
    }
    if (host !== container) container.appendChild(host);
    applyStarPose(starEls, stars, 'dormant');
    return starEls;
  }

  function resolveClock(options) {
    const setFn = options.setTimeout;
    const clearFn = options.clearTimeout;
    const nowFn = options.now;
    return {
      setT: setFn ? (fn, ms) => setFn(fn, ms) : (fn, ms) => setTimeout(fn, ms),
      clearT: clearFn ? id => clearFn(id) : id => clearTimeout(id),
      now: nowFn ? () => nowFn() : () => (typeof performance !== 'undefined' ? performance.now() : Date.now()),
    };
  }

  function createNebulaBg(doc, options = {}) {
    const clock = resolveClock(options);
    const stars = buildStarPool();
    const st = {
      container: null,
      starEls: [],
      supported: false,
      paused: false,
      phase: 'dormant',
      commitTimer: null,
      phaseTimer: null,
      scheduleTimer: null,
      blend: 0,
      lastShowAt: -TIMING.wakeCooldownMs,
      lastClientState: 'idle',
      wasPaused: false,
      lastSnap: '',
      observer: null,
      onVis: null,
    };

    function clearTimer(key) {
      if (st[key] !== null) {
        clock.clearT(st[key]);
        st[key] = null;
      }
    }

    function setSkyMotion(mode) {
      if (!st.container) return;
      for (const cls of ['is-gather', 'is-disperse', 'is-yield']) {
        if (`is-${mode}` !== cls) removeClass(st.container, cls);
      }
      if (!mode) {
        removeClass(st.container, 'is-moving');
        return;
      }
      addClass(st.container, 'is-moving');
      addClass(st.container, `is-${mode}`);
    }

    function enterDormant(scheduleNextSparse = true) {
      clearTimer('commitTimer');
      clearTimer('phaseTimer');
      st.phase = 'dormant';
      st.blend = 0;
      removeClass(doc && doc.body, 'astra-active');
      setSkyMotion('');
      applyStarPose(st.starEls, stars, 'dormant');
      if (scheduleNextSparse && st.supported && !isPausedState(doc, st.paused) && !isStillMode(doc)) {
        scheduleSparse(TIMING.sparseIntervalMs);
      }
    }

    function scheduleSparse(delayMs) {
      clearTimer('scheduleTimer');
      if (!st.supported || isPausedState(doc, st.paused) || isStillMode(doc) || st.phase !== 'dormant') return;
      st.scheduleTimer = clock.setT(() => {
        st.scheduleTimer = null;
        if (!isPausedState(doc, st.paused) && st.phase === 'dormant') triggerWord(WORD_TEXT);
      }, delayMs);
    }

    function runTransitionPhase(phaseName, targetPose, durationMs, onComplete) {
      clearTimer('commitTimer');
      clearTimer('phaseTimer');
      st.phase = phaseName;
      setSkyMotion(phaseName);
      st.commitTimer = clock.setT(() => {
        st.commitTimer = null;
        if (!st.supported || st.phase !== phaseName) return;
        applyStarPose(st.starEls, stars, targetPose);
        st.blend = targetPose === 'word' ? 1 : 0;
        st.phaseTimer = clock.setT(() => {
          st.phaseTimer = null;
          if (st.phase === phaseName) onComplete();
        }, durationMs);
      }, TIMING.commitMs);
    }

    function beginHold() {
      clearTimer('commitTimer');
      clearTimer('phaseTimer');
      st.phase = 'hold';
      st.blend = 1;
      setSkyMotion('');
      applyStarPose(st.starEls, stars, 'word');
      st.phaseTimer = clock.setT(() => {
        st.phaseTimer = null;
        if (st.phase === 'hold') beginDisperse();
      }, TIMING.holdMs);
    }

    function beginDisperse() {
      runTransitionPhase('disperse', 'dormant', TIMING.disperseMs, () => enterDormant(true));
    }

    function beginYield() {
      removeClass(doc && doc.body, 'astra-active');
      runTransitionPhase('yield', 'dormant', TIMING.yieldMs, () => enterDormant(true));
    }

    function triggerWord(word = WORD_TEXT) {
      if (!st.supported || !word || String(word).toLowerCase() !== 'astra') return false;
      if (isPausedState(doc, st.paused)) {
        enterDormant(false);
        return false;
      }
      clearTimer('scheduleTimer');
      clearTimer('commitTimer');
      clearTimer('phaseTimer');
      st.lastShowAt = clock.now();

      if (isStillMode(doc)) {
        removeClass(doc && doc.body, 'astra-active');
        setSkyMotion('');
        st.phase = 'hold';
        st.blend = 1;
        applyStarPose(st.starEls, stars, 'word');
        return true;
      }

      addClass(doc && doc.body, 'astra-active');
      runTransitionPhase('gather', 'word', TIMING.gatherMs, beginHold);
      return true;
    }

    function isWordPhase() {
      return st.phase === 'gather' || st.phase === 'hold' || st.phase === 'disperse';
    }

    function sync(ui, shownState) {
      const nextState = shownState || readState(doc);
      const prevState = st.lastClientState;
      const wasPaused = st.wasPaused;
      const hardPaused = isHardPaused(doc, st.paused);
      const voicePaused = nextState !== 'idle';
      st.lastClientState = nextState;
      st.wasPaused = hardPaused || voicePaused;
      if (!st.supported) return;
      if (hardPaused) {
        clearTimer('scheduleTimer');
        enterDormant(false);
        return;
      }
      if (voicePaused) {
        clearTimer('scheduleTimer');
        removeClass(doc && doc.body, 'astra-active');
        if (isWordPhase()) beginYield();
        return;
      }
      if (isStillMode(doc)) {
        clearTimer('scheduleTimer');
        removeClass(doc && doc.body, 'astra-active');
        if (isWordQueryActive(doc)) triggerWord(WORD_TEXT);
        else if (st.phase !== 'dormant') enterDormant(false);
        return;
      }
      if ((prevState !== 'idle' || wasPaused) && st.phase === 'dormant') {
        const delay = clock.now() - st.lastShowAt >= TIMING.wakeCooldownMs
          ? TIMING.bootDelayMs
          : TIMING.sparseIntervalMs;
        scheduleSparse(delay);
        return;
      }
      if (st.phase === 'dormant' && st.scheduleTimer === null) {
        scheduleSparse(TIMING.sparseIntervalMs);
      }
    }

    function setPaused(flag) {
      st.paused = Boolean(flag);
      sync(null, null);
    }

    function onDomChange() {
      const b = doc && doc.body;
      const key = [
        readState(doc),
        b && b.dataset ? b.dataset.mode : 'daily',
        b && b.dataset ? b.dataset.role : 'dad',
        doc && doc.hidden ? 1 : 0,
        hasClass(b, 'screen-off') ? 1 : 0,
        hasClass(b, 'is-blank') ? 1 : 0,
        hasClass(b, 'pet-sleeping') ? 1 : 0,
        hasClass(b, 'mic-off') ? 1 : 0,
      ].join('|');
      if (key === st.lastSnap) return;
      st.lastSnap = key;
      sync(null, null);
    }

    function bindWatchers() {
      if (doc && typeof doc.addEventListener === 'function' && !st.onVis) {
        st.onVis = () => sync(null, null);
        doc.addEventListener('visibilitychange', st.onVis);
      }
      if (typeof MutationObserver === 'function' && doc && doc.body && !st.observer) {
        st.observer = new MutationObserver(onDomChange);
        st.observer.observe(doc.body, { attributes: true, attributeFilter: ['data-state', 'data-role', 'data-mode', 'class'] });
      }
    }

    function attach() {
      const el = doc && typeof doc.getElementById === 'function' ? doc.getElementById(SKY_ID) : null;
      const nodes = createStarNodes(doc, el, stars);
      if (!nodes) {
        st.supported = false;
        return false;
      }
      st.container = el;
      st.starEls = nodes;
      st.supported = true;
      st.wasPaused = isPausedState(doc, st.paused);
      st.lastClientState = readState(doc);
      bindWatchers();
      if (isStillMode(doc)) {
        if (isWordQueryActive(doc)) triggerWord(WORD_TEXT);
        return true;
      }
      if (!isPausedState(doc, st.paused)) {
        scheduleSparse(isWordQueryActive(doc) ? 0 : TIMING.bootDelayMs);
      }
      return true;
    }

    function destroy() {
      clearTimer('scheduleTimer');
      enterDormant(false);
      if (st.observer) { st.observer.disconnect(); st.observer = null; }
      if (st.onVis && doc && typeof doc.removeEventListener === 'function') {
        doc.removeEventListener('visibilitychange', st.onVis);
        st.onVis = null;
      }
      if (st.container) st.container.textContent = '';
      st.container = null;
      st.starEls = [];
      st.supported = false;
    }

    function getState() {
      return {
        supported: st.supported,
        paused: st.paused,
        frozen: isPausedState(doc, st.paused) || st.phase === 'dormant',
        phase: st.phase,
        rafActive: false,
        wordBlend: st.blend,
        starCount: stars.length,
        wordCount: stars.length - AMBIENT_COUNT,
        ambientCount: AMBIENT_COUNT,
        hasCommitTimer: st.commitTimer !== null,
        hasPhaseTimer: st.phaseTimer !== null,
        hasHoldTimer: st.phase === 'hold' && st.phaseTimer !== null,
        hasScheduleTimer: st.scheduleTimer !== null,
        wordActive: isWordPhase(),
      };
    }

    return {
      attach,
      sync,
      step: () => false,
      triggerWord,
      setPaused,
      destroy,
      isWordActive: isWordPhase,
      getState,
    };
  }

  if (typeof window !== 'undefined' && typeof document !== 'undefined') {
    const nebulaBg = createNebulaBg(document);
    nebulaBg.attach();
    window.NebulaBg = nebulaBg;
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
      SCREEN_W,
      SCREEN_H,
      WORD_BOX,
      TOTAL_STARS,
      AMBIENT_COUNT,
      TIMING,
      isExcludedPoint,
      buildWordTargets,
      buildStarPool,
      createNebulaBg,
    };
  }
})();
