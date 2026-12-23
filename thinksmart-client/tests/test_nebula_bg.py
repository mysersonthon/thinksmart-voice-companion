"""Unit tests for full-screen unified star pool Astra (nebula-bg.js), WebKitGTK GPU transitions, and elevated mic layout."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB_V2 = Path(__file__).resolve().parent.parent / 'web' / 'v2'
NEBULA_JS = WEB_V2 / 'nebula-bg.js'
PET_PLAY_CSS = WEB_V2 / 'pet-play.css'
PET_HERO_CSS = WEB_V2 / 'pet-hero.css'
INDEX_HTML = WEB_V2 / 'index.html'
APP_JS = WEB_V2 / 'app.js'
STARFIELD_WEBP = WEB_V2 / 'assets' / 'starfield-bg.webp'


def eval_node_json(js_code: str):
    proc = subprocess.run(
        ['node', '-e', js_code],
        capture_output=True, text=True, encoding='utf-8', timeout=15, check=True,
    )
    return json.loads(proc.stdout.strip())


def test_static_starfield_webp_asset_exists_and_is_dark_1280x800():
    from PIL import Image, ImageStat
    assert STARFIELD_WEBP.is_file()
    with Image.open(STARFIELD_WEBP) as im:
        assert im.size == (1280, 800)
        assert im.format == 'WEBP'
        mean_rgb = ImageStat.Stat(im.convert('RGB')).mean
        assert max(mean_rgb) < 35.0


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_unified_160_star_pool_word_bounds_and_exclusion_zones():
    script = f"""
    const mod = require({json.dumps(str(NEBULA_JS))});
    const targets = mod.buildWordTargets('Astra');
    const xs = targets.map(t => t.x);
    const ys = targets.map(t => t.y);
    const minX = Math.min(...xs);
    const maxX = Math.max(...xs);
    const minY = Math.min(...ys);
    const maxY = Math.max(...ys);
    const letterCounts = {{}};
    for (const t of targets) letterCounts[t.letter] = (letterCounts[t.letter] || 0) + 1;

    const pool = mod.buildStarPool();
    const wordStars = pool.filter(s => !s.isAmbient);
    const ambientStars = pool.filter(s => s.isAmbient);
    const tiers = {{}};
    for (const s of pool) tiers[s.tier] = (tiers[s.tier] || 0) + 1;

    const anyDormantExcluded = pool.some(s => mod.isExcludedPoint(s.sx, s.sy));
    const anyAmbientTargetExcluded = ambientStars.some(s => mod.isExcludedPoint(s.tx, s.ty));
    const quadrants = {{
      left: pool.filter(s => s.sx < 400).length,
      right: pool.filter(s => s.sx > 880).length,
      bottom: pool.filter(s => s.sy > 520).length,
      top: pool.filter(s => s.sy < 220).length,
    }};
    const maxGatherEnd = Math.max(...pool.map(s => s.gatherDelay + s.gatherDuration));
    const minGatherDelay = Math.min(...pool.map(s => s.gatherDelay));
    const maxGatherDelay = Math.max(...pool.map(s => s.gatherDelay));
    const minGatherDur = Math.min(...pool.map(s => s.gatherDuration));
    const maxGatherDur = Math.max(...pool.map(s => s.gatherDuration));
    const maxDisperseEnd = Math.max(...pool.map(s => s.disperseDelay + s.disperseDuration));
    const minDormantOp = Math.min(...pool.map(s => s.dormantOpacity));
    const maxDormantOp = Math.max(...pool.map(s => s.dormantOpacity));
    const minWordOp = Math.min(...wordStars.map(s => s.activeOpacity));
    const maxWordOp = Math.max(...wordStars.map(s => s.activeOpacity));
    const minWordScale = Math.min(...wordStars.map(s => s.activeScale));
    const maxWordScale = Math.max(...wordStars.map(s => s.activeScale));
    const inStaticCore = targets.filter(t => Math.hypot(t.x - 640, t.y - 363) <= 112).length;
    const inStaticCoreNonT = targets.filter(t => t.letter !== 't' && Math.hypot(t.x - 640, t.y - 363) <= 112).length;
    const aTargets = targets.filter(t => t.letter === 'a');
    const aMinY = Math.min(...aTargets.map(t => t.y));
    const inTitle = targets.filter(t => t.x >= 530 && t.x <= 750 && t.y >= 551 && t.y <= 607).length;
    const stageCenterExcluded = mod.isExcludedPoint(640, 363);
    const titleBoxExcluded = mod.isExcludedPoint(640, 580);
    const inIdleAirCapsule = targets.filter(t => t.x > 858 && t.y < 76).length;
    const bottomCenterSkyCount = pool.filter(s => s.sx >= 460 && s.sx <= 820 && s.sy >= 690 && s.sy <= 776).length;
    const topAmbientCount = ambientStars.filter(s => s.ty < 280).length;

    console.log(JSON.stringify({{
      screenW: mod.SCREEN_W,
      screenH: mod.SCREEN_H,
      wordBox: mod.WORD_BOX,
      totalStars: mod.TOTAL_STARS,
      ambientCount: mod.AMBIENT_COUNT,
      targetCount: targets.length,
      letterCounts,
      minX, maxX, minY, maxY,
      width: maxX - minX,
      height: maxY - minY,
      centerX: (minX + maxX) / 2,
      centerY: (minY + maxY) / 2,
      aMinY,
      inStaticCore, inStaticCoreNonT, inTitle, inIdleAirCapsule,
      stageCenterExcluded, titleBoxExcluded,
      bottomCenterSkyCount, topAmbientCount,
      poolLen: pool.length,
      wordStarLen: wordStars.length,
      ambientStarLen: ambientStars.length,
      tiers,
      anyDormantExcluded,
      anyAmbientTargetExcluded,
      quadrants,
      minGatherDelay, maxGatherDelay,
      minGatherDur, maxGatherDur,
      maxGatherEnd, maxDisperseEnd,
      minDormantOp, maxDormantOp,
      minWordOp, maxWordOp,
      minWordScale, maxWordScale,
      timing: mod.TIMING,
    }}));
    """
    res = eval_node_json(script)
    assert res['screenW'] == 1280 and res['screenH'] == 800
    assert 170 <= res['wordBox']['x'] <= 220
    assert 48 <= res['wordBox']['y'] <= 68
    assert 840 <= res['wordBox']['w'] <= 940
    assert 190 <= res['wordBox']['h'] <= 220
    assert 250 <= res['wordBox']['y'] + res['wordBox']['h'] <= 278
    assert res['totalStars'] == 160 and res['ambientCount'] == 18
    assert res['targetCount'] == 142
    assert res['letterCounts'] == {'A': 33, 's': 27, 't': 25, 'r': 23, 'a': 34}
    assert 170 <= res['minX'] and res['maxX'] <= 1110
    assert 48 <= res['minY'] and res['maxY'] <= 278
    assert 840 <= res['width'] <= 940
    assert 195 <= res['height'] <= 225
    assert abs(res['centerX'] - 640) <= 15
    assert 135 <= res['centerY'] <= 195
    assert res['aMinY'] >= 115
    assert res['inStaticCore'] <= 3
    assert res['inStaticCoreNonT'] == 0
    assert res['inTitle'] == 0
    assert res['stageCenterExcluded'] is True
    assert res['titleBoxExcluded'] is True
    assert res['inIdleAirCapsule'] == 0
    assert res['bottomCenterSkyCount'] >= 3
    assert res['topAmbientCount'] >= 3
    assert res['poolLen'] == 160
    assert res['wordStarLen'] == 142 and res['ambientStarLen'] == 18
    assert res['tiers'] == {'hero': 16, 'mid': 72, 'dim': 72}
    assert 0.38 <= res['minDormantOp'] and res['maxDormantOp'] <= 0.72
    assert 0.76 <= res['minWordOp'] and res['maxWordOp'] <= 0.98
    assert 1.04 <= res['minWordScale'] and res['maxWordScale'] <= 1.28
    assert res['anyDormantExcluded'] is False
    assert res['anyAmbientTargetExcluded'] is False
    assert all(v >= 15 for v in res['quadrants'].values())
    assert 0 <= res['minGatherDelay'] and res['maxGatherDelay'] <= 500
    assert 2400 <= res['minGatherDur'] and res['maxGatherDur'] <= 3100
    assert res['maxGatherEnd'] <= res['timing']['gatherMs']
    assert res['maxDisperseEnd'] <= res['timing']['disperseMs']
    assert res['timing']['bootDelayMs'] == 1500
    assert res['timing']['sparseIntervalMs'] == 26000
    assert res['timing']['wakeCooldownMs'] == 12000


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_astra_full_lifecycle_32ms_commit_zero_raf_and_scatter_back():
    script = f"""
    const mod = require({json.dumps(str(NEBULA_JS))});
    function makeClassList(initial = []) {{
      const set = new Set(initial);
      return {{
        add: (...a) => a.forEach(c => set.add(c)),
        remove: (...a) => a.forEach(c => set.delete(c)),
        contains: c => set.has(c),
        list: () => Array.from(set).sort(),
      }};
    }}
    function makeSpan() {{
      const vars = {{}};
      return {{
        className: '',
        style: {{
          transform: '',
          opacity: '',
          vars,
          setProperty: (k, v) => {{ vars[k] = v; }},
        }},
        classList: makeClassList(),
      }};
    }}
    let appendCallsAfterAttach = 0;
    const sky = {{
      id: 'nebulaBg',
      children: [],
      textContent: '',
      classList: makeClassList(['astra-sky']),
      appendChild(node) {{
        appendCallsAfterAttach += 1;
        if (node && node.isFrag) this.children.push(...node.children);
        else this.children.push(node);
      }},
    }};
    Object.defineProperty(sky, 'textContent', {{
      get: () => '',
      set: () => {{ sky.children = []; }},
    }});
    const listeners = {{}};
    const doc = {{
      hidden: false,
      defaultView: {{ location: {{ search: '' }} }},
      documentElement: {{ classList: makeClassList() }},
      body: {{ dataset: {{ state: 'idle', role: 'dad' }}, classList: makeClassList() }},
      getElementById: id => (id === 'nebulaBg' ? sky : null),
      createElement: () => makeSpan(),
      createDocumentFragment: () => ({{
        isFrag: true,
        children: [],
        appendChild(n) {{ this.children.push(n); }},
      }}),
      addEventListener: (ev, fn) => {{ listeners[ev] = fn; }},
      removeEventListener: ev => {{ delete listeners[ev]; }},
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

    const neb = mod.createNebulaBg(doc, {{
      now: () => nowMs,
      setTimeout: fakeSetTimeout,
      clearTimeout: fakeClearTimeout,
    }});
    const attached = neb.attach();
    appendCallsAfterAttach = 0;
    const initial = neb.getState();
    const childCount = sky.children.length;
    const dormantTransform0 = sky.children[0].style.transform;
    const stepRet = neb.step(100);

    // Boot trigger fires at 1500ms -> gather starts, is-moving + is-gather added, body.astra-active set,
    // BUT transform stays dormant during 32ms WebKitGTK anti-coalescing commit window.
    advanceTo(1510);
    const gatherPreCommit = neb.getState();
    const preCommitClasses = sky.classList.list();
    const preCommitTransform0 = sky.children[0].style.transform;
    const activeInGather = doc.body.classList.contains('astra-active');

    // After 32ms commit window (1532ms) -> word transforms applied!
    advanceTo(1540);
    const gatherPostCommit = neb.getState();
    const wordTransform0 = sky.children[0].style.transform;

    // After gatherMs (1532 + 3200 = 4732ms) -> static hold (is-moving removed, astra-active kept)
    advanceTo(4750);
    const holdState = neb.getState();
    const holdClasses = sky.classList.list();
    const activeInHold = doc.body.classList.contains('astra-active');

    // After holdMs (4732 + 3800 = 8532ms) -> disperse starts (is-moving + is-disperse, 32ms commit)
    advanceTo(8550);
    const dispersePreCommit = neb.getState();
    const disperseClasses = sky.classList.list();
    advanceTo(8580);
    const disperseTransform0 = sky.children[0].style.transform;

    // After disperseMs (8564 + 2600 = 11164ms) -> back to dormant, next sparse cycle scheduled
    advanceTo(11200);
    const dormantState = neb.getState();
    const dormantClasses = sky.classList.list();
    const activeAfterDormant = doc.body.classList.contains('astra-active');

    neb.triggerWord('Astra');
    advanceTo(11300);
    const childCountAfterReTrigger = sky.children.length;

    neb.destroy();
    const afterDestroy = neb.getState();

    console.log(JSON.stringify({{
      attached,
      childCount,
      appendCallsAfterAttach,
      childCountAfterReTrigger,
      stepRet,
      initial,
      dormantTransform0,
      gatherPreCommit,
      preCommitClasses,
      preCommitTransform0,
      activeInGather,
      gatherPostCommit,
      wordTransform0,
      holdState,
      holdClasses,
      activeInHold,
      dispersePreCommit,
      disperseClasses,
      disperseTransform0,
      dormantState,
      dormantClasses,
      activeAfterDormant,
      afterDestroy,
      remainingChildren: sky.children.length,
    }}));
    """
    res = eval_node_json(script)
    assert res['attached'] is True
    assert res['childCount'] == 160
    assert res['appendCallsAfterAttach'] == 0
    assert res['childCountAfterReTrigger'] == 160
    assert res['stepRet'] is False
    assert res['initial']['phase'] == 'dormant' and res['initial']['rafActive'] is False
    assert res['gatherPreCommit']['phase'] == 'gather' and res['gatherPreCommit']['rafActive'] is False
    assert 'is-moving' in res['preCommitClasses'] and 'is-gather' in res['preCommitClasses']
    assert res['preCommitTransform0'] == res['dormantTransform0']
    assert res['activeInGather'] is True
    assert res['gatherPostCommit']['wordBlend'] == 1
    assert res['wordTransform0'] != res['dormantTransform0']
    assert res['holdState']['phase'] == 'hold' and res['holdState']['rafActive'] is False
    assert 'is-moving' not in res['holdClasses']
    assert res['activeInHold'] is True
    assert res['dispersePreCommit']['phase'] == 'disperse'
    assert 'is-moving' in res['disperseClasses'] and 'is-disperse' in res['disperseClasses']
    assert res['disperseTransform0'] == res['dormantTransform0']
    assert res['dormantState']['phase'] == 'dormant' and res['dormantState']['hasScheduleTimer'] is True
    assert 'is-moving' not in res['dormantClasses']
    assert res['activeAfterDormant'] is False
    assert res['afterDestroy']['supported'] is False and res['remainingChildren'] == 0


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_voice_0ms_yield_hard_freeze_still_mode_and_minimal_mock_fallback():
    script = f"""
    const mod = require({json.dumps(str(NEBULA_JS))});
    function makeClassList(initial = []) {{
      const set = new Set(initial);
      return {{
        add: (...a) => a.forEach(c => set.add(c)),
        remove: (...a) => a.forEach(c => set.delete(c)),
        contains: c => set.has(c),
        list: () => Array.from(set).sort(),
      }};
    }}
    function makeSpan() {{
      return {{
        className: '',
        style: {{ transform: '', opacity: '', setProperty: () => {{}} }},
        classList: makeClassList(),
      }};
    }}
    const sky = {{
      children: [],
      classList: makeClassList(['astra-sky']),
      appendChild(n) {{ this.children.push(n); }},
    }};
    Object.defineProperty(sky, 'textContent', {{ get: () => '', set: () => {{ sky.children = []; }} }});
    const doc = {{
      hidden: false,
      defaultView: {{ location: {{ search: '?word=1' }} }},
      documentElement: {{ classList: makeClassList() }},
      body: {{ dataset: {{ state: 'idle', role: 'dad' }}, classList: makeClassList() }},
      getElementById: id => (id === 'nebulaBg' ? sky : null),
      createElement: () => makeSpan(),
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

    const neb = mod.createNebulaBg(doc, {{ now: () => nowMs, setTimeout: fakeSetTimeout, clearTimeout: fakeClearTimeout }});
    neb.attach();
    advanceTo(5000); // now in hold

    // 1. Voice wakeup yields astra-active at 0ms and smoothly returns to dormant in 440ms
    doc.body.dataset.state = 'listening';
    neb.sync(null, 'listening');
    const yieldImmediate = {{
      state: neb.getState(),
      astraActive: doc.body.classList.contains('astra-active'),
      wordActiveFn: neb.isWordActive(),
      skyClasses: sky.classList.list(),
    }};
    advanceTo(5500);
    const afterYield = neb.getState();

    // 2. Hard freeze (screen-off) snaps immediately to dormant with 0 timers
    doc.body.dataset.state = 'idle';
    nowMs = 30000;
    neb.triggerWord('Astra');
    advanceTo(30100);
    doc.body.classList.add('screen-off');
    neb.sync(null, 'idle');
    const afterScreenOff = {{
      state: neb.getState(),
      astraActive: doc.body.classList.contains('astra-active'),
      skyClasses: sky.classList.list(),
      pendingTimers: queue.size,
    }};

    // 3. still mode + ?word=1 jumps to static hold without body.astra-active or is-moving
    doc.body.classList.remove('screen-off');
    doc.documentElement.classList.add('still');
    neb.sync(null, 'idle');
    const stillState = {{
      state: neb.getState(),
      astraActive: doc.body.classList.contains('astra-active'),
      skyClasses: sky.classList.list(),
    }};
    neb.destroy();

    // 4. Minimal doc lacking createElement safely degrades without throwing
    const minDoc = {{
      hidden: false,
      documentElement: {{ classList: makeClassList() }},
      body: {{ dataset: {{ state: 'idle' }}, classList: makeClassList() }},
      getElementById: () => ({{ classList: makeClassList() }}),
    }};
    const minNeb = mod.createNebulaBg(minDoc);
    const minOk = minNeb.attach();
    minNeb.sync(null, 'listening');
    minNeb.triggerWord('Astra');
    minNeb.setPaused(true);
    minNeb.destroy();

    console.log(JSON.stringify({{
      yieldImmediate,
      afterYield,
      afterScreenOff,
      stillState,
      minOk,
      minState: minNeb.getState(),
    }}));
    """
    res = eval_node_json(script)
    assert res['yieldImmediate']['state']['phase'] == 'yield'
    assert res['yieldImmediate']['astraActive'] is False
    assert res['yieldImmediate']['wordActiveFn'] is False
    assert 'is-yield' in res['yieldImmediate']['skyClasses']
    assert res['afterYield']['phase'] == 'dormant'
    assert res['afterYield']['rafActive'] is False

    assert res['afterScreenOff']['state']['phase'] == 'dormant'
    assert res['afterScreenOff']['astraActive'] is False
    assert 'is-moving' not in res['afterScreenOff']['skyClasses']
    assert res['afterScreenOff']['pendingTimers'] == 0

    assert res['stillState']['state']['phase'] == 'hold'
    assert res['stillState']['astraActive'] is False
    assert 'is-moving' not in res['stillState']['skyClasses']

    assert res['minOk'] is False
    assert res['minState']['supported'] is False and res['minState']['rafActive'] is False


def test_starfield_backdrop_astra_dom_pool_and_elevated_mic_layout_wiring():
    html = INDEX_HTML.read_text(encoding='utf-8')
    css = PET_PLAY_CSS.read_text(encoding='utf-8')
    hero_css = PET_HERO_CSS.read_text(encoding='utf-8')
    neb_js = NEBULA_JS.read_text(encoding='utf-8')
    app_js = APP_JS.read_text(encoding='utf-8')

    assert '<div class="starfield-backdrop" aria-hidden="true"></div>' in html
    assert '<div id="nebulaBg" class="astra-sky" aria-hidden="true"></div>' in html
    assert '<canvas id="nebulaBg"' not in html
    assert '/static/v2/nebula-bg.js' in html
    assert 'window.NebulaBg.sync(ui, shown)' in app_js

    assert '.starfield-backdrop' in css
    assert re.search(r'\.app\s*\{[^}]*z-index:\s*2;', css) is not None
    assert "/static/v2/assets/starfield-bg.webp" in css
    assert 'filter: hue-rotate' not in css
    assert '.orb::before' not in css
    assert '.glows' not in css
    assert '#nebulaBg.astra-sky' in css
    assert '.astra-star--hero' in css
    assert '.astra-star--mid' in css
    assert '.astra-star--dim' in css
    assert 'body[data-role="crab"] .astra-star--hero' in css
    assert 'width: 12px;' in css
    assert 'width: 9px;' in css
    assert 'width: 6px;' in css
    assert 'linear-gradient' not in css
    assert '.title em' in css and 'color: #b6f4ff;' in css
    assert 'body[data-role="crab"] .title em' in css and 'color: #ffd4f2;' in css
    assert '#nebulaBg.is-moving.is-gather .astra-star' in css
    assert '#nebulaBg.is-moving.is-disperse .astra-star' in css
    assert '#nebulaBg.is-moving.is-yield .astra-star' in css
    assert '.astra-star::' not in css
    assert 'requestAnimationFrame' not in neb_js
    assert 'getContext' not in neb_js
    assert 'body.nebula-ready .glows' not in css

    # Wake prompt (.title) stays visible in pure idle with xiaomai prompt; .hint hidden in pure idle
    assert re.search(r'body\[data-state="idle"\]:not\(\.mic-off\)\s*\.title', css) is None
    assert '叫我<em>小麦小麦</em>' in html
    assert '或者点麦克风；按住可以直接说' not in html
    assert 'body[data-state="idle"] .idle-chips' in css
    assert 'body[data-state="idle"]:not(.mic-off) .idle-chips' not in css

    # Lowered + scaled centering to clear full Astra 't' stroke (core cy=409, top=311 vs Astra bottom=270)
    assert 'transform: translateY(189px);' in css
    assert 'translateY(184px)' not in css
    assert re.search(r'\.controls\s*\{\s*bottom:\s*18px;', css) is not None
    assert 'body:not(.hud-revealed):not(.mic-off) .controls' in css
    assert re.search(r'\.subtitle-dock\s*\{\s*bottom:\s*24px;', css) is not None
    assert 'infinite' not in css
    assert 'body.pet-greeting[data-state="idle"] .orb' in hero_css
    assert 'petGreetWave 1.6s ease-in-out infinite' not in hero_css

    # Flash-fix regressions: unified stage position (+55px -> 143px), GPU-only title scale, no .orb::before / .glows halo, no air-card non-composited transitions
    air_css = (WEB_V2 / 'air-widget.css').read_text(encoding='utf-8')
    assert re.search(r'\.stage\s*\{[^}]*padding-top:\s*40px;[^}]*transform:\s*translateY\(189px\);[^}]*transition:\s*none;', css) is not None
    assert 'class="glows"' not in html
    assert re.search(r'\.pet-greet-bubble\s*\{[^}]*top:\s*126px;', css) is not None
    assert 'font-size: 21px;' not in css
    assert 'scale(0.8)' in css
    assert 'box-shadow' not in css.split('.core {', 1)[1].split('}', 1)[0] or 'radial-gradient' not in css.split('.core {', 1)[1].split('}', 1)[0]
    air_card = air_css.split('.air-card {', 1)[1].split('}', 1)[0]
    assert 'background .5s' not in air_card and 'border-color .5s' not in air_card


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_nebula_strict_window_timer_receiver_and_screen_wake_trigger():
    script = f"""
    const mod = require({json.dumps(str(NEBULA_JS))});
    function makeClassList(initial = []) {{
      const set = new Set(initial);
      return {{
        add: (...a) => a.forEach(c => set.add(c)),
        remove: (...a) => a.forEach(c => set.delete(c)),
        contains: c => set.has(c),
      }};
    }}
    let nowMs = 100000;
    const queue = new Map();
    let nextId = 1;
    const origSetTimeout = globalThis.setTimeout;
    const origClearTimeout = globalThis.clearTimeout;
    const origPerf = globalThis.performance;
    globalThis.setTimeout = function(fn, delay) {{
      if (this !== globalThis && this !== undefined) {{
        throw new TypeError('Can only call Window.setTimeout on instances of Window');
      }}
      const id = nextId++;
      queue.set(id, {{ at: nowMs + delay, delay, fn }});
      return id;
    }};
    globalThis.clearTimeout = function(id) {{
      if (this !== globalThis && this !== undefined) {{
        throw new TypeError('Can only call Window.clearTimeout on instances of Window');
      }}
      queue.delete(id);
    }};
    globalThis.performance = {{ now: () => nowMs }};
    try {{
      const sky = {{
        textContent: '',
        classList: makeClassList(['astra-sky']),
        appendChild: () => {{}},
      }};
      const doc = {{
        hidden: false,
        defaultView: {{ location: {{ search: '' }} }},
        documentElement: {{ classList: makeClassList() }},
        body: {{ dataset: {{ state: 'idle', role: 'dad' }}, classList: makeClassList(['screen-off']) }},
        getElementById: id => (id === 'nebulaBg' ? sky : null),
        createElement: () => ({{ className: '', style: {{ setProperty: () => {{}} }}, classList: makeClassList() }}),
        addEventListener: () => {{}},
        removeEventListener: () => {{}},
      }};
      const neb = mod.createNebulaBg(doc);
      const ok = neb.attach();
      const pausedState = neb.getState();

      // Wake screen -> should schedule bootDelayMs (1500ms)
      doc.body.classList.remove('screen-off');
      neb.sync(null, 'idle');
      const queuedDelays = Array.from(queue.values()).map(v => v.delay);
      const timerEntry = Array.from(queue.values())[0];
      queue.clear();
      nowMs = timerEntry.at;
      timerEntry.fn();
      const afterWakeTrigger = neb.getState();
      neb.destroy();
      console.log(JSON.stringify({{ ok, pausedState, queuedDelays, afterWakeTrigger }}));
    }} finally {{
      globalThis.setTimeout = origSetTimeout;
      globalThis.clearTimeout = origClearTimeout;
      globalThis.performance = origPerf;
    }}
    """
    res = eval_node_json(script)
    assert res['ok'] is True
    assert res['pausedState']['hasScheduleTimer'] is False
    assert res['queuedDelays'] == [1500]
    assert res['afterWakeTrigger']['phase'] == 'gather'
    assert res['afterWakeTrigger']['wordActive'] is True


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_astra_runs_parallel_with_pet_play_and_idle_motion_classes():
    script = f"""
    const mod = require({json.dumps(str(NEBULA_JS))});
    function makeClassList(initial = []) {{
      const set = new Set(initial);
      return {{
        add: (...a) => a.forEach(c => set.add(c)),
        remove: (...a) => a.forEach(c => set.delete(c)),
        contains: c => set.has(c),
      }};
    }}
    const sky = {{
      children: [],
      textContent: '',
      classList: makeClassList(['astra-sky']),
      appendChild(n) {{ this.children.push(n); }},
    }};
    const doc = {{
      hidden: false,
      defaultView: {{ location: {{ search: '' }} }},
      documentElement: {{ classList: makeClassList() }},
      body: {{
        dataset: {{ state: 'idle', role: 'dad' }},
        classList: makeClassList(['pet-playing', 'pet-play-curious', 'pet-idle-roam', 'pet-blink']),
      }},
      getElementById: id => (id === 'nebulaBg' ? sky : null),
      createElement: () => ({{ className: '', style: {{ setProperty: () => {{}} }}, classList: makeClassList() }}),
      addEventListener: () => {{}},
      removeEventListener: () => {{}},
    }};
    const neb = mod.createNebulaBg(doc, {{
      now: () => 5000,
      setTimeout: () => 1,
      clearTimeout: () => {{}},
    }});
    neb.attach();
    const ok = neb.triggerWord('Astra');
    doc.body.classList.add('pet-play-happy');
    neb.sync(null, 'idle');
    const st = neb.getState();
    const hasActive = doc.body.classList.contains('astra-active');
    const keepsPlay = doc.body.classList.contains('pet-playing') && doc.body.classList.contains('pet-play-happy') && doc.body.classList.contains('pet-idle-roam');
    const nodeCount = sky.children.length;
    neb.destroy();
    console.log(JSON.stringify({{ ok, st, hasActive, keepsPlay, nodeCount }}));
    """
    res = eval_node_json(script)
    assert res['ok'] is True
    assert res['st']['phase'] == 'gather'
    assert res['st']['wordActive'] is True
    assert res['hasActive'] is True
    assert res['keepsPlay'] is True
    assert res['nodeCount'] == 160


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_nebula_freezes_and_hides_outside_daily_mode():
    css = PET_PLAY_CSS.read_text(encoding='utf-8')
    assert 'body:not([data-mode="daily"]) #nebulaBg.astra-sky' in css
    assert 'display: none !important;' in css

    script = f"""
    const mod = require({json.dumps(str(NEBULA_JS))});
    function makeClassList(initial = []) {{
      const set = new Set(initial);
      return {{
        add: (...a) => a.forEach(c => set.add(c)),
        remove: (...a) => a.forEach(c => set.delete(c)),
        contains: c => set.has(c),
      }};
    }}
    const sky = {{
      children: [],
      textContent: '',
      classList: makeClassList(['astra-sky']),
      appendChild(n) {{ this.children.push(n); }},
    }};
    const doc = {{
      hidden: false,
      defaultView: {{ location: {{ search: '' }} }},
      documentElement: {{ classList: makeClassList() }},
      body: {{
        dataset: {{ state: 'idle', role: 'dad', mode: 'daily' }},
        classList: makeClassList(),
      }},
      getElementById: id => (id === 'nebulaBg' ? sky : null),
      createElement: () => ({{ className: '', style: {{ setProperty: () => {{}} }}, classList: makeClassList() }}),
      addEventListener: () => {{}},
      removeEventListener: () => {{}},
    }};
    const neb = mod.createNebulaBg(doc, {{
      now: () => 5000,
      setTimeout: () => 1,
      clearTimeout: () => {{}},
    }});
    neb.attach();
    neb.triggerWord('Astra');
    const dailyGather = neb.getState();

    doc.body.dataset.mode = 'gemini';
    neb.sync(null, 'idle');
    const geminiState = neb.getState();

    doc.body.dataset.mode = 'agy';
    neb.sync(null, 'idle');
    const agyState = neb.getState();
    const canTriggerInAgy = neb.triggerWord('Astra');

    doc.body.dataset.mode = 'daily';
    neb.sync(null, 'idle');
    const backToDaily = neb.getState();
    neb.destroy();
    console.log(JSON.stringify({{ dailyGather, geminiState, agyState, canTriggerInAgy, backToDaily }}));
    """
    res = eval_node_json(script)
    assert res['dailyGather']['phase'] == 'gather'
    assert res['geminiState']['phase'] == 'dormant'
    assert res['geminiState']['frozen'] is True
    assert res['agyState']['phase'] == 'dormant'
    assert res['agyState']['frozen'] is True
    assert res['canTriggerInAgy'] is False
    assert res['backToDaily']['phase'] == 'dormant'

