// M2-5: Peaceful deep sleep (closed crescent eyes, snoring mouth, floating Zzz) & zero-snap smooth wake-up.
(() => {
  const SLEEP_HOURS_WAIT_MS = 15000;
  const POST_WAKE_SLEEP_HOURS_MS = 20000;
  const DAYTIME_IDLE_MS = 120000;
  const WAKE_TRANSITION_MS = 1250;
  const SLEEP_PULSE_INTERVAL_MS = 5500;
  const SLEEP_PULSE_DURATION_MS = 1800;
  const BLOCKING_SELECTORS = ['#sheet.on', '#settings.on', '#wifi.on', '#powerOff.on', 'body.ringing'];

  function addClass(el, cls) {
    if (el && el.classList && !el.classList.contains(cls)) el.classList.add(cls);
  }

  function removeClass(el, cls) {
    if (el && el.classList && el.classList.contains(cls)) el.classList.remove(cls);
  }

  function isScreenOff(doc) {
    return Boolean(doc && doc.body && doc.body.classList && doc.body.classList.contains('screen-off'));
  }

  function domSnapshotKey(doc) {
    if (!doc || !doc.body) return '';
    const b = doc.body;
    const cl = b.classList;
    const rootStill = Boolean(doc.documentElement && doc.documentElement.classList && doc.documentElement.classList.contains('still'));
    const blocked = BLOCKING_SELECTORS.some(sel => Boolean(doc.querySelector && doc.querySelector(sel)));
    return [
      (b.dataset && b.dataset.state) || 'idle',
      cl && cl.contains('mic-off') ? 1 : 0,
      cl && cl.contains('sleeping') ? 1 : 0,
      cl && cl.contains('screen-off') ? 1 : 0,
      rootStill ? 1 : 0,
      blocked ? 1 : 0,
    ].join('|');
  }

  function isBlocked(doc) {
    if (!doc || !doc.body) return true;
    const root = doc.documentElement;
    if (root && root.classList && root.classList.contains('still')) return true;
    if (doc.body.classList && doc.body.classList.contains('mic-off')) return true;
    return BLOCKING_SELECTORS.some(sel => Boolean(doc.querySelector && doc.querySelector(sel)));
  }

  function isSleepHoursActive(doc, ui) {
    if (ui && ui.status && ui.status.sleep) return Boolean(ui.status.sleep.active);
    return Boolean(doc && doc.body && doc.body.classList && doc.body.classList.contains('sleeping'));
  }

  function computeSleepDelayMs(sleepHours, cooledDown) {
    if (!sleepHours) return null;
    return cooledDown ? POST_WAKE_SLEEP_HOURS_MS : SLEEP_HOURS_WAIT_MS;
  }

  function ensureSleepZzz(doc) {
    if (!doc || typeof doc.getElementById !== 'function') return null;
    const existing = doc.getElementById('sleepZzz');
    if (existing) return existing;
    const orb = doc.getElementById('orb');
    if (!orb || typeof doc.createElement !== 'function' || typeof orb.appendChild !== 'function') return null;
    const wrap = doc.createElement('div');
    wrap.id = 'sleepZzz';
    wrap.className = 'sleep-zzz';
    wrap.setAttribute('aria-hidden', 'true');
    ['Z', 'z', 'z'].forEach(ch => {
      const s = doc.createElement('span');
      s.textContent = ch;
      wrap.appendChild(s);
    });
    orb.appendChild(wrap);
    return wrap;
  }

  function yieldSiblingControllers() {
    if (typeof window === 'undefined') return;
    if (window.PetIdle && typeof window.PetIdle.yieldNow === 'function') window.PetIdle.yieldNow(true);
    if (window.PetPlay && typeof window.PetPlay.yieldNow === 'function') window.PetPlay.yieldNow(false);
    if (window.PetTouch && typeof window.PetTouch.reset === 'function') window.PetTouch.reset();
  }

  function holdIdleAfterWake() {
    if (typeof window === 'undefined') return;
    if (window.PetIdle && typeof window.PetIdle.noteInteraction === 'function') {
      window.PetIdle.noteInteraction(false);
    }
  }

  function createPetSleep(doc, options = {}) {
    const body = doc && doc.body;
    const scheduleTimer = options.setTimeout || setTimeout;
    const cancelTimer = options.clearTimeout || clearTimeout;
    const nowFn = options.now || Date.now;

    const st = {
      phase: 'awake',
      clientState: (body && body.dataset && body.dataset.state) || 'idle',
      sleepHours: isSleepHoursActive(doc, null),
      cooledDown: false,
      lastActivityAt: nowFn(),
      sleepTimer: null,
      wakeTimer: null,
      pulseTimer: null,
      pulseEndTimer: null,
      lastMutationKey: '',
      observer: null,
    };

    function clearSleepTimer() {
      if (st.sleepTimer !== null) {
        cancelTimer(st.sleepTimer);
        st.sleepTimer = null;
      }
    }

    function clearWakeTimer() {
      if (st.wakeTimer !== null) {
        cancelTimer(st.wakeTimer);
        st.wakeTimer = null;
      }
    }

    function stopSleepPulse() {
      if (st.pulseTimer !== null) {
        cancelTimer(st.pulseTimer);
        st.pulseTimer = null;
      }
      if (st.pulseEndTimer !== null) {
        cancelTimer(st.pulseEndTimer);
        st.pulseEndTimer = null;
      }
      removeClass(body, 'pet-sleep-pulse');
    }

    function scheduleSleepPulse() {
      stopSleepPulse();
      if (st.phase !== 'sleeping' || isScreenOff(doc) || isBlocked(doc)) return;
      st.pulseTimer = scheduleTimer(() => {
        st.pulseTimer = null;
        if (st.phase !== 'sleeping' || isScreenOff(doc) || isBlocked(doc)) return;
        addClass(body, 'pet-sleep-pulse');
        st.pulseEndTimer = scheduleTimer(() => {
          st.pulseEndTimer = null;
          removeClass(body, 'pet-sleep-pulse');
          if (st.phase === 'sleeping' && !isScreenOff(doc) && !isBlocked(doc)) scheduleSleepPulse();
        }, SLEEP_PULSE_DURATION_MS);
      }, SLEEP_PULSE_INTERVAL_MS);
    }

    function remainingDelayMs() {
      const target = computeSleepDelayMs(st.sleepHours, st.cooledDown);
      if (target === null) return null;
      return Math.max(0, target - Math.max(0, nowFn() - st.lastActivityAt));
    }

    function scheduleSleep() {
      clearSleepTimer();
      if (!st.sleepHours || st.phase !== 'awake' || st.clientState !== 'idle' || isBlocked(doc)) return;
      const delay = remainingDelayMs();
      if (delay === null) return;
      st.sleepTimer = scheduleTimer(() => {
        st.sleepTimer = null;
        enterSleep();
      }, delay);
    }

    function enterSleep() {
      if (st.clientState !== 'idle' || isBlocked(doc)) return false;
      if (st.phase === 'sleeping') {
        if (isScreenOff(doc)) stopSleepPulse();
        else if (st.pulseTimer === null && st.pulseEndTimer === null) scheduleSleepPulse();
        return true;
      }
      clearSleepTimer();
      clearWakeTimer();
      stopSleepPulse();
      yieldSiblingControllers();
      st.phase = 'sleeping';
      removeClass(body, 'pet-waking');
      addClass(body, 'pet-sleeping');
      if (!isScreenOff(doc)) scheduleSleepPulse();
      return true;
    }

    function finishWake() {
      st.wakeTimer = null;
      removeClass(body, 'pet-waking');
      if (st.phase === 'waking') {
        st.phase = 'awake';
        st.lastActivityAt = nowFn();
      }
      scheduleSleep();
    }

    function wakeUp(_reason = 'activity', opts = {}) {
      st.lastActivityAt = nowFn();
      st.cooledDown = true;
      stopSleepPulse();
      if (st.phase === 'awake') {
        scheduleSleep();
        return false;
      }
      if (st.phase === 'waking') {
        if (opts.immediate) {
          clearWakeTimer();
          finishWake();
        }
        return false;
      }
      clearSleepTimer();
      clearWakeTimer();
      st.phase = 'waking';
      removeClass(body, 'pet-sleeping');
      if (!opts.immediate) addClass(body, 'pet-waking');
      holdIdleAfterWake();
      if (opts.immediate) {
        finishWake();
        return true;
      }
      st.wakeTimer = scheduleTimer(finishWake, WAKE_TRANSITION_MS);
      return true;
    }

    function sync(uiOrState, maybeState) {
      const hasUi = uiOrState && typeof uiOrState === 'object';
      const nextState = typeof uiOrState === 'string'
        ? uiOrState
        : (maybeState || (body && body.dataset && body.dataset.state) || 'idle');
      const nextSleepHours = isSleepHoursActive(doc, hasUi ? uiOrState : null);
      const prevState = st.clientState;
      const prevSleepHours = st.sleepHours;
      st.clientState = nextState;
      st.sleepHours = nextSleepHours;
      if (nextSleepHours && !prevSleepHours) {
        st.lastActivityAt = nowFn();
      }

      if (nextState !== 'idle' || isBlocked(doc)) {
        st.lastActivityAt = nowFn();
        st.cooledDown = true;
        clearSleepTimer();
        stopSleepPulse();
        if (st.phase === 'sleeping') wakeUp(nextState !== 'idle' ? 'voice' : 'blocked');
        return;
      }
      if (prevState !== 'idle') {
        st.lastActivityAt = nowFn();
        st.cooledDown = true;
      }
      if (!nextSleepHours) {
        clearSleepTimer();
        stopSleepPulse();
        if (st.phase === 'sleeping') wakeUp('daytime');
        return;
      }
      if (st.phase === 'sleeping') {
        if (isScreenOff(doc)) stopSleepPulse();
        else if (st.pulseTimer === null && st.pulseEndTimer === null) scheduleSleepPulse();
        return;
      }
      if (st.phase === 'awake') scheduleSleep();
    }

    function onActivity() {
      st.lastActivityAt = nowFn();
      st.cooledDown = true;
      if (st.phase === 'sleeping') {
        wakeUp('touch');
        return;
      }
      if (st.phase === 'awake') scheduleSleep();
    }

    function onDomMutation() {
      const key = domSnapshotKey(doc);
      if (key === st.lastMutationKey) return;
      st.lastMutationKey = key;
      const nextState = (body && body.dataset && body.dataset.state) || 'idle';
      sync(null, nextState);
    }

    function attach() {
      ensureSleepZzz(doc);
      if (doc && typeof doc.addEventListener === 'function') {
        doc.addEventListener('pointerdown', onActivity, { capture: true, passive: true });
      }
      if (typeof MutationObserver === 'function' && body) {
        st.observer = new MutationObserver(onDomMutation);
        st.observer.observe(body, { attributes: true, attributeFilter: ['data-state', 'class'] });
        ['sheet', 'settings', 'wifi', 'powerOff'].forEach(id => {
          const el = doc.getElementById && doc.getElementById(id);
          if (el) st.observer.observe(el, { attributes: true, attributeFilter: ['class'] });
        });
      }
      sync(null, st.clientState);
    }

    function getState() {
      return {
        phase: st.phase,
        clientState: st.clientState,
        sleepHours: st.sleepHours,
        cooledDown: st.cooledDown,
        hasSleepTimer: st.sleepTimer !== null,
        hasWakeTimer: st.wakeTimer !== null,
      };
    }

    return { attach, sync, wakeUp, enterSleep, sleepNow: enterSleep, onActivity, getState };
  }

  if (typeof window !== 'undefined' && typeof document !== 'undefined') {
    const petSleep = createPetSleep(document);
    petSleep.attach();
    window.PetSleep = petSleep;
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
      SLEEP_HOURS_WAIT_MS,
      POST_WAKE_SLEEP_HOURS_MS,
      DAYTIME_IDLE_MS,
      WAKE_TRANSITION_MS,
      isBlocked,
      isSleepHoursActive,
      computeSleepDelayMs,
      createPetSleep,
    };
  }
})();
