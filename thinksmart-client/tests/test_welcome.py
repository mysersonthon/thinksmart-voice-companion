"""The chat page's welcome screen (web/v2/app.js welcomeShown) with the hub's saved history.

Runs the page's own function with node (skipped when node isn't installed)."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

APP_JS = Path(__file__).resolve().parent.parent / 'web' / 'v2' / 'app.js'


def welcome(messages, state, connected):
    src = APP_JS.read_text()
    fn = re.search(r'function welcomeShown\(.*?\n}\n', src, re.S).group(0)
    out = subprocess.run(['node', '-e', fn + f'console.log(JSON.stringify(welcomeShown(...{json.dumps([messages, state, connected])})))'],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
@pytest.mark.parametrize('messages,state,connected,shown', [
    (0, 'idle', False, True),          # nothing said yet
    (12, 'idle', False, True),         # the conversation is over (connection closed): history kept, welcome back
    (12, 'connecting', False, True),   # woken, still connecting
    (12, 'listening', True, False),    # woken: the chat page with the history
    (12, 'speaking', True, False),
    (12, 'idle', True, False),         # the connection still lasts (~2 minutes): stay on the chat page
    (0, 'idle', True, True),
    (0, 'listening', True, False),     # a new conversation shows the chat from the wake on
])
def test_welcome_screen(messages, state, connected, shown):
    assert welcome(messages, state, connected) is shown


@pytest.mark.skipif(shutil.which('node') is None, reason='needs node')
def test_connecting_grace_period_avoids_yellow_flash():
    src = APP_JS.read_text(encoding='utf-8')
    grace_block = re.search(
        r'const CONNECTING_GRACE_MS = \d+;\nfunction createConnectingGrace\(.*?\n\}\n',
        src,
        re.S,
    ).group(0)
    script = grace_block + """
    let nowMs = 0;
    let nextId = 1;
    const timers = new Map();
    const fakeSet = (fn, ms) => { const id = nextId++; timers.set(id, { at: nowMs + ms, fn }); return id; };
    const fakeClr = id => timers.delete(id);
    function advanceTo(targetMs) {
      while (true) {
        let hit = null;
        for (const [id, t] of timers.entries()) {
          if (t.at <= targetMs && (!hit || t.at < hit.at)) hit = { id, ...t };
        }
        if (!hit) break;
        timers.delete(hit.id);
        nowMs = hit.at;
        hit.fn();
      }
      nowMs = targetMs;
    }

    let timeoutRenders = 0;
    const grace = createConnectingGrace({ setTimeout: fakeSet, clearTimeout: fakeClr });

    // 1. Real mode: connecting shows 'listening' for first 1500ms, repeated sync does not reset timer
    grace.sync('connecting', false, () => { timeoutRenders++; });
    const shownAt0 = grace.shownState({ state: 'connecting' }, false, false);
    advanceTo(500);
    grace.sync('connecting', false, () => { timeoutRenders++; });
    advanceTo(1499);
    const shownAt1499 = grace.shownState({ state: 'connecting' }, false, false);

    // 2. Reaching 1500ms triggers timeout callback and switches to 'connecting'
    advanceTo(1500);
    const shownAt1500 = grace.shownState({ state: 'connecting' }, false, false);
    const slowAt1500 = grace.isSlow();

    // 3. Leaving connecting resets slow and cancels pending timer for next wake
    grace.sync('listening', false, () => { timeoutRenders++; });
    const slowAfterListen = grace.isSlow();
    grace.sync('connecting', false, () => { timeoutRenders++; });
    const shownSecondWake = grace.shownState({ state: 'connecting' }, false, false);
    advanceTo(1700); // 200ms into second wake -> finishes connecting cleanly
    grace.sync('listening', false, () => { timeoutRenders++; });
    advanceTo(3500);
    const timeoutAfterCancel = timeoutRenders;

    // 4. Demo mode shows 'connecting' immediately without timer
    grace.sync('connecting', true, () => { timeoutRenders++; });
    const demoShown = grace.shownState({ state: 'connecting' }, false, true);
    const pendingDemoTimers = timers.size;
    const pttShown = grace.shownState({ state: 'connecting' }, true, true);

    console.log(JSON.stringify({
      graceMs: CONNECTING_GRACE_MS,
      shownAt0, shownAt1499, shownAt1500, slowAt1500, timeoutRenders,
      slowAfterListen, shownSecondWake, timeoutAfterCancel,
      demoShown, pendingDemoTimers, pttShown,
    }));
    """
    proc = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    res = json.loads(proc.stdout)
    assert res['graceMs'] == 1500
    assert res['shownAt0'] == 'listening'
    assert res['shownAt1499'] == 'listening'
    assert res['shownAt1500'] == 'connecting'
    assert res['slowAt1500'] is True
    assert res['timeoutRenders'] == 1
    assert res['slowAfterListen'] is False
    assert res['shownSecondWake'] == 'listening'
    assert res['timeoutAfterCancel'] == 1
    assert res['demoShown'] == 'connecting'
    assert res['pendingDemoTimers'] == 0
    assert res['pttShown'] == 'listening'
