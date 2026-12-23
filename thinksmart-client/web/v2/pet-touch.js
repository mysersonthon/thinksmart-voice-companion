// M2-2: Silent multi-stage touch & petting interactions on #core (zero audio, 0ms yield).
(() => {
  const CROWN_Y_MAX = -0.36;
  const BELLY_Y_MIN = 0.38;
  const SWIPE_PX = 18;
  const TAP_MAX_MS = 450;
  const HOLD_CROWN_MS = 260;
  const STREAK_RESET_MS = 2800;
  const PET_STREAK_RESET_MS = 4200;
  const BOUNCE_MS = 680;
  const WINK_MS = 900;
  const DODGE_MS = 1450;
  const DIZZY_MS = 1900;
  const SHY_MS = 1750;
  const POUT_MS = 1850;
  const TICKLE_MS = 1050;
  const HAPPY_TAP_MS = 1450;
  const HAPPY_RELEASE_MS = 1200;

  const MOOD_CLASSES = [
    'pet-wink', 'pet-wink-l', 'pet-wink-r',
    'pet-dodge', 'pet-dodge-l', 'pet-dodge-r',
    'pet-dizzy', 'pet-shy', 'pet-pout', 'pet-tickle',
    'pet-happy', 'pet-nuzzle', 'pet-nuzzle-l', 'pet-nuzzle-r', 'pet-hop', 'pet-starry',
  ];
  const PET_CLASSES = ['pet-bounce', ...MOOD_CLASSES];
  const MODAL_SELECTORS = ['#sheet.on', '#settings.on', '#wifi.on', '#powerOff.on', 'body.ringing'];

  function isInsideCircle(dx, dy, radius) {
    return radius > 0 && (dx * dx + dy * dy <= radius * radius);
  }

  function classifyTapZone(relX, relY, nextCenterSide) {
    if (relY <= CROWN_Y_MAX) return 'happy';
    if (relY >= BELLY_Y_MIN) return 'tickle';
    if (Math.abs(relX) < 0.08) return nextCenterSide === 'r' ? 'wink-r' : 'wink-l';
    return relX < 0 ? 'wink-l' : 'wink-r';
  }

  function choosePokeReaction(streak, side) {
    if (streak <= 2) {
      return { kind: 'poke', classes: ['pet-wink', `pet-wink-${side}`], ms: WINK_MS, bounce: true };
    }
    const dodgeSide = side === 'l' ? 'r' : 'l';
    if (streak <= 4) {
      return { kind: 'dodge', classes: ['pet-dodge', `pet-dodge-${dodgeSide}`], ms: DODGE_MS, bounce: true };
    }
    if (streak === 5) {
      return { kind: 'dodge', classes: ['pet-pout'], ms: POUT_MS, bounce: true };
    }
    const cycle = (streak - 6) % 4;
    if (cycle === 0) return { kind: 'dizzy', classes: ['pet-dizzy'], ms: DIZZY_MS, bounce: false };
    if (cycle === 1) return { kind: 'shy', classes: ['pet-shy'], ms: SHY_MS, bounce: false };
    if (cycle === 2) return { kind: 'dodge', classes: ['pet-dodge', `pet-dodge-${dodgeSide}`], ms: DODGE_MS, bounce: true };
    return { kind: 'dodge', classes: ['pet-pout'], ms: POUT_MS, bounce: true };
  }

  function choosePetVariant(petStreak, leanSide) {
    const cycle = (Math.max(1, petStreak) - 1) % 3;
    if (cycle === 0) return ['pet-happy', 'pet-nuzzle', `pet-nuzzle-${leanSide}`];
    if (cycle === 1) return ['pet-happy', 'pet-hop'];
    return ['pet-starry'];
  }

  function isModalOpen(doc) {
    return MODAL_SELECTORS.some(sel => Boolean(doc.querySelector(sel)));
  }

  function canInteract(doc) {
    if (!doc || !doc.body) return false;
    const state = doc.body.dataset ? doc.body.dataset.state : '';
    if (state !== 'idle') return false;
    if (doc.body.classList.contains('mic-off') || doc.body.classList.contains('screen-off')) return false;
    if (doc.body.classList.contains('pet-sleeping') || doc.body.classList.contains('pet-waking')) return false;
    return !isModalOpen(doc);
  }

  function addClasses(body, list) {
    if (!body || !body.classList) return;
    for (const cls of list) {
      if (!body.classList.contains(cls)) body.classList.add(cls);
    }
  }

  function clearClasses(body, list) {
    if (!body || !body.classList) return;
    for (const cls of list) {
      if (body.classList.contains(cls)) body.classList.remove(cls);
    }
  }

  function createPetTouch(doc) {
    const body = doc && doc.body;
    const core = doc && doc.getElementById('core');
    const orb = doc && doc.getElementById('orb');
    const timers = { bounce: null, mood: null, hold: null };
    const track = {
      active: false, id: null, sx: 0, sy: 0, lx: 0, ly: 0,
      t0: 0, dist: 0, happy: false, leanSide: 'r',
    };
    const state = { centerSide: 'r', pokeStreak: 0, lastPokeAt: 0, petStreak: 0, lastPetAt: 0 };

    function stopTimer(key) {
      if (timers[key]) {
        clearTimeout(timers[key]);
        timers[key] = null;
      }
    }

    function clearBounce() {
      stopTimer('bounce');
      clearClasses(body, ['pet-bounce']);
    }

    function clearMood() {
      stopTimer('mood');
      track.happy = false;
      clearClasses(body, MOOD_CLASSES);
    }

    function notifyIdle(held) {
      if (typeof window !== 'undefined' && window.PetIdle && typeof window.PetIdle.noteInteraction === 'function') {
        window.PetIdle.noteInteraction(held);
      }
      if (held && typeof window !== 'undefined' && window.PetPlay && typeof window.PetPlay.yieldNow === 'function') {
        window.PetPlay.yieldNow(false);
      }
    }

    function reset() {
      stopTimer('hold');
      clearBounce();
      clearMood();
      track.active = false;
      state.pokeStreak = 0;
      state.petStreak = 0;
      clearClasses(body, PET_CLASSES);
    }

    function sync(clientState) {
      if (clientState !== 'idle' || (body && (body.classList.contains('mic-off') || body.classList.contains('screen-off')))) {
        reset();
      }
    }

    function triggerBounce() {
      clearBounce();
      if (!body) return;
      if (core) void core.offsetWidth;
      addClasses(body, ['pet-bounce']);
      timers.bounce = setTimeout(() => {
        timers.bounce = null;
        clearClasses(body, ['pet-bounce']);
      }, BOUNCE_MS);
    }

    function applyMood(classes, durationMs, keepBounce = false) {
      if (!canInteract(doc)) return;
      if (!keepBounce) clearBounce();
      clearMood();
      if (orb) void orb.offsetWidth;
      addClasses(body, classes);
      if (durationMs > 0) {
        timers.mood = setTimeout(() => clearMood(), durationMs);
      }
    }

    function nextPokeStreak(now) {
      state.pokeStreak = (now - state.lastPokeAt <= STREAK_RESET_MS) ? state.pokeStreak + 1 : 1;
      state.lastPokeAt = now;
      return state.pokeStreak;
    }

    function nextPetStreak(now) {
      state.petStreak = (now - state.lastPetAt <= PET_STREAK_RESET_MS) ? state.petStreak + 1 : 1;
      state.lastPetAt = now;
      return state.petStreak;
    }

    function emitSfx(kind) {
      if (!kind || typeof fetch !== 'function') return;
      if (body && body.classList && body.classList.contains('sleeping')) return;
      try {
        const res = fetch('/api/pet/sfx', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ kind }),
        });
        if (res && typeof res.catch === 'function') res.catch(() => {});
      } catch (_e) {
        // never interrupt UI animations if audio endpoint is unavailable
      }
    }

    function triggerPoke(side) {
      if (!canInteract(doc)) return;
      const reaction = choosePokeReaction(nextPokeStreak(Date.now()), side);
      if (reaction.bounce) triggerBounce();
      applyMood(reaction.classes, reaction.ms, reaction.bounce);
      emitSfx(reaction.kind);
    }

    function triggerTickle() {
      if (!canInteract(doc)) return;
      const streak = nextPokeStreak(Date.now());
      if (streak >= 5) {
        applyMood(['pet-shy'], SHY_MS);
        emitSfx('shy');
        return;
      }
      applyMood(['pet-tickle'], TICKLE_MS);
      emitSfx('tickle');
    }

    function startHappy(fadeAfterMs, leanSide, bumpStreak = true) {
      if (!canInteract(doc)) return;
      const side = leanSide || track.leanSide || 'r';
      if (bumpStreak) nextPetStreak(Date.now());
      const classes = choosePetVariant(Math.max(1, state.petStreak), side);
      applyMood(classes, fadeAfterMs);
      track.happy = true;
      if (bumpStreak) {
        emitSfx(classes.includes('pet-starry') ? 'starry' : 'pet');
      }
    }

    function hitMetrics(e) {
      if (!core || typeof core.getBoundingClientRect !== 'function') return null;
      const r = core.getBoundingClientRect();
      const rad = r.width / 2;
      if (rad <= 0) return null;
      const dx = e.clientX - (r.left + rad);
      const dy = e.clientY - (r.top + r.height / 2);
      return { dx, dy, rad, relX: dx / rad, relY: dy / (r.height / 2) };
    }

    function onDown(e) {
      if (!canInteract(doc)) return;
      const hit = hitMetrics(e);
      if (!hit || !isInsideCircle(hit.dx, hit.dy, hit.rad + 4)) return;
      if (typeof e.preventDefault === 'function') e.preventDefault();
      notifyIdle(true);
      stopTimer('hold');
      track.active = true;
      track.id = e.pointerId;
      track.sx = track.lx = e.clientX;
      track.sy = track.ly = e.clientY;
      track.t0 = Date.now();
      track.dist = 0;
      track.happy = false;
      track.leanSide = hit.relX < 0 ? 'l' : 'r';
      if (hit.relY <= CROWN_Y_MAX) {
        timers.hold = setTimeout(() => {
          timers.hold = null;
          if (track.active) startHappy(0, track.leanSide, true);
        }, HOLD_CROWN_MS);
      }
    }

    function onMove(e) {
      if (!track.active || e.pointerId !== track.id) return;
      if (!canInteract(doc)) { reset(); return; }
      track.dist += Math.hypot(e.clientX - track.lx, e.clientY - track.ly);
      track.lx = e.clientX;
      track.ly = e.clientY;
      if (e.clientX !== track.sx) track.leanSide = e.clientX < track.sx ? 'l' : 'r';
      if (track.dist >= SWIPE_PX && !track.happy) {
        stopTimer('hold');
        startHappy(0, track.leanSide, true);
      }
    }

    function onUp(e) {
      if (!track.active || e.pointerId !== track.id) return;
      track.active = false;
      stopTimer('hold');
      notifyIdle(false);
      if (!canInteract(doc)) { reset(); return; }
      if (track.happy) {
        startHappy(HAPPY_RELEASE_MS, track.leanSide, false);
        return;
      }
      const elapsed = Date.now() - track.t0;
      const hit = hitMetrics(e);
      if (!hit || track.dist >= SWIPE_PX || elapsed > TAP_MAX_MS) return;
      const action = classifyTapZone(hit.relX, hit.relY, state.centerSide);
      if (action === 'happy') {
        startHappy(HAPPY_TAP_MS, hit.relX < 0 ? 'l' : 'r', true);
        return;
      }
      if (action === 'tickle') {
        triggerTickle();
        return;
      }
      if (Math.abs(hit.relX) < 0.08) state.centerSide = state.centerSide === 'r' ? 'l' : 'r';
      triggerPoke(action === 'wink-l' ? 'l' : 'r');
    }

    function onCancel(e) {
      if (!track.active || (e && e.pointerId !== track.id)) return;
      track.active = false;
      stopTimer('hold');
      notifyIdle(false);
      if (track.happy) startHappy(HAPPY_RELEASE_MS, track.leanSide, false);
    }

    function attach() {
      if (!core) return;
      core.addEventListener('pointerdown', onDown);
      core.addEventListener('pointermove', onMove);
      core.addEventListener('pointerup', onUp);
      core.addEventListener('pointercancel', onCancel);
      core.addEventListener('pointerleave', onCancel);
    }

    return { attach, reset, sync, triggerPoke, triggerTickle, startHappy, onDown, onMove, onUp, onCancel };
  }

  if (typeof window !== 'undefined' && typeof document !== 'undefined') {
    const pet = createPetTouch(document);
    pet.attach();
    window.PetTouch = pet;
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
      isInsideCircle, classifyTapZone, choosePokeReaction, choosePetVariant, canInteract, createPetTouch,
    };
  }
})();
