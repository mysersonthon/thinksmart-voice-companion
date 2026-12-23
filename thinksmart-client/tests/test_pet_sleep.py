"""Unit tests for M2-5 peaceful deep sleep and zero-snap smooth wake-up (web/v2/pet-sleep.js)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB_V2 = Path(__file__).resolve().parent.parent / 'web' / 'v2'
PET_SLEEP_JS = WEB_V2 / 'pet-sleep.js'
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
def test_sleep_delays_and_smooth_touch_or_voice_wake():
    script = f"""
    const sleepMod = require({json.dumps(str(PET_SLEEP_JS))});
    const idleMod = require({json.dumps(str(PET_IDLE_JS))});
    const touchMod = require({json.dumps(str(PET_TOUCH_JS))});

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
      }};
    }}

    const listeners = {{}};
    const modals = new Set();
    const core = {{
      offsetWidth: 224,
      getBoundingClientRect: () => ({{ left: 528, top: 200, width: 224, height: 224 }}),
      addEventListener: (ev, fn) => {{ listeners[ev] = fn; }},
    }};
    const orb = {{ offsetWidth: 360, appendChild: () => {{}} }};
    const sleepZzz = {{ id: 'sleepZzz' }};
    const doc = {{
      documentElement: {{ classList: makeClassList() }},
      body: {{ dataset: {{ state: 'idle' }}, classList: makeClassList(), style: makeStyle() }},
      getElementById: id => (id === 'core' ? core : id === 'orb' ? orb : id === 'sleepZzz' ? sleepZzz : null),
      querySelector: sel => (modals.has(sel) ? {{}} : null),
      querySelectorAll: () => [],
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

    global.window = {{}};
    const idle = idleMod.createPetIdle(doc, {{
      rand: () => 0.3,
      setTimeout: fakeSetTimeout,
      clearTimeout: fakeClearTimeout,
      now: () => nowMs,
    }});
    const touch = touchMod.createPetTouch(doc);
    touch.attach();
    const petSleep = sleepMod.createPetSleep(doc, {{
      setTimeout: fakeSetTimeout,
      clearTimeout: fakeClearTimeout,
      now: () => nowMs,
    }});
    global.window.PetIdle = idle;
    global.window.PetTouch = touch;
    global.window.PetSleep = petSleep;

    // 1. Daytime idle NEVER auto-sleeps even past 5 minutes
    petSleep.sync({{ status: {{ sleep: {{ active: false }} }} }}, 'idle');
    idle.sync('idle');
    const dayHasTimer = petSleep.getState().hasSleepTimer;
    advanceTo(310000);
    const dayAfter310s = petSleep.getState().phase;
    const dayCls = doc.body.classList.list();

    // 2. Nighttime sleep hours (22:00-07:00) cold start waits 15s then enters pet-sleeping
    doc.body.classList.add('sleeping');
    petSleep.sync({{ status: {{ sleep: {{ active: true }} }} }}, 'idle');
    advanceTo(310000 + 14000);
    const nightBefore15s = petSleep.getState().phase;
    advanceTo(310000 + 15500);
    const nightAfter15s = petSleep.getState().phase;
    const sleepingCls = doc.body.classList.list();
    const idleBlockedDuringSleep = idleMod.canStartIdle(doc);
    const touchBlockedDuringSleep = touchMod.canInteract(doc);

    // 3. Tap while sleeping enters smooth 1250ms .pet-waking WITHOUT firing touch wink/bounce
    listeners.pointerdown({{ pointerId: 1, clientX: 600, clientY: 320, preventDefault() {{}} }});
    petSleep.onActivity();
    listeners.pointerup({{ pointerId: 1, clientX: 600, clientY: 320 }});
    const touchWakingCls = doc.body.classList.list();
    const touchWakingPhase = petSleep.getState().phase;
    const touchBlockedWhileWaking = touchMod.canInteract(doc);
    advanceTo(310000 + 15500 + 1230);
    const stillWakingAt1230 = doc.body.classList.contains('pet-waking');
    advanceTo(310000 + 15500 + 1270);
    const awakeAfter1250Cls = doc.body.classList.list();
    const awakeAfter1250Phase = petSleep.getState().phase;

    // 4. Post-wake during sleep hours waits 20s, then sleeps; voice wake smoothly wakes across listening state
    advanceTo(310000 + 15500 + 1270 + 19000);
    const sleepHoursBefore20s = petSleep.getState().phase;
    advanceTo(310000 + 15500 + 1270 + 20500);
    const sleepHoursAfter20s = petSleep.getState().phase;

    doc.body.dataset.state = 'listening';
    petSleep.sync({{ status: {{ sleep: {{ active: true }} }} }}, 'listening');
    const voiceWakeMidCls = doc.body.classList.list();
    const voiceWakeMidPhase = petSleep.getState().phase;
    advanceTo(310000 + 15500 + 1270 + 20500 + 1300);
    const voiceWakeDoneCls = doc.body.classList.list();
    const voiceWakeDonePhase = petSleep.getState().phase;

    // 5. Exiting sleep hours while sleeping wakes smoothly to daytime awake
    doc.body.dataset.state = 'idle';
    petSleep.sync({{ status: {{ sleep: {{ active: true }} }} }}, 'idle');
    petSleep.enterSleep();
    doc.body.classList.remove('sleeping');
    petSleep.sync({{ status: {{ sleep: {{ active: false }} }} }}, 'idle');
    const morningWakePhase = petSleep.getState().phase;

    // 6. Delay helper returns null during daytime, 15s cold / 20s post-wake during sleep hours
    const sleepDelayCold = sleepMod.computeSleepDelayMs(true, false);
    const sleepDelayPostWake = sleepMod.computeSleepDelayMs(true, true);
    const sleepDelayDay = sleepMod.computeSleepDelayMs(false, false);

    console.log(JSON.stringify({{
      dayHasTimer, dayAfter310s, dayCls,
      nightBefore15s, nightAfter15s, sleepingCls,
      idleBlockedDuringSleep, touchBlockedDuringSleep,
      touchWakingCls, touchWakingPhase, touchBlockedWhileWaking,
      stillWakingAt1230, awakeAfter1250Cls, awakeAfter1250Phase,
      sleepHoursBefore20s, sleepHoursAfter20s,
      voiceWakeMidCls, voiceWakeMidPhase, voiceWakeDoneCls, voiceWakeDonePhase,
      morningWakePhase, sleepDelayCold, sleepDelayPostWake, sleepDelayDay,
    }}));
    """
    res = run_node(script)
    assert res['dayHasTimer'] is False
    assert res['dayAfter310s'] == 'awake'
    assert 'pet-sleeping' not in res['dayCls']
    assert res['nightBefore15s'] == 'awake'
    assert res['nightAfter15s'] == 'sleeping'
    assert res['sleepingCls'] == ['pet-sleeping', 'sleeping']
    assert res['idleBlockedDuringSleep'] is False
    assert res['touchBlockedDuringSleep'] is False
    assert res['touchWakingCls'] == ['pet-waking', 'sleeping']
    assert res['touchWakingPhase'] == 'waking'
    assert res['touchBlockedWhileWaking'] is False
    assert res['stillWakingAt1230'] is True
    assert res['awakeAfter1250Cls'] == ['sleeping']
    assert res['awakeAfter1250Phase'] == 'awake'
    assert res['sleepHoursBefore20s'] == 'awake'
    assert res['sleepHoursAfter20s'] == 'sleeping'
    assert res['voiceWakeMidCls'] == ['pet-waking', 'sleeping']
    assert res['voiceWakeMidPhase'] == 'waking'
    assert res['voiceWakeDoneCls'] == ['sleeping']
    assert res['voiceWakeDonePhase'] == 'awake'
    assert res['morningWakePhase'] == 'waking'
    assert res['sleepDelayCold'] == 15000
    assert res['sleepDelayPostWake'] == 20000
    assert res['sleepDelayDay'] is None


def test_v2_assets_wire_pet_sleep():
    html = INDEX_HTML.read_text(encoding='utf-8')
    css = PET_HERO_CSS.read_text(encoding='utf-8')
    app_js = APP_JS.read_text(encoding='utf-8')
    assert '/static/v2/pet-sleep.js' in html
    assert 'class="eye-sleep"' in html
    assert 'id="sleepZzz"' in html
    assert 'window.PetSleep.sync(ui, shown)' in app_js
    for marker in (
        '.eye-sleep',
        '.sleep-zzz',
        'body.pet-sleeping[data-state="idle"]',
        'body[data-state].pet-waking',
        '@keyframes petWakeEyes',
        '@keyframes petSleepZzz',
        '@keyframes petSnoreMouth',
    ):
        assert marker in css
