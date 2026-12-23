"""Unit tests for M3 pure idle HUD toggle, 5-mode play engine, 1-shot rest pulses, and abnormal-only air capsule."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB_V2 = Path(__file__).resolve().parent.parent / 'web' / 'v2'
PET_PLAY_JS = WEB_V2 / 'pet-play.js'
PET_PLAY_CSS = WEB_V2 / 'pet-play.css'
PET_HERO_CSS = WEB_V2 / 'pet-hero.css'
PET_IDLE_JS = WEB_V2 / 'pet-idle.js'
AIR_WIDGET_JS = WEB_V2 / 'air-widget.js'
INDEX_HTML = WEB_V2 / 'index.html'
APP_JS = WEB_V2 / 'app.js'


def run_node(script: str):
    out = subprocess.run(
        ['node', '-e', script],
        capture_output=True, text=True, check=True,
    )
    return json.loads(out.stdout)


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_pet_play_hud_toggle_modes_pulses_and_zero_delay_yield():
    script = f"""
    const playMod = require({json.dumps(str(PET_PLAY_JS))});
    function makeClassList() {{
      const set = new Set();
      return {{
        add: (...a) => a.forEach(c => set.add(c)),
        remove: (...a) => a.forEach(c => set.delete(c)),
        contains: c => set.has(c),
        list: () => Array.from(set).sort(),
      }};
    }}
    function makeStyle() {{
      const map = {{}};
      return {{
        transform: '',
        opacity: '',
        setProperty: (k, v) => {{ map[k] = v; }},
        removeProperty: k => {{ delete map[k]; }},
        getPropertyValue: k => map[k] || '',
      }};
    }}
    const layer = {{
      children: [],
      textContent: '',
      appendChild(n) {{ this.children.push(n); }},
    }};
    Object.defineProperty(layer, 'textContent', {{
      get: () => '',
      set: () => {{ layer.children = []; }},
    }});
    const pupils = [{{ style: makeStyle() }}, {{ style: makeStyle() }}];
    let modalOpen = false;
    const doc = {{
      hidden: false,
      documentElement: {{ classList: makeClassList() }},
      body: {{ dataset: {{ state: 'idle', role: 'dad' }}, classList: makeClassList(), style: makeStyle() }},
      getElementById: id => (id === 'petPlayLayer' ? layer : null),
      createElement: () => ({{ className: '', style: makeStyle() }}),
      querySelector: sel => (modalOpen && sel === '#settings.on' ? {{}} : null),
      querySelectorAll: sel => (sel === '.eye u' ? pupils : []),
      evs: {{}},
      addEventListener: (ev, fn) => {{ doc.evs[ev] = fn; }},
      removeEventListener: (ev, fn) => {{ if (doc.evs[ev] === fn) delete doc.evs[ev]; }},
    }};

    let nowMs = 0;
    let nextId = 1;
    const queue = new Map();
    const fakeSetTimeout = (fn, delay) => {{
      const id = nextId++;
      queue.set(id, {{ at: nowMs + delay, fn }});
      return id;
    }};
    const fakeClearTimeout = id => queue.delete(id);
    function advanceTo(targetMs) {{
      while (true) {{
        let earliest = null;
        for (const [id, t] of queue.entries()) {{
          if (t.at <= targetMs && (!earliest || t.at < earliest.at)) earliest = {{ id, ...t }};
        }}
        if (!earliest) break;
        queue.delete(earliest.id);
        nowMs = earliest.at;
        earliest.fn();
      }}
      nowMs = targetMs;
    }}

    let rafCount = 0;
    const play = playMod.createPetPlay(doc, {{
      rand: () => 0.3,
      now: () => nowMs,
      setTimeout: fakeSetTimeout,
      clearTimeout: fakeClearTimeout,
      requestAnimationFrame: () => ++rafCount,
      cancelAnimationFrame: () => {{}},
    }});
    play.attach();

    // 1. Blank-area click reveals HUD, auto-hides after 5.5s; button tap keeps alive & resets timer;
    //    dialogue state never auto-opens HUD, allows tap on #core or blank to reveal; modal pauses timer;
    //    screen-off removal guards residual click for 350ms.
    const blankTarget = {{ closest: () => null }};
    const coreTarget = {{ closest: sel => (sel.includes('#core') ? {{}} : null) }};
    const micTarget = {{ closest: sel => (sel.includes('#btnMic') ? {{}} : null) }};
    const topBtnTarget = {{ closest: sel => (sel.includes('.top') ? {{}} : null) }};
    play.onClick({{ target: coreTarget }});
    const hudAfterCoreTap = doc.body.classList.contains('hud-revealed');
    play.onClick({{ target: micTarget }});
    const hudAfterMicTap = doc.body.classList.contains('hud-revealed');
    play.onClick({{ target: blankTarget }});
    const hudAfterBlankTap = doc.body.classList.contains('hud-revealed');
    advanceTo(4000);
    play.onClick({{ target: topBtnTarget }});
    const hudAfterMenuBtnTap = doc.body.classList.contains('hud-revealed');
    advanceTo(7000);
    const hudKeptPastInitial5_5s = doc.body.classList.contains('hud-revealed');
    advanceTo(9600);
    const hudAfter5_5s = doc.body.classList.contains('hud-revealed');

    // Modal pauses timer without hiding HUD; closing modal resumes 5.5s timer
    play.onClick({{ target: blankTarget }});
    modalOpen = true;
    play.sync('idle');
    const hudDuringModal = doc.body.classList.contains('hud-revealed');
    const hasHudTimerDuringModal = play.getState().hasHudTimer;
    advanceTo(20000);
    const hudAfterModalWait = doc.body.classList.contains('hud-revealed');
    modalOpen = false;
    play.sync('idle');
    const hasHudTimerAfterModal = play.getState().hasHudTimer;
    advanceTo(25600);
    const hudAfterModalClosed5_5s = doc.body.classList.contains('hud-revealed');

    // Voice wakeup does NOT auto-open HUD; user can tap #core or blank during dialogue to toggle HUD
    doc.body.dataset.state = 'listening';
    play.sync('listening');
    const hudAfterVoiceWake = doc.body.classList.contains('hud-revealed');
    play.onClick({{ target: coreTarget }});
    const hudAfterDialogueCoreTap = doc.body.classList.contains('hud-revealed');
    play.onClick({{ target: blankTarget }});
    const hudAfterDialogueBlankTap = doc.body.classList.contains('hud-revealed');

    // Screen-off wake guard ignores residual click for 350ms
    doc.body.dataset.state = 'idle';
    doc.body.classList.add('screen-off');
    play.sync('idle');
    doc.body.classList.remove('screen-off');
    play.sync('idle');
    play.onClick({{ target: blankTarget }});
    const hudDuringWakeGuard = doc.body.classList.contains('hud-revealed');
    advanceTo(nowMs + 360);
    play.onClick({{ target: blankTarget }});
    const hudAfterWakeGuard = doc.body.classList.contains('hud-revealed');
    play.onClick({{ target: blankTarget }});
    const hudAfterDoubleTap = doc.body.classList.contains('hud-revealed');

    // 2. Blink (4.5~6.5s), micro-movements (8~15s), and play cadence (cold 6~10s, wait 16~26s)
    play.yieldNow();
    const blinkWait = playMod.sampleBlinkWaitMs(() => 0.5);
    const microWait = playMod.sampleMicroWaitMs(() => 0.5);
    const coldPlayWait = playMod.samplePlayWaitMs(true, () => 0.5);
    const nextPlayWait = playMod.samplePlayWaitMs(false, () => 0.5);
    const blinkStarted = play.triggerPulse('blink');
    const blinkClsOn = doc.body.classList.contains('pet-blink');
    advanceTo(nowMs + 250);
    const blinkClsOff = !doc.body.classList.contains('pet-blink');
    const nodStarted = play.triggerPulse('nod');
    const nodClsOn = doc.body.classList.contains('pet-nod');
    advanceTo(nowMs + 1300);
    const nodClsOff = !doc.body.classList.contains('pet-nod');
    const glanceStarted = play.triggerPulse('glance');
    const pupilMoved = pupils[0].style.transform !== '';
    advanceTo(nowMs + 1300);
    const pupilReset = pupils[0].style.transform === '';

    // 3. All 5 autonomous play modes + DOM pool pre-allocation
    const poolCount = layer.children.length;
    const startedBall = play.triggerPlay('ball');
    const ballState = play.getState();
    const startedBubbles = play.triggerPlay('bubbles');
    const bubbleCount = play.getState().bubbleCount;
    const startedFirefly = play.triggerPlay('firefly');
    const hasFirefly = play.getState().hasFirefly;
    const startedRoll = play.triggerPlay('roll');
    const rollHasClass = doc.body.classList.contains('pet-play-roll');
    const startedYawn = play.triggerPlay('stretch_yawn');
    const yawnHasClass = doc.body.classList.contains('pet-play-yawn');

    // 4. Astra active runs in parallel: does NOT yield or block play or pulses
    doc.body.classList.add('astra-active');
    play.sync('idle');
    const yawnKeptDuringAstra = doc.body.classList.contains('pet-play-yawn');
    const playAllowedDuringAstra = play.triggerPlay('ball');
    play.yieldNow(false);
    const pulseAllowedDuringAstra = play.triggerPulse('blink');
    const nodAllowedDuringAstra = play.triggerPulse('nod');
    doc.body.classList.remove('astra-active');
    play.sync('idle');

    // 5. Leaving idle yields in 0ms
    play.triggerPlay('ball');
    doc.body.dataset.state = 'listening';
    play.sync('listening');
    const afterVoiceYield = play.getState();
    const clsAfterYield = doc.body.classList.list();

    // 6. destroy() cleans timers, animation classes, pool, and event listeners
    doc.body.dataset.state = 'idle';
    play.sync('idle');
    play.revealHud();
    play.triggerPlay('ball');
    const listenersBeforeDestroy = Object.keys(doc.evs).sort();
    play.destroy();
    const afterDestroyState = play.getState();
    const clsAfterDestroy = doc.body.classList.list();
    const listenersAfterDestroy = Object.keys(doc.evs);
    const pendingAfterDestroy = queue.size;

    console.log(JSON.stringify({{
      hudAfterCoreTap, hudAfterMicTap, hudAfterBlankTap, hudAfterMenuBtnTap,
      hudKeptPastInitial5_5s, hudAfter5_5s,
      hudDuringModal, hasHudTimerDuringModal, hudAfterModalWait, hasHudTimerAfterModal, hudAfterModalClosed5_5s,
      hudAfterVoiceWake, hudAfterDialogueCoreTap, hudAfterDialogueBlankTap,
      hudDuringWakeGuard, hudAfterWakeGuard, hudAfterDoubleTap,
      hudHideMs: playMod.HUD_AUTO_HIDE_MS,
      blinkWait, microWait, coldPlayWait, nextPlayWait, blinkStarted, blinkClsOn, blinkClsOff, nodStarted, nodClsOn, nodClsOff,
      glanceStarted, pupilMoved, pupilReset, poolCount,
      startedBall, ballHasBall: ballState.hasBall, ballRaf: ballState.rafActive,
      startedBubbles, bubbleCount, startedFirefly, hasFirefly,
      startedRoll, rollHasClass, startedYawn, yawnHasClass,
      yawnKeptDuringAstra, playAllowedDuringAstra, pulseAllowedDuringAstra, nodAllowedDuringAstra,
      afterVoiceYield, clsAfterYield,
      listenersBeforeDestroy, afterDestroyState, clsAfterDestroy, listenersAfterDestroy, pendingAfterDestroy,
      crabPaletteDiffers: playMod.getThemePalette('crab').ballMid !== playMod.getThemePalette('dad').ballMid,
    }}));
    """
    res = run_node(script)
    assert res['hudHideMs'] == 5500
    assert res['hudAfterCoreTap'] is False
    assert res['hudAfterMicTap'] is False
    assert res['hudAfterBlankTap'] is True
    assert res['hudAfterMenuBtnTap'] is True
    assert res['hudKeptPastInitial5_5s'] is True
    assert res['hudAfter5_5s'] is False
    assert res['hudDuringModal'] is True
    assert res['hasHudTimerDuringModal'] is False
    assert res['hudAfterModalWait'] is True
    assert res['hasHudTimerAfterModal'] is True
    assert res['hudAfterModalClosed5_5s'] is False
    assert res['hudAfterVoiceWake'] is False
    assert res['hudAfterDialogueCoreTap'] is True
    assert res['hudAfterDialogueBlankTap'] is False
    assert res['hudDuringWakeGuard'] is False
    assert res['hudAfterWakeGuard'] is True
    assert res['hudAfterDoubleTap'] is False
    assert 4500 <= res['blinkWait'] <= 6500
    assert 8000 <= res['microWait'] <= 15000
    assert 6000 <= res['coldPlayWait'] <= 10000
    assert 16000 <= res['nextPlayWait'] <= 26000
    assert res['blinkStarted'] is True and res['blinkClsOn'] is True and res['blinkClsOff'] is True
    assert res['nodStarted'] is True and res['nodClsOn'] is True and res['nodClsOff'] is True
    assert res['glanceStarted'] is True and res['pupilMoved'] is True and res['pupilReset'] is True
    assert res['poolCount'] == 19
    assert res['startedBall'] is True and res['ballHasBall'] is True and res['ballRaf'] is True
    assert res['startedBubbles'] is True and res['bubbleCount'] >= 5
    assert res['startedFirefly'] is True and res['hasFirefly'] is True
    assert res['startedRoll'] is True and res['rollHasClass'] is True
    assert res['startedYawn'] is True and res['yawnHasClass'] is True
    assert res['yawnKeptDuringAstra'] is True
    assert res['playAllowedDuringAstra'] is True
    assert res['pulseAllowedDuringAstra'] is True
    assert res['nodAllowedDuringAstra'] is True
    assert res['afterVoiceYield']['activeMode'] == ''
    assert res['afterVoiceYield']['rafActive'] is False
    assert res['clsAfterYield'] == []
    assert res['crabPaletteDiffers'] is True
    assert res['listenersBeforeDestroy'] == ['click', 'pointercancel', 'pointerdown', 'pointerup', 'visibilitychange']
    assert res['afterDestroyState']['hudRevealed'] is False
    assert res['afterDestroyState']['activeMode'] == ''
    assert res['afterDestroyState']['hasPlayTimer'] is False
    assert res['clsAfterDestroy'] == []
    assert res['listenersAfterDestroy'] == []
    assert res['pendingAfterDestroy'] == 0


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_hit_test_interactions_and_roll_raf_stops_cleanly():
    script = f"""
    const playMod = require({json.dumps(str(PET_PLAY_JS))});
    function makeClassList() {{
      const set = new Set();
      return {{
        add: (...a) => a.forEach(c => set.add(c)),
        remove: (...a) => a.forEach(c => set.delete(c)),
        contains: c => set.has(c),
      }};
    }}
    const doc = {{
      hidden: false,
      documentElement: {{ classList: makeClassList() }},
      body: {{ dataset: {{ state: 'idle', role: 'dad' }}, classList: makeClassList(), style: {{ setProperty() {{}}, removeProperty() {{}} }} }},
      getElementById: () => null,
      querySelector: () => null,
      querySelectorAll: () => [],
      addEventListener: () => {{}},
      removeEventListener: () => {{}},
    }};
    let nowMs = 0, nextId = 1, pendingRaf = null;
    const queue = new Map();
    const fakeSetTimeout = (fn, delay) => {{ const id = nextId++; queue.set(id, {{ at: nowMs + delay, fn }}); return id; }};
    const fakeClearTimeout = id => queue.delete(id);
    function advanceTo(targetMs) {{
      while (true) {{
        let earliest = null;
        for (const [id, t] of queue.entries()) {{
          if (t.at <= targetMs && (!earliest || t.at < earliest.at)) earliest = {{ id, ...t }};
        }}
        if (!earliest) break;
        queue.delete(earliest.id);
        nowMs = earliest.at;
        earliest.fn();
      }}
      nowMs = targetMs;
    }}
    const play = playMod.createPetPlay(doc, {{
      rand: () => 0.4,
      setTimeout: fakeSetTimeout,
      clearTimeout: fakeClearTimeout,
      requestAnimationFrame: fn => {{ pendingRaf = fn; return 1; }},
      cancelAnimationFrame: () => {{ pendingRaf = null; }},
    }});
    play.attach();

    // Hit test on firefly catches it and skips HUD toggle on following click
    play.triggerPlay('firefly');
    const ffHit = play.hitTest(640 + 240, 380 - 80);
    // Simulate pointerdown + click on active prop does not reveal HUD
    play.triggerPlay('firefly');
    play.onPointerDown({{ clientX: 640 + 240, clientY: 380 - 80 }});
    play.onClick({{ target: {{ closest: () => null }} }});
    const hudAfterPropClick = doc.body.classList.contains('hud-revealed');

    // Roll sparkles expire and stop rAF before roll ends
    play.triggerPlay('roll');
    for (let i = 1; i <= 40 && pendingRaf; i++) {{
      const fn = pendingRaf; pendingRaf = null; fn(500 + i * 75);
    }}
    const midState = play.getState();
    const midRollClass = doc.body.classList.contains('pet-play-roll');
    advanceTo(3000);
    const endState = play.getState();
    const endRollClass = doc.body.classList.contains('pet-play-roll');
    console.log(JSON.stringify({{ ffHit, hudAfterPropClick, midState, midRollClass, endState, endRollClass }}));
    """
    res = run_node(script)
    assert res['hudAfterPropClick'] is False
    assert res['midState']['activeMode'] == 'roll'
    assert res['midState']['sparkleCount'] == 0
    assert res['midState']['rafActive'] is False
    assert res['midRollClass'] is True
    assert res['endState']['activeMode'] == ''
    assert res['endRollClass'] is False


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_pet_idle_coexists_with_pet_play_without_permanent_lock():
    script = f"""
    const playMod = require({json.dumps(str(PET_PLAY_JS))});
    const idleMod = require({json.dumps(str(PET_IDLE_JS))});
    function makeClassList() {{
      const set = new Set();
      return {{
        add: (...a) => a.forEach(c => set.add(c)),
        remove: (...a) => a.forEach(c => set.delete(c)),
        contains: c => set.has(c),
        list: () => Array.from(set).sort(),
      }};
    }}
    const doc = {{
      hidden: false,
      documentElement: {{ classList: makeClassList() }},
      body: {{ dataset: {{ state: 'idle', role: 'dad' }}, classList: makeClassList(), style: {{ setProperty() {{}}, removeProperty() {{}}, getPropertyValue: () => '' }} }},
      getElementById: () => null,
      querySelector: () => null,
      querySelectorAll: () => [],
      addEventListener: () => {{}},
      removeEventListener: () => {{}},
    }};
    let nowMs = 0, nextId = 1;
    const queue = new Map();
    const fakeSetTimeout = (fn, delay) => {{ const id = nextId++; queue.set(id, {{ at: nowMs + delay, fn }}); return id; }};
    const fakeClearTimeout = id => queue.delete(id);
    function advanceTo(targetMs) {{
      while (true) {{
        let earliest = null;
        for (const [id, t] of queue.entries()) {{
          if (t.at <= targetMs && (!earliest || t.at < earliest.at)) earliest = {{ id, ...t }};
        }}
        if (!earliest) break;
        queue.delete(earliest.id);
        nowMs = earliest.at;
        earliest.fn();
      }}
      nowMs = targetMs;
    }}

    global.window = {{}};
    const play = playMod.createPetPlay(doc, {{ rand: () => 0.3, setTimeout: fakeSetTimeout, clearTimeout: fakeClearTimeout }});
    const idle = idleMod.createPetIdle(doc, {{ rand: () => 0.3, setTimeout: fakeSetTimeout, clearTimeout: fakeClearTimeout, now: () => nowMs }});
    global.window.PetPlay = play;
    global.window.PetIdle = idle;
    play.attach();
    idle.attach();

    const idlePhaseAfterAttach = idle.getState().phase;
    advanceTo(7000);
    const idleActionAfter7s = idle.getState().activeAction;

    // Triggering PetPlay yields PetIdle; when PetPlay finishes, PetIdle resumes waiting (not permanently paused!)
    play.triggerPlay('stretch_yawn');
    const idlePhaseDuringPlay = idle.getState().phase;
    advanceTo(10500);
    const idlePhaseAfterPlayEnds = idle.getState().phase;

    delete global.window;
    console.log(JSON.stringify({{
      idlePhaseAfterAttach, idleActionAfter7s, idlePhaseDuringPlay, idlePhaseAfterPlayEnds,
    }}));
    """
    res = run_node(script)
    assert res['idlePhaseAfterAttach'] == 'waiting'
    assert res['idleActionAfter7s'] != ''
    assert res['idlePhaseDuringPlay'] == 'yielded'
    assert res['idlePhaseAfterPlayEnds'] == 'waiting'


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_air_widget_hides_normal_and_shows_abnormal_capsule():
    script = f"""
    const airMod = require({json.dumps(str(AIR_WIDGET_JS))});
    function makeClassList() {{
      const set = new Set();
      return {{
        add: (...a) => a.forEach(c => set.add(c)),
        remove: (...a) => a.forEach(c => set.delete(c)),
        toggle: (c, f) => (f ? set.add(c) : set.delete(c)),
        contains: c => set.has(c),
      }};
    }}
    const nodes = {{
      airCard: {{ hidden: true, dataset: {{}}, classList: makeClassList(), setAttribute() {{}}, addEventListener() {{}} }},
      airHeadline: {{ textContent: '' }},
      airSheet: {{ classList: makeClassList(), setAttribute() {{}} }},
    }};
    const doc = {{ getElementById: id => nodes[id] || null }};
    const widget = airMod.createAirWidget(doc);

    widget.sync({{ online: true, overall: {{ level: 'ok', label: '良好' }}, worst_level: 'ok', headline: '室内舒适' }});
    const okHidden = nodes.airCard.hidden;

    widget.sync({{ online: false, overall: {{ level: 'offline', label: '暂无数据' }}, worst_level: 'offline', headline: '离线' }});
    const offlineHidden = nodes.airCard.hidden;

    widget.sync({{ online: true, overall: {{ level: 'warn', label: '一般' }}, worst_level: 'warn', headline: '湿度偏湿 · TVOC建议通风' }});
    const warnHidden = nodes.airCard.hidden;
    const warnText = nodes.airHeadline.textContent;
    const warnLevel = nodes.airCard.dataset.level;

    widget.sync({{ online: true, overall: {{ level: 'ok', label: '良好' }}, worst_level: 'ok', headline: '恢复正常' }});
    const recoveredHidden = nodes.airCard.hidden;

    widget.onAlert({{ level: 'alert', headline: 'CO₂偏闷，请开窗' }});
    const alertHidden = nodes.airCard.hidden;
    const alertLevel = nodes.airCard.dataset.level;
    const alertText = nodes.airHeadline.textContent;

    console.log(JSON.stringify({{
      okHidden, offlineHidden, warnHidden, warnText, warnLevel,
      recoveredHidden, alertHidden, alertLevel, alertText,
    }}));
    """
    res = run_node(script)
    assert res['okHidden'] is True
    assert res['offlineHidden'] is True
    assert res['warnHidden'] is False
    assert res['warnText'] == '湿度偏湿 · TVOC建议通风'
    assert res['warnLevel'] == 'warn'
    assert res['recoveredHidden'] is True
    assert res['alertHidden'] is False
    assert res['alertLevel'] == 'bad'
    assert res['alertText'] == 'CO₂偏闷，请开窗'


def test_v2_assets_wire_pet_play_restored_dom_pool_and_no_infinite():
    html = INDEX_HTML.read_text(encoding='utf-8')
    play_css = PET_PLAY_CSS.read_text(encoding='utf-8')
    hero_css = PET_HERO_CSS.read_text(encoding='utf-8')
    app_js = APP_JS.read_text(encoding='utf-8')
    play_js = PET_PLAY_JS.read_text(encoding='utf-8')

    assert '/static/v2/pet-play.css' in html
    assert '/static/v2/pet-play.js' in html
    assert 'getContext' not in play_js
    assert 'FRAME_MIN_MS = 33' in play_js
    assert 'window.PetPlay.sync(shown)' in app_js
    assert 'hud-revealed' in play_css
    assert '.pet-pout' in play_css
    assert '.pp-ball' in play_css
    assert '.pp-bubble' in play_css
    assert '.pp-firefly' in play_css
    assert 'petPlayRoll' in play_css
    assert 'petPlayYawnOrb' in play_css
    assert 'display: none;' not in play_css.split('.pet-play-layer', 1)[1].split('}', 1)[0]
    assert 'astra-active' not in play_css
    assert 'astra-active' not in play_js
    assert 'astra-active' not in PET_IDLE_JS.read_text(encoding='utf-8')
    assert 'infinite' not in play_css
    assert '.pet-greet-bubble' in play_css
    assert 'position: absolute;' in play_css
    assert 'body:not(.hud-revealed):not(.mic-off) .controls' in play_css
    assert 'body[data-state="idle"].hud-revealed:not(.has-subtitle) .stage' not in play_css
    assert 'body[data-role="crab"][data-state="idle"]:not(.mic-off):not(.pet-sleeping)' not in hero_css


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_webkitgtk_mutation_observer_quirk_zero_infinite_loop_and_screen_off():
    script = f"""
    const playMod = require({json.dumps(str(PET_PLAY_JS))});
    const sleepMod = require({json.dumps(str(WEB_V2 / 'pet-sleep.js'))});
    const idleMod = require({json.dumps(str(WEB_V2 / 'pet-idle.js'))});
    const nebMod = require({json.dumps(str(WEB_V2 / 'nebula-bg.js'))});

    // Simulate WebKitGTK 4.1 quirk: classList.remove() fires MutationObserver EVEN WHEN class is absent!
    const observers = [];
    let mutationFires = 0;
    let removeCalls = 0;
    let addCalls = 0;
    function fireMutations() {{
      mutationFires += 1;
      if (mutationFires > 120) throw new Error('MutationObserver infinite loop detected!');
      observers.forEach(cb => cb());
    }}
    global.MutationObserver = class {{
      constructor(cb) {{ this.cb = cb; }}
      observe() {{ if (!observers.includes(this.cb)) observers.push(this.cb); }}
    }};

    function makeQuirkyClassList() {{
      const set = new Set();
      return {{
        add: (...a) => {{ addCalls += a.length; a.forEach(c => set.add(c)); fireMutations(); }},
        remove: (...a) => {{ removeCalls += a.length; a.forEach(c => set.delete(c)); fireMutations(); }},
        contains: c => set.has(c),
        list: () => Array.from(set).sort(),
      }};
    }}
    const sky = {{
      textContent: '',
      classList: makeQuirkyClassList(),
      appendChild() {{}},
    }};
    const doc = {{
      hidden: false,
      defaultView: {{ location: {{ search: '' }} }},
      documentElement: {{ classList: makeQuirkyClassList() }},
      body: {{
        dataset: {{ state: 'idle', role: 'dad' }},
        classList: makeQuirkyClassList(),
        style: {{ setProperty() {{}}, removeProperty() {{}}, getPropertyValue: () => '' }},
      }},
      getElementById: id => (id === 'nebulaBg' ? sky : null),
      createElement: () => ({{ className: '', style: {{ setProperty() {{}} }}, classList: makeQuirkyClassList() }}),
      querySelector: () => null,
      querySelectorAll: () => [],
      addEventListener: () => {{}},
      removeEventListener: () => {{}},
    }};

    let nowMs = 0, nextId = 1;
    const queue = new Map();
    const fakeSetTimeout = (fn, delay) => {{ const id = nextId++; queue.set(id, {{ at: nowMs + delay, fn }}); return id; }};
    const fakeClearTimeout = id => queue.delete(id);

    const play = playMod.createPetPlay(doc, {{
      rand: () => 0.3, setTimeout: fakeSetTimeout, clearTimeout: fakeClearTimeout,
      requestAnimationFrame: () => 1, cancelAnimationFrame: () => {{}},
    }});
    const sleep = sleepMod.createPetSleep(doc, {{ setTimeout: fakeSetTimeout, clearTimeout: fakeClearTimeout, now: () => nowMs }});
    const idle = idleMod.createPetIdle(doc, {{ rand: () => 0.3, setTimeout: fakeSetTimeout, clearTimeout: fakeClearTimeout, now: () => nowMs }});
    const neb = nebMod.createNebulaBg(doc, {{ setTimeout: fakeSetTimeout, clearTimeout: fakeClearTimeout, now: () => nowMs }});
    play.attach();
    sleep.attach();
    idle.attach();
    neb.attach();

    for (const st of ['connecting', 'listening', 'thinking', 'speaking', 'idle']) {{
      doc.body.dataset.state = st;
      fireMutations();
      play.sync(st);
      sleep.sync(null, st);
      idle.sync(st);
      neb.sync(null, st);
    }}
    play.triggerPlay('ball');
    doc.body.classList.add('pet-bounce');
    doc.body.classList.remove('pet-bounce');
    doc.body.classList.add('screen-off');
    const stateWhenScreenOff = play.getState();
    const nebWhenScreenOff = neb.getState();
    const pendingWhenScreenOff = queue.size;
    doc.body.classList.remove('screen-off');
    const stateAfterScreenOn = play.getState();

    console.log(JSON.stringify({{
      mutationFires, removeCalls, addCalls,
      stateWhenScreenOff, nebWhenScreenOff, pendingWhenScreenOff, stateAfterScreenOn,
    }}));
    """
    res = run_node(script)
    assert res['mutationFires'] < 60
    assert res['stateWhenScreenOff']['activeMode'] == ''
    assert res['stateWhenScreenOff']['rafActive'] is False
    assert res['stateWhenScreenOff']['hasPlayTimer'] is False
    assert res['nebWhenScreenOff']['phase'] == 'dormant'
    assert res['nebWhenScreenOff']['rafActive'] is False
    assert res['pendingWhenScreenOff'] == 0
    assert res['stateAfterScreenOn']['hasPlayTimer'] is True


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_astra_active_runs_in_parallel_with_pet_idle_sniff_and_pet_play():
    script = f"""
    const playMod = require({json.dumps(str(PET_PLAY_JS))});
    const idleMod = require({json.dumps(str(PET_IDLE_JS))});
    const nebMod = require({json.dumps(str(WEB_V2 / 'nebula-bg.js'))});

    const observers = [];
    function fireMutations() {{ observers.forEach(cb => cb()); }}
    global.MutationObserver = class {{
      constructor(cb) {{ this.cb = cb; }}
      observe() {{ if (!observers.includes(this.cb)) observers.push(this.cb); }}
      disconnect() {{}}
    }};

    function makeClassList() {{
      const set = new Set();
      return {{
        add: (...a) => {{ a.forEach(c => set.add(c)); fireMutations(); }},
        remove: (...a) => {{ a.forEach(c => set.delete(c)); fireMutations(); }},
        contains: c => set.has(c),
        list: () => Array.from(set).sort(),
      }};
    }}
    const sky = {{ textContent: '', classList: makeClassList(), appendChild() {{}} }};
    const mic = {{ classList: makeClassList() }};
    const doc = {{
      hidden: false,
      defaultView: {{ location: {{ search: '' }} }},
      documentElement: {{ classList: makeClassList() }},
      body: {{
        dataset: {{ state: 'idle', role: 'dad' }},
        classList: makeClassList(),
        style: {{ setProperty() {{}}, removeProperty() {{}}, getPropertyValue: () => '' }},
      }},
      getElementById: id => (id === 'nebulaBg' ? sky : id === 'btnMic' ? mic : null),
      createElement: () => ({{ className: '', style: {{ setProperty() {{}} }}, classList: makeClassList() }}),
      querySelector: () => null,
      querySelectorAll: () => [],
      addEventListener: () => {{}},
      removeEventListener: () => {{}},
    }};

    let nowMs = 0, nextId = 1;
    const queue = new Map();
    const fakeSetTimeout = (fn, delay) => {{ const id = nextId++; queue.set(id, {{ at: nowMs + delay, fn }}); return id; }};
    const fakeClearTimeout = id => queue.delete(id);

    global.window = {{}};
    const play = playMod.createPetPlay(doc, {{ rand: () => 0.3, setTimeout: fakeSetTimeout, clearTimeout: fakeClearTimeout, requestAnimationFrame: () => 1, cancelAnimationFrame: () => {{}} }});
    const idle = idleMod.createPetIdle(doc, {{ rand: () => 0.3, setTimeout: fakeSetTimeout, clearTimeout: fakeClearTimeout, now: () => nowMs }});
    const neb = nebMod.createNebulaBg(doc, {{ setTimeout: fakeSetTimeout, clearTimeout: fakeClearTimeout, now: () => nowMs }});
    global.window.PetPlay = play;
    global.window.PetIdle = idle;
    play.attach();
    idle.attach();
    neb.attach();

    // 1. Xiaomai starts sniffing visible mic (hud-revealed) -> then Astra gathers & becomes active
    doc.body.classList.add('hud-revealed');
    idle.triggerAction('sniff_mic');
    const triggeredAstra = neb.triggerWord('Astra');
    const astraActiveWhileSniffing = doc.body.classList.contains('astra-active');
    const sniffClassKept = doc.body.classList.contains('pet-idle-sniff');
    const idleStateDuringAstra = idle.getState();

    // 2. Blink & autonomous play still work during astra-active without stopping Astra
    const blinkOk = play.triggerPulse('blink');
    const ballOk = play.triggerPlay('ball');
    const playStateDuringAstra = play.getState();
    const nebStateDuringPlay = neb.getState();

    // 3. screen-off still freezes all three
    doc.body.classList.add('screen-off');
    const afterScreenOff = {{
      astraActive: doc.body.classList.contains('astra-active'),
      nebPhase: neb.getState().phase,
      playMode: play.getState().activeMode,
      idlePhase: idle.getState().phase,
    }};

    delete global.window;
    console.log(JSON.stringify({{
      triggeredAstra, astraActiveWhileSniffing, sniffClassKept, idleStateDuringAstra,
      blinkOk, ballOk, playStateDuringAstra, nebStateDuringPlay, afterScreenOff,
    }}));
    """
    res = run_node(script)
    assert res['triggeredAstra'] is True
    assert res['astraActiveWhileSniffing'] is True
    assert res['sniffClassKept'] is True
    assert res['idleStateDuringAstra']['phase'] == 'sniffing'
    assert res['idleStateDuringAstra']['activeAction'] == 'sniff_mic'
    assert res['blinkOk'] is True
    assert res['ballOk'] is True
    assert res['playStateDuringAstra']['activeMode'] == 'ball'
    assert res['nebStateDuringPlay']['phase'] == 'gather'
    assert res['afterScreenOff'] == {
        'astraActive': False,
        'nebPhase': 'dormant',
        'playMode': '',
        'idlePhase': 'yielded',
    }


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_play_yield_captures_computed_matrix_and_resets_via_raf():
    script = f"""
    const playMod = require({json.dumps(str(PET_PLAY_JS))});
    function makeClassList() {{
      const set = new Set();
      return {{ add: (...a) => a.forEach(c => set.add(c)), remove: (...a) => a.forEach(c => set.delete(c)), contains: c => set.has(c) }};
    }}
    const orb = {{ id: 'orb', offsetWidth: 360, style: {{ transition: '', transform: '' }} }};
    const face = {{ id: 'face', offsetWidth: 224, style: {{ transition: '', transform: '' }} }};
    const doc = {{
      hidden: false,
      documentElement: {{ classList: makeClassList() }},
      body: {{ dataset: {{ state: 'idle', role: 'dad' }}, classList: makeClassList(), style: {{ setProperty() {{}}, removeProperty() {{}}, getPropertyValue: () => '' }} }},
      getElementById: id => (id === 'orb' ? orb : id === 'face' ? face : null),
      querySelector: () => null,
      querySelectorAll: () => [],
      addEventListener: () => {{}},
      removeEventListener: () => {{}},
    }};
    global.window = {{
      getComputedStyle: el => ({{ transform: el.id === 'orb' ? 'matrix(1, 0, 0, 1, 120, -14)' : 'none' }}),
    }};
    let nextRafId = 1;
    const pendingRafs = new Map();
    const popRaf = () => {{
      const first = pendingRafs.entries().next();
      if (first.done) return null;
      pendingRafs.delete(first.value[0]);
      return first.value[1];
    }};
    const play = playMod.createPetPlay(doc, {{
      requestAnimationFrame: fn => {{ const id = nextRafId++; pendingRafs.set(id, fn); return id; }},
      cancelAnimationFrame: id => {{ pendingRafs.delete(id); }},
    }});
    play.triggerPlay('roll');
    doc.body.dataset.state = 'listening';
    play.yieldNow(false);
    const frozenOrb = orb.style.transform;
    const transitionBeforeRaf = orb.style.transition;
    const hasRaf1 = pendingRafs.size > 0;
    const cb1 = popRaf();
    if (cb1) cb1();
    const transitionAfterRaf1 = orb.style.transition;
    const afterRaf1Orb = orb.style.transform;
    const hasRaf2 = pendingRafs.size > 0;
    const cb2 = popRaf();
    if (cb2) cb2();
    const afterRaf2Orb = orb.style.transform;
    delete global.window;
    console.log(JSON.stringify({{ frozenOrb, transitionBeforeRaf, hasRaf1, transitionAfterRaf1, afterRaf1Orb, hasRaf2, afterRaf2Orb }}));
    """
    res = run_node(script)
    assert res['frozenOrb'] == 'matrix(1, 0, 0, 1, 120, -14)'
    assert res['transitionBeforeRaf'] == 'none'
    assert res['hasRaf1'] is True
    assert '0.45s' in res['transitionAfterRaf1']
    assert res['afterRaf1Orb'] == 'matrix(1, 0, 0, 1, 120, -14)'
    assert res['hasRaf2'] is True
    assert res['afterRaf2Orb'] == 'none'


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_yield_no_cross_module_capture_and_subtitle_empty_dismiss():
    subtitle_js = WEB_V2 / 'pet-subtitle.js'
    app_js_src = APP_JS.read_text(encoding='utf-8')
    assert 'const hadState = Boolean(level.state);' in app_js_src
    assert 'lastTitleHtml' in app_js_src and 'lastHintText' in app_js_src

    script = f"""
    const playMod = require({json.dumps(str(PET_PLAY_JS))});
    const idleMod = require({json.dumps(str(PET_IDLE_JS))});
    function makeClassList(initial = []) {{
      const set = new Set(initial);
      return {{
        add: (...a) => a.forEach(c => set.add(c)),
        remove: (...a) => a.forEach(c => set.delete(c)),
        toggle: (c, f) => (f === undefined ? (set.has(c) ? set.delete(c) : set.add(c)) : (f ? set.add(c) : set.delete(c))),
        contains: c => set.has(c),
        list: () => Array.from(set).sort(),
      }};
    }}
    const orb = {{ id: 'orb', offsetWidth: 360, style: {{ transition: '', transform: '' }} }};
    const face = {{ id: 'face', offsetWidth: 224, style: {{ transition: '', transform: '' }} }};
    const doc = {{
      hidden: false,
      documentElement: {{ classList: makeClassList() }},
      body: {{ dataset: {{ state: 'idle', role: 'dad' }}, classList: makeClassList(), style: {{ setProperty() {{}}, removeProperty() {{}}, getPropertyValue: () => '' }} }},
      getElementById: id => (id === 'orb' ? orb : id === 'face' ? face : null),
      querySelector: () => null,
      querySelectorAll: () => [],
      addEventListener: () => {{}},
      removeEventListener: () => {{}},
    }};
    global.window = {{
      getComputedStyle: el => ({{ transform: el.style.transform || (doc.body.classList.contains('pet-idle-roam') && el.id === 'orb' ? 'matrix(1, 0, 0, 1, 80, -10)' : 'none') }}),
    }};
    const rafs = [];
    const timers = new Map();
    let tid = 1;
    const fakeSet = (fn, ms) => {{ const id = tid++; timers.set(id, {{ fn, ms }}); return id; }};
    const fakeClr = id => timers.delete(id);
    const play = playMod.createPetPlay(doc, {{ setTimeout: fakeSet, clearTimeout: fakeClr, requestAnimationFrame: fn => {{ rafs.push(fn); return rafs.length; }}, cancelAnimationFrame: () => {{}} }});
    const idle = idleMod.createPetIdle(doc, {{ setTimeout: fakeSet, clearTimeout: fakeClr, requestAnimationFrame: fn => {{ rafs.push(fn); return rafs.length; }} }});

    // Idle is roaming, Play is NOT active: PetIdle yields smoothly and PetPlay.yieldNow MUST NOT clobber orb._idleGlideSeq or reset transition
    idle.triggerAction('roam');
    doc.body.dataset.state = 'listening';
    idle.yieldNow(true);
    const seqAfterIdleYield = orb._idleGlideSeq;
    const playSeqBefore = orb._glideSeq || 0;
    play.yieldNow(false);
    const playSeqAfter = orb._glideSeq || 0;
    const orbFrozenByIdle = orb.style.transform;

    // Test PetSubtitle hides empty listening/recognising/thinking placeholders and only lights up with actual text
    const dock = {{ classList: makeClassList() }};
    let userHtmlWrites = 0, botHtmlWrites = 0;
    function makeTextNode(onHtmlWrite) {{
      let _html = '', _text = '';
      return {{
        scrollTop: 0, scrollHeight: 10,
        get innerHTML() {{ return _html; }},
        set innerHTML(v) {{ _html = v; onHtmlWrite(); }},
        get textContent() {{ return _text; }},
        set textContent(v) {{ _text = v; _html = v; }},
        querySelectorAll: () => [],
      }};
    }}
    const subUser = makeTextNode(() => {{ userHtmlWrites++; }});
    const subBot = makeTextNode(() => {{ botHtmlWrites++; }});
    const subDoc = {{
      body: {{ classList: makeClassList() }},
      getElementById: id => (id === 'subtitleDock' ? dock : id === 'subUser' ? subUser : id === 'subBot' ? subBot : null),
    }};
    const prevDoc = global.document;
    global.document = subDoc;
    global.setTimeout = fakeSet;
    global.clearTimeout = fakeClr;
    delete require.cache[require.resolve({json.dumps(str(subtitle_js))})];
    require({json.dumps(str(subtitle_js))});
    const sub = global.window.PetSubtitle;
    const uiMock = {{ status: {{ recognising: true }}, ptt: false, thread: {{ messages: [] }} }};
    sub.sync(uiMock, 'listening');
    sub.sync(uiMock, 'thinking');
    const visibleWithoutText = dock.classList.contains('on') || subDoc.body.classList.contains('has-subtitle');
    uiMock.status.recognising = false;
    uiMock.thread.messages.push({{ id: 1, role: 'user', text: '今天天气如何' }});
    sub.sync(uiMock, 'thinking');
    const visibleWithUserText = dock.classList.contains('on') && subDoc.body.classList.contains('has-subtitle');
    uiMock.thread.messages.push({{ id: 2, role: 'bot', text: '晴天 22 度' }});
    sub.sync(uiMock, 'speaking');
    sub.sync(uiMock, 'speaking');
    const visibleWithBotText = dock.classList.contains('on') && subDoc.body.classList.contains('has-subtitle');
    uiMock.thread.messages = [];
    sub.sync(uiMock, 'idle');
    const visibleAfterEmptyIdle = dock.classList.contains('on') || dock.classList.contains('fading') || subDoc.body.classList.contains('has-subtitle');
    global.document = prevDoc;
    delete global.window;
    console.log(JSON.stringify({{
      seqAfterIdleYield, playSeqBefore, playSeqAfter, orbFrozenByIdle,
      userHtmlWrites, botHtmlWrites, visibleWithoutText, visibleWithUserText, visibleWithBotText, visibleAfterEmptyIdle,
    }}));
    """
    res = run_node(script)
    assert res['seqAfterIdleYield'] == 1
    assert res['playSeqBefore'] == res['playSeqAfter'] == 0
    assert res['orbFrozenByIdle'] == 'matrix(1, 0, 0, 1, 80, -10)'
    assert res['userHtmlWrites'] == 0
    assert res['botHtmlWrites'] == 1
    assert res['visibleWithoutText'] is False
    assert res['visibleWithUserText'] is True
    assert res['visibleWithBotText'] is True
    assert res['visibleAfterEmptyIdle'] is False


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_stage_anchor_alignment_bubble_contact_and_stable_pool_slots():
    play_css = PET_PLAY_CSS.read_text(encoding='utf-8')
    bubble_block = play_css.split('.pp-bubble {', 1)[1].split('}', 1)[0]
    ball_block = play_css.split('.pp-ball {', 1)[1].split('}', 1)[0]
    assert 'border:' not in bubble_block
    assert 'border:' not in ball_block
    assert 'transform: translateY(189px);' in play_css
    assert 'padding-top: 40px;' in play_css

    script = f"""
    const playMod = require({json.dumps(str(PET_PLAY_JS))});
    function makeClassList() {{
      const set = new Set();
      return {{
        add: (...a) => a.forEach(c => set.add(c)),
        remove: (...a) => a.forEach(c => set.delete(c)),
        contains: c => set.has(c),
        list: () => Array.from(set).sort(),
      }};
    }}
    function makeTrackedStyle() {{
      let _opacity = '', _transform = '';
      return {{
        opacityWrites: 0,
        transformWrites: 0,
        transition: '',
        get opacity() {{ return _opacity; }},
        set opacity(v) {{ this.opacityWrites++; _opacity = v; }},
        get transform() {{ return _transform; }},
        set transform(v) {{ this.transformWrites++; _transform = v; }},
        setProperty() {{}},
        removeProperty() {{}},
        getPropertyValue: () => '',
      }};
    }}
    const layer = {{
      children: [],
      textContent: '',
      appendChild(n) {{ this.children.push(n); }},
    }};
    Object.defineProperty(layer, 'textContent', {{
      get: () => '',
      set: () => {{ layer.children = []; }},
    }});
    const stage = {{ getBoundingClientRect: () => ({{ left: 32, top: 143, width: 1216, height: 639 }}) }};
    const orb = {{ id: 'orb', offsetLeft: 428, offsetTop: 40, offsetWidth: 360, offsetHeight: 360, style: makeTrackedStyle() }};
    const core = {{ id: 'core', offsetWidth: 224, getBoundingClientRect: () => ({{ left: 728, top: 296, width: 224, height: 224 }}) }};
    const face = {{ id: 'face', offsetWidth: 224, style: makeTrackedStyle() }};
    const pupils = [{{ style: makeTrackedStyle() }}, {{ style: makeTrackedStyle() }}];
    const doc = {{
      hidden: false,
      documentElement: {{ classList: makeClassList() }},
      body: {{ dataset: {{ state: 'idle', role: 'dad' }}, classList: makeClassList(), style: makeTrackedStyle() }},
      getElementById: id => ({{ petPlayLayer: layer, orb, core, face }}[id] || null),
      querySelector: sel => (sel === '.stage' ? stage : null),
      querySelectorAll: sel => (sel === '.eye u' ? pupils : []),
      createElement: () => ({{ className: '', style: makeTrackedStyle() }}),
      addEventListener: () => {{}},
      removeEventListener: () => {{}},
    }};

    // 1. Anchor ignores displaced #core getBoundingClientRect and aligns with .stage (40px + 143px -> y=363)
    const anchor = playMod.readOrbAnchor(doc, 1280, 800);

    // 2. Chase reaches bubble & only pops on true surface contact; popped slot never shifts remaining bubble slots
    let pendingRaf = null;
    let randIdx = 0;
    const play = playMod.createPetPlay(doc, {{
      rand: () => ((++randIdx) * 0.61803398875) % 1,
      setTimeout: () => 1,
      clearTimeout: () => {{}},
      requestAnimationFrame: fn => {{ pendingRaf = fn; return 1; }},
      cancelAnimationFrame: () => {{ pendingRaf = null; }},
    }});
    play.attach();
    const bubbleNodes = layer.children.filter(n => n.className.includes('pp-bubble'));
    play.triggerPlay('bubbles');

    // Step frames until Xiaomai pops a bubble or max 150 frames (~5s at 33ms)
    let nowMs = 1000;
    let firstPopAt = -1;
    let maxOrbShift = 0;
    let minGapBeforePop = Infinity;
    const initialCount = play.getState().bubbleCount;
    for (let i = 0; i < 150 && pendingRaf; i++) {{
      const fn = pendingRaf;
      pendingRaf = null;
      nowMs += 34;
      fn(nowMs);
      const m = orb.style.transform.match(/translate3d\\(([^p]+)px,([^p]+)px/);
      if (m) {{
        maxOrbShift = Math.max(maxOrbShift, Math.hypot(parseFloat(m[1]), parseFloat(m[2])));
      }}
      const curCount = play.getState().bubbleCount;
      if (firstPopAt < 0 && curCount < initialCount) {{
        firstPopAt = i;
        break;
      }}
      // Measure nearest active bubble edge gap to current #core center
      const ox = anchor.x + (m ? parseFloat(m[1]) : 0);
      const oy = anchor.y + (m ? parseFloat(m[2]) : 0);
      for (const n of bubbleNodes) {{
        if (parseFloat(n.style.opacity) > 0.05) {{
          const bm = n.style.transform.match(/translate3d\\(([^p]+)px,([^p]+)px,0\\) scale\\(([^)]+)\\)/);
          if (bm) {{
            const bx = parseFloat(bm[1]), by = parseFloat(bm[2]), br = 28 * parseFloat(bm[3]);
            minGapBeforePop = Math.min(minGapBeforePop, Math.hypot(bx - ox, by - oy) - (anchor.r + br));
          }}
        }}
      }}
    }}

    // Popping slot 0 via hitTest keeps bubble[1] in bubbleNodes[1] (no slot shift!)
    play.triggerPlay('bubbles');
    if (pendingRaf) {{ const fn = pendingRaf; pendingRaf = null; fn(8000); }}
    if (pendingRaf) {{ const fn = pendingRaf; pendingRaf = null; fn(8040); }}
    const slot0ClassBefore = bubbleNodes[0].className;
    const slot1ClassBefore = bubbleNodes[1].className;
    const pos1Before = bubbleNodes[1].style.transform;
    const match0 = bubbleNodes[0].style.transform.match(/translate3d\\(([^p]+)px,([^p]+)px/);
    const hit0 = match0 ? play.hitTest(parseFloat(match0[1]), parseFloat(match0[2])) : false;
    if (pendingRaf) {{ const fn = pendingRaf; pendingRaf = null; fn(8080); }}
    const slot0Hidden = bubbleNodes[0].style.opacity === '0';
    const slot1Visible = parseFloat(bubbleNodes[1].style.opacity) > 0;
    const bubbleSlotsAfter = layer.children.filter(n => n.className.includes('pp-bubble'));
    const slot0ClassKept = bubbleSlotsAfter[0] === bubbleNodes[0] && bubbleNodes[0].className === slot0ClassBefore;
    const slot1ClassKept = bubbleSlotsAfter[1] === bubbleNodes[1] && bubbleNodes[1].className === slot1ClassBefore;
    const pos1After = bubbleNodes[1].style.transform;
    const dy1 = (parseFloat((pos1After.match(/,([^p]+)px/) || [0, 0])[1]) - parseFloat((pos1Before.match(/,([^p]+)px/) || [0, 0])[1]));

    // Redundant opacity writes are skipped once alpha plateaus at 0.92
    const wBefore = bubbleNodes[1].style.opacityWrites;
    for (let k = 0; k < 25 && pendingRaf; k++) {{
      const fn = pendingRaf; pendingRaf = null; fn(8200 + k * 34);
    }}
    const wAfter = bubbleNodes[1].style.opacityWrites;

    console.log(JSON.stringify({{
      anchor,
      rollMs: playMod.ROLL_DURATION_MS,
      yawnMs: playMod.YAWN_DURATION_MS,
      firstPopAt,
      maxOrbShift,
      minGapBeforePop,
      hit0,
      slot0Hidden,
      slot1Visible,
      slot0ClassKept,
      slot1ClassKept,
      dy1,
      opacityWritesIn25Frames: wAfter - wBefore,
    }}));
    """
    res = run_node(script)
    assert res['anchor'] == {'x': 640, 'y': 363, 'r': 112}
    assert res['rollMs'] >= 2650
    assert res['yawnMs'] >= 3100
    assert res['firstPopAt'] > 5
    assert res['maxOrbShift'] > 40
    assert res['minGapBeforePop'] <= 12
    assert res['hit0'] is True
    assert res['slot0Hidden'] is True
    assert res['slot1Visible'] is True
    assert res['slot0ClassKept'] is True
    assert res['slot1ClassKept'] is True
    assert -10.0 < res['dy1'] < 0.0
    assert res['opacityWritesIn25Frames'] < 25


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_halo_zero_dark_disc_and_gentle_bubble_pause():
    play_css = PET_PLAY_CSS.read_text(encoding='utf-8')
    star_before = play_css.split('.starfield-backdrop::before', 1)[1].split('}', 1)[0]
    assert '.orb::before' not in play_css
    assert '.glows' not in play_css
    assert 'rgba(3, 6, 18' not in star_before
    assert 'rgba(0, 0, 0, 0)' not in play_css
    for glow_cls in ('.g-idle', '.g-listening', '.g-thinking', '.g-speaking', '.g-connecting'):
        assert glow_cls not in play_css
    firefly_block = play_css.split('.pp-firefly', 1)[1].split('}', 1)[0]
    assert 'transparent' not in firefly_block and 'rgba(0, 0, 0, 0)' not in firefly_block

    script = f"""
    const playMod = require({json.dumps(str(PET_PLAY_JS))});
    function makeClassList() {{
      const set = new Set();
      return {{
        add: (...a) => a.forEach(c => set.add(c)),
        remove: (...a) => a.forEach(c => set.delete(c)),
        contains: c => set.has(c),
        list: () => Array.from(set).sort(),
      }};
    }}
    function makeStyle() {{
      return {{ transform: '', opacity: '', transition: '', setProperty() {{}}, removeProperty() {{}}, getPropertyValue: () => '' }};
    }}
    const layer = {{ children: [], appendChild(n) {{ this.children.push(n); }} }};
    Object.defineProperty(layer, 'textContent', {{ get: () => '', set: () => {{ layer.children = []; }} }});
    const orb = {{ id: 'orb', offsetLeft: 428, offsetTop: 40, offsetWidth: 360, offsetHeight: 360, style: makeStyle() }};
    const core = {{ id: 'core', offsetWidth: 224 }};
    const face = {{ id: 'face', offsetWidth: 224, style: makeStyle() }};
    const doc = {{
      hidden: false,
      documentElement: {{ classList: makeClassList() }},
      body: {{ dataset: {{ state: 'idle', role: 'dad' }}, classList: makeClassList(), style: makeStyle() }},
      getElementById: id => ({{ petPlayLayer: layer, orb, core, face }}[id] || null),
      querySelector: () => null,
      querySelectorAll: () => [],
      createElement: () => ({{ className: '', style: makeStyle() }}),
      addEventListener: () => {{}},
      removeEventListener: () => {{}},
    }};
    let pendingRaf = null, randIdx = 0;
    const play = playMod.createPetPlay(doc, {{
      rand: () => ((++randIdx) * 0.61803398875) % 1,
      setTimeout: () => 1,
      clearTimeout: () => {{}},
      requestAnimationFrame: fn => {{ pendingRaf = fn; return 1; }},
      cancelAnimationFrame: () => {{ pendingRaf = null; }},
    }});
    play.attach();
    play.triggerPlay('bubbles');
    let nowMs = 1000;
    const initialCount = play.getState().bubbleCount;
    let popped = false;
    let happyDuringPause = false;
    let pausedFlagOnPop = false;
    let maxPauseShift = 0;
    let popX = 0, popY = 0;
    let resumedCurious = false;
    for (let i = 0; i < 200 && pendingRaf; i++) {{
      const fn = pendingRaf; pendingRaf = null; nowMs += 34; fn(nowMs);
      const st = play.getState();
      const m = orb.style.transform.match(/translate3d\\(([^p]+)px,([^p]+)px/);
      const ox = m ? parseFloat(m[1]) : 0;
      const oy = m ? parseFloat(m[2]) : 0;
      if (!popped && st.bubbleCount < initialCount) {{
        popped = true;
        popX = ox; popY = oy;
        pausedFlagOnPop = st.bubblePaused;
        happyDuringPause = doc.body.classList.contains('pet-play-happy');
      }} else if (popped && st.bubblePaused) {{
        maxPauseShift = Math.max(maxPauseShift, Math.hypot(ox - popX, oy - popY));
      }} else if (popped && !st.bubblePaused) {{
        resumedCurious = doc.body.classList.contains('pet-play-curious');
        break;
      }}
    }}
    console.log(JSON.stringify({{
      bubbleMs: playMod.BUBBLE_DURATION_MS,
      bubbleEase: playMod.BUBBLE_TRACK_BOUNDS.ease,
      popped, pausedFlagOnPop, happyDuringPause, maxPauseShift, resumedCurious,
    }}));
    """
    res = run_node(script)
    assert res['bubbleMs'] >= 10800
    assert res['bubbleEase'] <= 0.095
    assert res['popped'] is True
    assert res['pausedFlagOnPop'] is True
    assert res['happyDuringPause'] is True
    assert res['maxPauseShift'] < 18.0
    assert res['resumedCurious'] is True


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_corona_smooth_color_interpolation_soft_wake_bell_and_screen_wake_double_raf():
    import re
    app_src = APP_JS.read_text(encoding='utf-8')
    app_css_src = (WEB_V2 / 'app.css').read_text(encoding='utf-8')
    hero_css_src = PET_HERO_CSS.read_text(encoding='utf-8')

    assert 'cubic-bezier(.22, 1, .36, 1)' in app_css_src
    assert '.85s cubic-bezier(.22, 1, .36, 1)' in app_css_src
    assert '.8s cubic-bezier(.22, 1, .36, 1)' in app_css_src
    assert '.85s cubic-bezier(.22, 1, .36, 1)' in hero_css_src
    assert '.5 * Math.max(0, 1 - t / .6) ** 2' not in app_src
    assert 'animation: spin' not in app_css_src
    assert re.search(r'body\[data-state="[^"]+"\]\s*\{\s*--c[12]', app_css_src) is None
    assert re.search(r'body\[data-role="crab"\]\[data-state="[^"]+"\]\s*\{\s*--c[12]', hero_css_src) is None

    def extract(pattern: str, flags: int = 0) -> str:
        m = re.search(pattern, app_src, flags)
        assert m is not None
        return m.group(0)

    wake_block = extract(r'function createScreenWakeController\(.*?\n\}\n', re.DOTALL)
    color_block = extract(r'const CORONA_COLOR_MS = 800;.*?\nfunction fillFor\(state\) \{.*?\n\}\n', re.DOTALL)
    bell_block = extract(r'function listeningWakeBell\(t\) \{.*?\n\}', re.DOTALL)
    shape_block = extract(r'const STATE_BAR_SPEC = \{.*?\nfunction shapeOf\(state, v, p, t, out\) \{.*?\n\}', re.DOTALL)
    live_block = extract(r'function syncLiveSubtitle\(v, p\) \{.*?\nfunction drawLive\(v, p\) \{.*?\n\}', re.DOTALL)
    const_line = extract(r'const BARS = \d+, R_IN = \d+, BAR_W = \d+, REST = \d+, REACH = \d+;')

    script = f"""
    {wake_block}
    const STILL = false;
    {const_line}
    let role = 'dad', stateName = 'idle';
    const palette = {{
      'dad': {{ c1: '#aab4e6' }},
      'crab': {{ c1: '#ffb8e6' }},
    }};
    const cx = {{
      createRadialGradient: () => {{ throw new Error('must not create multi-color radial gradient'); }},
    }};
    const els = {{
      corona: {{ style: {{ transform: 'scale(1.2)' }} }},
      core: {{ style: {{ transform: 'scale(1.2)' }} }},
      mouth: {{ style: {{ transform: '' }} }},
      micRing: {{ style: {{ transform: '' }} }},
      pending: null,
    }};
    const $ = id => els[id];
    const level = {{ state: 'speaking' }};
    global.window = {{}};
    global.document = {{ body: {{ dataset: {{ get state() {{ return stateName; }}, get role() {{ return role; }} }} }} }};
    global.getComputedStyle = () => ({{
      getPropertyValue: () => palette[role].c1,
    }});
    {color_block}
    {bell_block}
    {shape_block}
    {live_block}

    // 1. Corona stays a single pure color across all states without multi-color interpolation
    const fills = {{}};
    for (const st of ['idle', 'connecting', 'listening', 'thinking', 'speaking']) {{
      stateName = st;
      fills[st] = fillFor(st);
    }}

    // 2. Shape across states is uniform and restrained (no spinning comet, no 3-lobe flare, max len <= REST + REACH <= 14)
    const shapes = {{}};
    for (const st of ['idle', 'connecting', 'listening', 'thinking', 'speaking']) {{
      const out = new Float32Array(BARS * 2);
      shapeOf(st, 1.0, 2.5, 0.5, out);
      const lens = Array.from({{ length: BARS }}, (_, i) => out[i * 2]);
      shapes[st] = {{ min: Math.min(...lens), max: Math.max(...lens) }};
    }}

    // 3. drawLive keeps corona and core unscaled while mouth tracks speaking volume
    drawLive(0.8, 1.0);
    const liveTransforms = {{
      corona: els.corona.style.transform,
      core: els.core.style.transform,
      mouth: els.mouth.style.transform,
    }};

    // 4. Listening wake bell starts at 0, peaks softly <= 0.16 around 0.25s, settles to 0 by 0.75s
    const bell0 = listeningWakeBell(0);
    const bell025 = listeningWakeBell(0.25);
    const bell075 = listeningWakeBell(0.75);

    // 5. Screen-off wake double-rAF isolation: removes screen-off first, defers state & corona until 2nd rAF
    const rafs = [];
    const ctrl = createScreenWakeController({{
      initialOff: true,
      requestAnimationFrame: fn => {{ rafs.push(fn); return rafs.length; }},
    }});
    let isOff = true, applied = [], stopCount = 0;
    const hooks = {{
      setScreenOff: v => {{ isOff = v; }},
      stopRaf: () => {{ stopCount++; }},
      getState: () => 'listening',
      applyState: (st, startCorona) => applied.push({{ st, startCorona, isOff }}),
    }};
    const deferred = ctrl.sync(false, 'listening', hooks);
    const appliedImmediately = applied.length;
    const isOffImmediately = isOff;
    if (rafs.length) rafs.shift()();
    const appliedAfterRaf1 = applied.length;
    if (rafs.length) rafs.shift()();
    const appliedAfterRaf2 = applied.slice();

    delete global.window;
    delete global.document;
    delete global.getComputedStyle;
    console.log(JSON.stringify({{
      fills, shapes, liveTransforms, maxPossibleLen: REST + REACH,
      bell0, bell025, bell075,
      deferred, appliedImmediately, isOffImmediately, appliedAfterRaf1, appliedAfterRaf2,
    }}));
    """
    res = run_node(script)
    assert res['maxPossibleLen'] <= 14
    for st in ('idle', 'connecting', 'listening', 'thinking', 'speaking'):
        assert res['fills'][st] == 'rgb(170,180,230)'
        assert abs(res['shapes'][st]['min'] - res['shapes'][st]['max']) < 1e-6
        assert res['shapes'][st]['max'] <= 14.01
    assert res['liveTransforms']['corona'] == ''
    assert res['liveTransforms']['core'] == ''
    assert res['liveTransforms']['mouth'].startswith('scaleY(')
    assert res['bell0'] == 0
    assert abs(res['bell025'] - 0.16) < 1e-6
    assert res['bell075'] == 0
    assert res['deferred'] is True
    assert res['appliedImmediately'] == 0
    assert res['isOffImmediately'] is False
    assert res['appliedAfterRaf1'] == 0
    assert res['appliedAfterRaf2'] == [{'st': 'listening', 'startCorona': True, 'isOff': False}]


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_hud_pointer_renew_ptt_defer_and_hit_handled_reset():
    script = f"""
    const playMod = require({json.dumps(str(PET_PLAY_JS))});
    function makeClassList() {{
      const set = new Set();
      return {{
        add: (...a) => a.forEach(c => set.add(c)),
        remove: (...a) => a.forEach(c => set.delete(c)),
        contains: c => set.has(c),
      }};
    }}
    const micBtn = {{ id: 'btnMic', classList: makeClassList() }};
    const doc = {{
      hidden: false,
      documentElement: {{ classList: makeClassList() }},
      body: {{ dataset: {{ state: 'idle', role: 'dad' }}, classList: makeClassList(), style: {{ setProperty() {{}}, removeProperty() {{}} }} }},
      getElementById: id => (id === 'btnMic' ? micBtn : null),
      querySelector: () => null,
      querySelectorAll: () => [],
      addEventListener: () => {{}},
      removeEventListener: () => {{}},
    }};
    let nowMs = 0, nextId = 1;
    const queue = new Map();
    const fakeSetTimeout = (fn, delay) => {{ const id = nextId++; queue.set(id, {{ at: nowMs + delay, fn }}); return id; }};
    const fakeClearTimeout = id => queue.delete(id);
    function advanceTo(targetMs) {{
      while (true) {{
        let earliest = null;
        for (const [id, t] of queue.entries()) {{
          if (t.at <= targetMs && (!earliest || t.at < earliest.at)) earliest = {{ id, ...t }};
        }}
        if (!earliest) break;
        queue.delete(earliest.id);
        nowMs = earliest.at;
        earliest.fn();
      }}
      nowMs = targetMs;
    }}
    const play = playMod.createPetPlay(doc, {{
      rand: () => 0.4,
      now: () => nowMs,
      setTimeout: fakeSetTimeout,
      clearTimeout: fakeClearTimeout,
      requestAnimationFrame: () => 1,
      cancelAnimationFrame: () => {{}},
    }});
    play.attach();

    const blankTarget = {{ closest: () => null }};
    const micTarget = {{ closest: sel => (sel.includes('.controls') || sel.includes('#btnMic') ? {{}} : null) }};

    // 1. pointerdown on #btnMic/.controls renews HUD timer even without click
    play.revealHud();
    advanceTo(4000);
    play.onPointerDown({{ target: micTarget, clientX: 640, clientY: 740 }});
    play.onPointerUp();
    advanceTo(7000);
    const keptAfterMicPointerDown = doc.body.classList.contains('hud-revealed');

    // 2. Active PTT (.hold on #btnMic) defers auto-hide past 5.5s until released + 5.5s
    micBtn.classList.add('hold');
    play.onPointerDown({{ target: micTarget, clientX: 640, clientY: 740 }});
    advanceTo(15000);
    const keptDuringHoldPtt = doc.body.classList.contains('hud-revealed');
    micBtn.classList.remove('hold');
    play.onPointerUp();
    advanceTo(20000);
    const keptBeforeReleaseWindow = doc.body.classList.contains('hud-revealed');
    advanceTo(20600);
    const hiddenAfterReleaseWindow = !doc.body.classList.contains('hud-revealed');

    // 3. Prop drag (pointerdown hit + pointercancel / pointerup without click) clears hitHandled
    play.triggerPlay('firefly');
    play.onPointerDown({{ target: blankTarget, clientX: 640 + 240, clientY: 380 - 80 }});
    play.onPointerCancel();
    play.onClick({{ target: blankTarget }});
    const hudAfterCancelThenBlankClick = doc.body.classList.contains('hud-revealed');
    play.hideHud();

    play.triggerPlay('firefly');
    play.onPointerDown({{ target: blankTarget, clientX: 640 + 240, clientY: 380 - 80 }});
    play.onPointerUp();
    advanceTo(nowMs + 1);
    play.onClick({{ target: blankTarget }});
    const hudAfterUpTimeoutThenBlankClick = doc.body.classList.contains('hud-revealed');

    console.log(JSON.stringify({{
      keptAfterMicPointerDown, keptDuringHoldPtt,
      keptBeforeReleaseWindow, hiddenAfterReleaseWindow,
      hudAfterCancelThenBlankClick, hudAfterUpTimeoutThenBlankClick,
    }}));
    """
    res = run_node(script)
    assert res['keptAfterMicPointerDown'] is True
    assert res['keptDuringHoldPtt'] is True
    assert res['keptBeforeReleaseWindow'] is True
    assert res['hiddenAfterReleaseWindow'] is True
    assert res['hudAfterCancelThenBlankClick'] is True
    assert res['hudAfterUpTimeoutThenBlankClick'] is True
