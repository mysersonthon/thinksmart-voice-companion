"""Unit tests for M2-7 Dad & Little Crab role theme, enrollment UI, and greeting (web/v2/pet-role.js)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB_V2 = Path(__file__).resolve().parent.parent / 'web' / 'v2'
PET_ROLE_JS = WEB_V2 / 'pet-role.js'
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
def test_pet_role_theme_enrollment_and_greeting():
    script = f"""
    const roleMod = require({json.dumps(str(PET_ROLE_JS))});

    function makeClassList() {{
      const set = new Set();
      return {{
        add: (...a) => a.forEach(c => set.add(c)),
        remove: (...a) => a.forEach(c => set.delete(c)),
        toggle: (c, f) => (f === undefined ? (set.has(c) ? set.delete(c) : set.add(c)) : (f ? set.add(c) : set.delete(c))),
        contains: c => set.has(c),
      }};
    }}
    function makeNode(id) {{
      return {{
        id,
        hidden: false,
        disabled: false,
        textContent: '',
        classList: makeClassList(),
        style: {{}},
        attrs: {{}},
        listeners: {{}},
        setAttribute(k, v) {{ this.attrs[k] = v; }},
        addEventListener(ev, fn) {{ this.listeners[ev] = fn; }},
      }};
    }}
    const ids = [
      'rolePill', 'roleLabel', 'petGreetBubble',
      'roleBtnDad', 'roleBtnCrab',
      'enrollDadStatus', 'enrollCrabStatus',
      'enrollDadBtn', 'enrollCrabBtn', 'delDadBtn', 'delCrabBtn',
      'enrollBox', 'enrollHint', 'enrollFill', 'enrollCancelBtn',
      'autoGreetSwitch', 'autoGreetNote',
    ];
    const nodes = Object.fromEntries(ids.map(id => [id, makeNode(id)]));
    const doc = {{
      body: {{ dataset: {{ state: 'idle' }}, classList: makeClassList() }},
      getElementById: id => nodes[id] || null,
    }};

    const calls = [];
    const roleCtrl = roleMod.createPetRole(doc, {{
      post: (url, data) => {{ calls.push([url, data]); return Promise.resolve({{ ok: true }}); }},
      toast: () => {{}},
    }});
    roleCtrl.attach();

    // 1. Default dad role
    roleCtrl.sync({{ status: {{ speaker: {{ role: 'dad', label: '爸爸', enrolled: {{ dad: true, crab: false }}, auto_greet: true }} }} }}, 'idle');
    const dadRole = doc.body.dataset.role;
    const dadPillText = nodes.roleLabel.textContent;
    const dadDelHidden = nodes.delDadBtn.hidden;
    const crabDelHidden = nodes.delCrabBtn.hidden;

    // 2. Crab role with active quiet greeting
    roleCtrl.sync({{
      status: {{
        speaker: {{
          role: 'crab', label: '小螃蟹',
          enrolled: {{ dad: true, crab: true }},
          auto_greet: true, greeting: true, greet_text: '小螃蟹来啦',
        }},
      }},
    }}, 'idle');
    const crabRole = doc.body.dataset.role;
    const crabPillText = nodes.roleLabel.textContent;
    const greetCls = doc.body.classList.contains('pet-greeting');
    const greetText = nodes.petGreetBubble.textContent;
    const greetVisible = !nodes.petGreetBubble.hidden;

    // 3. Enrolling shows progress bar and disables buttons
    roleCtrl.sync({{
      status: {{
        speaker: {{
          role: 'crab', label: '小螃蟹',
          enrolled: {{ dad: true, crab: true }},
          enrolling: {{ role: 'crab', label: '小螃蟹', progress: 65 }},
          auto_greet: true,
        }},
      }},
    }}, 'idle');
    const enrollVisible = !nodes.enrollBox.hidden;
    const enrollFill = nodes.enrollFill.style.transform;
    const enrollBtnDisabled = nodes.enrollCrabBtn.disabled;

    // 4. Click auto-greet switch posts setting
    nodes.autoGreetSwitch.listeners.click();

    console.log(JSON.stringify({{
      dadRole, dadPillText, dadDelHidden, crabDelHidden,
      crabRole, crabPillText, greetCls, greetText, greetVisible,
      enrollVisible, enrollFill, enrollBtnDisabled, calls,
    }}));
    """
    res = run_node(script)
    assert res['dadRole'] == 'dad'
    assert res['dadPillText'] == '爸爸模式'
    assert res['dadDelHidden'] is False
    assert res['crabDelHidden'] is True
    assert res['crabRole'] == 'crab'
    assert res['crabPillText'] == '小螃蟹模式'
    assert res['greetCls'] is True
    assert res['greetText'] == '小螃蟹来啦'
    assert res['greetVisible'] is True
    assert res['enrollVisible'] is True
    assert res['enrollFill'] == 'scaleX(0.65)'
    assert res['enrollBtnDisabled'] is True
    assert res['calls'] == [['/api/speaker/settings', {'auto_greet': False}]]


def test_v2_assets_wire_pet_role_without_core_i_trap():
    html = INDEX_HTML.read_text(encoding='utf-8')
    css = PET_HERO_CSS.read_text(encoding='utf-8')
    app_css = (WEB_V2 / 'app.css').read_text(encoding='utf-8')
    play_css = (WEB_V2 / 'pet-play.css').read_text(encoding='utf-8')
    app_js = APP_JS.read_text(encoding='utf-8')
    assert '/static/v2/pet-role.js' in html
    assert 'class="core-role-crab"' in html
    assert '<i class="core-role-crab"' not in html
    assert 'id="rolePill"' in html
    assert 'id="speakerCard"' in html
    assert 'window.PetRole.sync(ui, shown)' in app_js
    assert app_js.index('window.PetRole.sync(ui, shown)') < app_js.index('syncScreenOff(shown)')
    assert 'body[data-role="crab"]' in css
    assert '.core .core-role-crab' in css
    # Multi-color background glow layers & state color jumps must stay cleanly removed
    for removed in ('class="glows"', 'glow-role-crab', 'gc-thinking', 'g-speaking', 'c-speaking', 'c-thinking', 'c-connecting'):
        assert removed not in html
    for removed_css in ('.glows', '.glow-role-crab', '.gc-thinking', '.g-speaking', '.c-speaking', '.c-thinking', '.c-connecting'):
        assert removed_css not in app_css
        assert removed_css not in css
        assert removed_css not in play_css
    assert 'background-color:' in css
    assert 'body.pet-greeting[data-state="idle"]' in css


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_role_switch_snaps_corona_color_immediately_without_dad_blue_residue():
    import re
    app_src = APP_JS.read_text(encoding='utf-8')
    def extract(pattern: str) -> str:
        m = re.search(pattern, app_src, re.DOTALL)
        assert m is not None
        return m.group(0)

    color_block = extract(r'const CORONA_COLOR_MS = 800;.*?\nfunction fillFor\(state\) \{.*?\n\}\n')
    set_corona_block = extract(r'function setCorona\(state.*?\n\}\n')
    apply_block = extract(r'function applyShownState\(state, startCorona\) \{.*?\n\}\n')

    script = f"""
    const STILL = false, BARS = 48, R_IN = 126, REST = 4, REACH = 10;
    const ANG = Array.from({{ length: BARS }}, (_, i) => i / BARS * Math.PI * 2);
    const COS = ANG.map(Math.cos), SIN = ANG.map(Math.sin);
    const cur = new Float32Array(BARS * 2), from = new Float32Array(BARS * 2);
    const isLive = s => s === 'listening' || s === 'speaking';
    const palette = {{
      'dad': {{ c1: '#aab4e6' }},
      'crab': {{ c1: '#f090d8' }},
    }};
    const drawnColors = [];
    const cx = {{
      createRadialGradient: () => {{ throw new Error('must not create multi-color radial gradient'); }},
    }};
    const els = {{
      corona: {{ style: {{ transform: '' }} }},
      core: {{ style: {{ transform: '' }} }},
      micRing: {{ style: {{ transform: '' }} }},
      mouth: {{ style: {{ transform: '' }} }},
    }};
    const $ = id => els[id];
    global.document = {{
      body: {{ dataset: {{ state: 'idle', role: 'dad' }}, classList: {{ contains: () => false }} }},
    }};
    global.getComputedStyle = el => (el === els.corona
      ? {{ transform: 'none' }}
      : {{ getPropertyValue: () => palette[document.body.dataset.role].c1 }});
    global.performance = {{ now: () => 1000 }};
    global.requestAnimationFrame = () => 1;
    global.cancelAnimationFrame = () => {{}};
    function shapeOf() {{}}
    function drawBars() {{
      const col = fillFor(document.body.dataset.state || 'idle');
      drawnColors.push({{ state: document.body.dataset.state, role: document.body.dataset.role, col }});
    }}
    function drawLive() {{}}
    function levelLoop() {{}}
    const level = {{ target: 0, value: 0, phase: 0, raf: 0, last: 0, state: '', role: '', since: 0, mix: 1 }};

    {color_block}
    {set_corona_block}
    {apply_block}

    // 1. Initial dad idle paints pure single dad blue
    applyShownState('idle', true);
    const afterDadIdle = {{ mix: coronaColor.mix, c1: coronaColor.curC1.slice(), drawn: drawnColors[drawnColors.length - 1] }};

    // 2. Role changes dad -> crab while shown stays 'idle': must snap immediately to crab pink (no dad blue residue)
    document.body.dataset.role = 'crab';
    applyShownState('idle', true);
    const afterCrabIdle = {{ mix: coronaColor.mix, key: coronaColor.key, c1: coronaColor.curC1.slice(), drawn: drawnColors[drawnColors.length - 1] }};

    // 3. Subsequent state transitions (listening -> thinking -> speaking) keep single pure crab color with zero state jump
    applyShownState('listening', true);
    const wakeListening = {{ mix: coronaColor.mix, key: coronaColor.key, drawn: drawnColors[drawnColors.length - 1] }};
    applyShownState('thinking', true);
    const wakeThinking = {{ mix: coronaColor.mix, key: coronaColor.key, drawn: drawnColors[drawnColors.length - 1] }};
    applyShownState('speaking', true);
    const wakeSpeaking = {{ mix: coronaColor.mix, key: coronaColor.key, drawn: drawnColors[drawnColors.length - 1] }};

    delete global.document; delete global.getComputedStyle; delete global.performance;
    delete global.requestAnimationFrame; delete global.cancelAnimationFrame;
    console.log(JSON.stringify({{ afterDadIdle, afterCrabIdle, wakeListening, wakeThinking, wakeSpeaking }}));
    """
    res = run_node(script)
    assert res['afterDadIdle']['drawn']['col'] == 'rgb(170,180,230)'
    assert res['afterCrabIdle']['mix'] == 1
    assert res['afterCrabIdle']['key'] == 'crab'
    assert res['afterCrabIdle']['c1'] == [240, 144, 216]
    assert res['afterCrabIdle']['drawn']['col'] == 'rgb(240,144,216)'
    for st in ('wakeListening', 'wakeThinking', 'wakeSpeaking'):
        assert res[st]['mix'] == 1
        assert res[st]['key'] == 'crab'
        assert res[st]['drawn']['col'] == 'rgb(240,144,216)'
