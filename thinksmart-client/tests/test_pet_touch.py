"""Unit tests for M2-2 silent multi-stage touch & petting interactions (web/v2/pet-touch.js)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB_V2 = Path(__file__).resolve().parent.parent / 'web' / 'v2'
PET_TOUCH_JS = WEB_V2 / 'pet-touch.js'
INDEX_HTML = WEB_V2 / 'index.html'
PET_HERO_CSS = WEB_V2 / 'pet-hero.css'


def run_node(script: str):
    out = subprocess.run(
        ['node', '-e', script],
        capture_output=True, text=True, check=True,
    )
    return json.loads(out.stdout)


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_circle_hit_zone_and_reaction_selectors():
    script = f"""
    const m = require({json.dumps(str(PET_TOUCH_JS))});
    console.log(JSON.stringify({{
      centerHit: m.isInsideCircle(0, 0, 112),
      edgeHit: m.isInsideCircle(80, 75, 112),
      cornerMiss: m.isInsideCircle(110, 110, 112),
      crownHappy: m.classifyTapZone(0.1, -0.55, 'r'),
      bellyTickle: m.classifyTapZone(0.0, 0.55, 'r'),
      leftCheek: m.classifyTapZone(-0.4, 0.1, 'r'),
      rightCheek: m.classifyTapZone(0.4, 0.1, 'l'),
      centerToggleR: m.classifyTapZone(0.0, 0.1, 'r'),
      centerToggleL: m.classifyTapZone(0.0, 0.1, 'l'),
      poke1: m.choosePokeReaction(1, 'l').classes,
      poke3DodgeR: m.choosePokeReaction(3, 'l').classes,
      poke4DodgeL: m.choosePokeReaction(4, 'r').classes,
      poke5Pout: m.choosePokeReaction(5, 'l').classes,
      poke6Dizzy: m.choosePokeReaction(6, 'l').classes,
      poke7Shy: m.choosePokeReaction(7, 'r').classes,
      poke8Dodge: m.choosePokeReaction(8, 'l').classes,
      pet1: m.choosePetVariant(1, 'l'),
      pet2: m.choosePetVariant(2, 'r'),
      pet3: m.choosePetVariant(3, 'l'),
    }}));
    """
    res = run_node(script)
    assert res == {
        'centerHit': True,
        'edgeHit': True,
        'cornerMiss': False,
        'crownHappy': 'happy',
        'bellyTickle': 'tickle',
        'leftCheek': 'wink-l',
        'rightCheek': 'wink-r',
        'centerToggleR': 'wink-r',
        'centerToggleL': 'wink-l',
        'poke1': ['pet-wink', 'pet-wink-l'],
        'poke3DodgeR': ['pet-dodge', 'pet-dodge-r'],
        'poke4DodgeL': ['pet-dodge', 'pet-dodge-l'],
        'poke5Pout': ['pet-pout'],
        'poke6Dizzy': ['pet-dizzy'],
        'poke7Shy': ['pet-shy'],
        'poke8Dodge': ['pet-dodge', 'pet-dodge-r'],
        'pet1': ['pet-happy', 'pet-nuzzle', 'pet-nuzzle-l'],
        'pet2': ['pet-happy', 'pet-hop'],
        'pet3': ['pet-starry'],
    }


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_multi_stage_touch_state_machine_and_zero_delay_yield():
    script = f"""
    const m = require({json.dumps(str(PET_TOUCH_JS))});
    function makeClassList() {{
      const set = new Set();
      return {{
        add: (...a) => a.forEach(c => set.add(c)),
        remove: (...a) => a.forEach(c => set.delete(c)),
        contains: c => set.has(c),
        list: () => Array.from(set).sort(),
      }};
    }}
    const listeners = {{}};
    const core = {{
      offsetWidth: 224,
      getBoundingClientRect: () => ({{ left: 528, top: 200, width: 224, height: 224 }}),
      addEventListener: (ev, fn) => {{ listeners[ev] = fn; }},
    }};
    const orb = {{ offsetWidth: 360 }};
    const modals = new Set();
    const doc = {{
      body: {{ dataset: {{ state: 'idle' }}, classList: makeClassList() }},
      getElementById: id => (id === 'core' ? core : id === 'orb' ? orb : null),
      querySelector: sel => (modals.has(sel) ? {{}} : null),
    }};
    const sfx = [];
    global.fetch = (_url, opts) => {{
      sfx.push(JSON.parse(opts.body).kind);
      return Promise.resolve({{ ok: true }});
    }};

    const pet = m.createPetTouch(doc);
    pet.attach();

    function tap(x, y, id) {{
      listeners.pointerdown({{ pointerId: id, clientX: x, clientY: y, preventDefault() {{}} }});
      listeners.pointerup({{ pointerId: id, clientX: x, clientY: y }});
      return doc.body.classList.list();
    }}

    // 1. Pokes 1-2 -> wink + bounce; Poke 3 -> dodge opposite side; Poke 6 -> dizzy; Poke 7 -> shy
    const poke1 = tap(600, 320, 1);
    const poke2 = tap(600, 320, 2);
    const poke3 = tap(600, 320, 3);
    tap(600, 320, 4);
    tap(600, 320, 5);
    const poke6 = tap(600, 320, 6);
    const poke7 = tap(600, 320, 7);

    // 2. Yield immediately when leaving idle (0ms)
    doc.body.dataset.state = 'listening';
    pet.sync('listening');
    const afterYield = doc.body.classList.list();

    // 3. Ignored when modal open, sleeping, or not idle
    tap(640, 250, 8);
    const whileListening = doc.body.classList.list();

    doc.body.dataset.state = 'idle';
    modals.add('#settings.on');
    tap(640, 250, 9);
    const whileSettings = doc.body.classList.list();

    // 4. Tap belly/chin -> tickle
    modals.clear();
    const afterBelly = tap(640, 380, 10);

    // 5. Crown pet / swipe cycles through nuzzle -> hop -> starry (silent when sleeping)
    pet.reset();
    const pet1 = tap(610, 245, 11);
    const pet2 = tap(670, 245, 12);
    listeners.pointerdown({{ pointerId: 13, clientX: 610, clientY: 312, preventDefault() {{}} }});
    listeners.pointermove({{ pointerId: 13, clientX: 645, clientY: 312 }});
    const pet3 = doc.body.classList.list();
    listeners.pointerup({{ pointerId: 13, clientX: 645, clientY: 312 }});
    const sfxBeforeSleep = sfx.slice();
    doc.body.classList.add('sleeping');
    tap(610, 245, 14);
    pet.reset();

    console.log(JSON.stringify({{
      poke1, poke2, poke3, poke6, poke7,
      afterYield, whileListening, whileSettings,
      afterBelly, pet1, pet2, pet3, sfxBeforeSleep, sfxAfterSleep: sfx
    }}));
    """
    res = run_node(script)
    assert res['poke1'] == ['pet-bounce', 'pet-wink', 'pet-wink-l']
    assert res['poke2'] == ['pet-bounce', 'pet-wink', 'pet-wink-l']
    assert res['poke3'] == ['pet-bounce', 'pet-dodge', 'pet-dodge-r']
    assert res['poke6'] == ['pet-dizzy']
    assert res['poke7'] == ['pet-shy']
    assert res['afterYield'] == []
    assert res['whileListening'] == []
    assert res['whileSettings'] == []
    assert res['afterBelly'] == ['pet-tickle']
    assert res['pet1'] == ['pet-happy', 'pet-nuzzle', 'pet-nuzzle-l']
    assert res['pet2'] == ['pet-happy', 'pet-hop']
    assert res['pet3'] == ['pet-starry']
    assert res['sfxBeforeSleep'] == [
        'poke', 'poke', 'dodge', 'dodge', 'dodge', 'dizzy', 'shy',
        'tickle', 'pet', 'pet', 'starry',
    ]
    assert res['sfxAfterSleep'] == res['sfxBeforeSleep']


def test_v2_assets_wire_pet_touch():
    html = INDEX_HTML.read_text(encoding='utf-8')
    css = PET_HERO_CSS.read_text(encoding='utf-8')
    assert '/static/v2/pet-touch.js' in html
    for marker in (
        '@keyframes petJelly',
        '@keyframes petDizzyWobble',
        '@keyframes petTickleWiggle',
        '@keyframes petHappyHop',
        'body[data-state="idle"].pet-dodge-l .orb',
        'body[data-state="idle"].pet-shy .orb',
        'body[data-state="idle"].pet-starry .eye-b::after',
    ):
        assert marker in css
