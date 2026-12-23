"""Unit tests for M2-3 autonomous idle yard life (web/v2/pet-idle.js)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB_V2 = Path(__file__).resolve().parent.parent / 'web' / 'v2'
PET_IDLE_JS = WEB_V2 / 'pet-idle.js'
PET_TOUCH_JS = WEB_V2 / 'pet-touch.js'
INDEX_HTML = WEB_V2 / 'index.html'
PET_HERO_CSS = WEB_V2 / 'pet-hero.css'
APP_JS = WEB_V2 / 'app.js'


def run_node(script: str):
    out = subprocess.run(
        ['node', '-e', script],
        capture_output=True, text=True, check=True,
    )
    return json.loads(out.stdout)


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_pose_roam_and_action_sampling_bounds():
    script = f"""
    const m = require({json.dumps(str(PET_IDLE_JS))});
    const coldSamples = [];
    const nextSamples = [];
    const holdSamples = [];
    const poses = [];
    const actions = [];
    let last = '';
    let lastAct = '';
    for (let i = 0; i < 40; i++) {{
      const r = (i * 0.6180339887) % 1;
      coldSamples.push(m.sampleWaitMs(true, () => r));
      nextSamples.push(m.sampleWaitMs(false, () => r));
      holdSamples.push(m.sampleHoldMs(() => r));
      const p = m.pickNextPose(last, () => r);
      poses.push(p);
      if (p.id === last) throw new Error('repeated consecutive pose: ' + p.id);
      last = p.id;
      const act = m.pickNextAction(lastAct, true, () => r);
      if (act === lastAct) throw new Error('repeated consecutive action: ' + act);
      actions.push(act);
      lastAct = act;
    }}
    const roamPts = m.generateRoamWaypoints(() => 0.42);
    const noChipActions = Array.from({{ length: 20 }}, (_, i) => m.pickNextAction('', false, () => (i * 0.19) % 1));
    const sweepPlan = m.buildLookPlan('look-left', () => 0.1);
    console.log(JSON.stringify({{
      minCold: Math.min(...coldSamples),
      maxCold: Math.max(...coldSamples),
      minNext: Math.min(...nextSamples),
      maxNext: Math.max(...nextSamples),
      minHold: Math.min(...holdSamples),
      maxHold: Math.max(...holdSamples),
      uniquePoses: new Set(poses.map(p => p.id)).size,
      uniqueActions: Array.from(new Set(actions)).sort(),
      noChipHasNudge: noChipActions.includes('nudge_bubble'),
      roamLen: roamPts.length,
      roamMaxX: Math.max(...roamPts.map(pt => Math.abs(pt.x))),
      roamMinY: Math.min(...roamPts.map(pt => pt.y)),
      roamMaxY: Math.max(...roamPts.map(pt => pt.y)),
      sweepOppositeSides: sweepPlan.steps[0].pose.side !== sweepPlan.steps[1].pose.side,
    }}));
    """
    res = run_node(script)
    assert res['minCold'] > 5000 and res['maxCold'] <= 6800
    assert res['minNext'] >= 10000 and res['maxNext'] <= 16000
    assert res['minHold'] >= 2500 and res['maxHold'] <= 3500
    assert res['uniquePoses'] >= 4
    assert res['uniqueActions'] == ['look', 'nudge_bubble', 'roam', 'sniff_mic', 'stretch']
    assert res['noChipHasNudge'] is False
    assert res['roamLen'] == 4 and res['roamMaxX'] <= 200
    assert res['roamMinY'] >= -46 and res['roamMaxY'] <= 62
    assert res['sweepOppositeSides'] is True


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_idle_yard_interactions_and_zero_delay_yield():
    script = f"""
    const m = require({json.dumps(str(PET_IDLE_JS))});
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
        setProperty: (k, v) => {{ map[k] = v; }},
        removeProperty: k => {{ delete map[k]; }},
        snapshot: () => ({{ ...map }}),
      }};
    }}
    const chip = {{ classList: makeClassList() }};
    const micRing = {{ classList: makeClassList() }};
    const btnMic = {{ classList: makeClassList() }};
    const modals = new Set();
    const doc = {{
      documentElement: {{ classList: makeClassList() }},
      body: {{ dataset: {{ state: 'idle' }}, classList: makeClassList(), style: makeStyle() }},
      getElementById: id => (id === 'micRing' ? micRing : id === 'btnMic' ? btnMic : null),
      querySelector: sel => (modals.has(sel) ? {{}} : null),
      querySelectorAll: sel => (sel === '#chips .chip' ? [chip] : []),
      addEventListener: () => {{}},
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

    let fetchCalls = 0;
    global.fetch = () => {{ fetchCalls += 1; return Promise.resolve({{ ok: true }}); }};

    const idle = m.createPetIdle(doc, {{
      rand: () => 0.35,
      setTimeout: fakeSetTimeout,
      clearTimeout: fakeClearTimeout,
      now: () => nowMs,
    }});

    // 1. Cold start respects >5s gate before launching first action
    idle.sync('idle');
    advanceTo(4900);
    const before5sCls = doc.body.classList.list();
    advanceTo(6200);
    const after5sPhase = idle.getState().phase;
    const after5sAction = idle.getState().activeAction;

    // 2. Nudge bubble triggers chip .nudge-feedback on contact and cleans up
    idle.triggerAction('nudge_bubble');
    const nudgeBodyCls = doc.body.classList.list();
    advanceTo(6200 + 1650);
    const chipFeedbackOn = chip.classList.contains('nudge-feedback');
    advanceTo(6200 + 3900);
    const chipFeedbackAfter = chip.classList.contains('nudge-feedback');

    // 3. Sniff mic safely skips when #btnMic is hidden in pure idle, and works when HUD is revealed
    idle.triggerAction('sniff_mic');
    const sniffHiddenAction = idle.getState().activeAction;
    const micGlowHidden = btnMic.classList.contains('mic-nudge-glow');
    doc.body.classList.add('hud-revealed');
    idle.triggerAction('sniff_mic');
    const sniffBodyCls = doc.body.classList.list();
    advanceTo(6200 + 3900 + 1350);
    const micResonanceOn = micRing.classList.contains('mic-resonance');
    const micGlowOn = btnMic.classList.contains('mic-nudge-glow');

    // 4. Leaving idle (listening) clears body + micRing + chip + all timers at 0ms
    doc.body.dataset.state = 'listening';
    idle.sync('listening');
    const wakeBodyCls = doc.body.classList.list().filter(c => c !== 'hud-revealed');
    const wakeMicRing = micRing.classList.list();
    const wakeBtnMic = btnMic.classList.list();
    const pendingAfterWake = queue.size;

    // 5. Roam sets 4 waypoints CSS vars
    doc.body.classList.remove('hud-revealed');
    doc.body.dataset.state = 'idle';
    idle.triggerAction('roam');
    const roamCls = doc.body.classList.list();
    const roamVars = doc.body.style.snapshot();
    idle.noteInteraction(true);
    const afterTouchCls = doc.body.classList.list();

    console.log(JSON.stringify({{
      before5sCls, after5sPhase, after5sAction,
      nudgeBodyCls, chipFeedbackOn, chipFeedbackAfter,
      sniffHiddenAction, micGlowHidden, sniffBodyCls, micResonanceOn, micGlowOn,
      wakeBodyCls, wakeMicRing, wakeBtnMic, pendingAfterWake,
      roamCls, hasRoamX4: '--roam-x4' in roamVars, afterTouchCls, fetchCalls,
    }}));
    """
    res = run_node(script)
    assert res['before5sCls'] == []
    assert res['after5sPhase'] != 'waiting' and res['after5sAction'] != ''
    assert res['nudgeBodyCls'] == ['pet-idle-nudge']
    assert res['chipFeedbackOn'] is True and res['chipFeedbackAfter'] is False
    assert res['sniffHiddenAction'] == 'roam' and res['micGlowHidden'] is False
    assert sorted(c for c in res['sniffBodyCls'] if c != 'hud-revealed') == ['pet-idle-sniff']
    assert res['micResonanceOn'] is True and res['micGlowOn'] is True
    assert res['wakeBodyCls'] == []
    assert res['wakeMicRing'] == [] and res['wakeBtnMic'] == []
    assert res['pendingAfterWake'] == 0
    assert res['roamCls'] == ['pet-idle-roam'] and res['hasRoamX4'] is True
    assert res['afterTouchCls'] == []
    assert res['fetchCalls'] == 0


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_idle_yield_captures_computed_matrix_and_resets_via_raf():
    script = f"""
    const m = require({json.dumps(str(PET_IDLE_JS))});
    function makeClassList() {{
      const set = new Set();
      return {{ add: (...a) => a.forEach(c => set.add(c)), remove: (...a) => a.forEach(c => set.delete(c)), contains: c => set.has(c) }};
    }}
    const orb = {{ id: 'orb', offsetWidth: 360, style: {{ transition: '', transform: '' }} }};
    const face = {{ id: 'face', offsetWidth: 224, style: {{ transition: '', transform: '' }} }};
    const doc = {{
      documentElement: {{ classList: makeClassList() }},
      body: {{ dataset: {{ state: 'idle' }}, classList: makeClassList(), style: {{ setProperty() {{}}, removeProperty() {{}}, getPropertyValue: () => '' }} }},
      getElementById: id => (id === 'orb' ? orb : id === 'face' ? face : null),
      querySelector: () => null,
      querySelectorAll: () => [],
      addEventListener: () => {{}},
    }};
    global.window = {{
      getComputedStyle: el => ({{ transform: el.id === 'orb' ? 'matrix(1, 0, 0, 1, 95, -24)' : 'matrix(1, 0, 0, 1, -8, 2)' }}),
    }};
    let pendingRafs = [];
    const idle = m.createPetIdle(doc, {{
      requestAnimationFrame: fn => {{ pendingRafs.push(fn); return pendingRafs.length; }},
    }});
    idle.triggerAction('roam');
    doc.body.dataset.state = 'listening';
    idle.yieldNow(true);
    const frozenOrb = orb.style.transform;
    const transitionBeforeRaf = orb.style.transition;
    const hasRaf1 = pendingRafs.length > 0;
    if (pendingRafs.length) pendingRafs.shift()();
    const transitionAfterRaf1 = orb.style.transition;
    const afterRaf1Orb = orb.style.transform;
    const hasRaf2 = pendingRafs.length > 0;
    while (pendingRafs.length) pendingRafs.shift()();
    const afterRaf2Orb = orb.style.transform;
    delete global.window;
    console.log(JSON.stringify({{ frozenOrb, transitionBeforeRaf, hasRaf1, transitionAfterRaf1, afterRaf1Orb, hasRaf2, afterRaf2Orb }}));
    """
    res = run_node(script)
    assert res['frozenOrb'] == 'matrix(1, 0, 0, 1, 95, -24)'
    assert res['transitionBeforeRaf'] == 'none'
    assert res['hasRaf1'] is True
    assert '0.45s' in res['transitionAfterRaf1']
    assert res['afterRaf1Orb'] == 'matrix(1, 0, 0, 1, 95, -24)'
    assert res['hasRaf2'] is True
    assert res['afterRaf2Orb'] == 'none'


def test_v2_assets_wire_pet_idle():
    html = INDEX_HTML.read_text(encoding='utf-8')
    css = PET_HERO_CSS.read_text(encoding='utf-8')
    app_js = APP_JS.read_text(encoding='utf-8')
    touch_js = PET_TOUCH_JS.read_text(encoding='utf-8')
    assert '/static/v2/pet-idle.js' in html
    assert 'window.PetIdle.sync(shown)' in app_js
    assert 'window.PetIdle' in touch_js
    for marker in (
        'pet-idle-look',
        'pet-idle-roam',
        'pet-idle-nudge',
        'pet-idle-sniff',
        'nudge-feedback',
        'mic-resonance',
        'mic-nudge-glow',
        '@keyframes petIdleRoam',
        '@keyframes petMicResonance',
    ):
        assert marker in css
