"""Unit tests for ThinkSmart mini music control bar, client state sync, and /api/music/control."""
import asyncio
import json
import subprocess
import sys
import types
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest
from aiohttp.test_utils import TestClient, TestServer

ROOT = Path(__file__).resolve().parents[1]
WEB_V2 = ROOT / "web" / "v2"
DEPLOY_SCRIPT = ROOT.parents[1] / "scripts" / "deploy_thinksmart_client.py"


def _stub_linux_audio_deps():
    if "soxr" not in sys.modules:
        soxr = types.ModuleType("soxr")
        soxr.resample = lambda x, *_a, **_kw: x
        sys.modules["soxr"] = soxr
    if "sounddevice" not in sys.modules:
        sd = types.ModuleType("sounddevice")
        sd.InputStream = MagicMock()
        sd.OutputStream = MagicMock()
        sd.default = MagicMock()
        sys.modules["sounddevice"] = sd
    if "thinksmart_client.opus" not in sys.modules:
        opus = types.ModuleType("thinksmart_client.opus")
        opus.Encoder = MagicMock()
        opus.Decoder = MagicMock()
        sys.modules["thinksmart_client.opus"] = opus
    if "thinksmart_client.speex_aec" not in sys.modules:
        speex = types.ModuleType("thinksmart_client.speex_aec")
        speex.LinearAec = MagicMock()
        sys.modules["thinksmart_client.speex_aec"] = speex
    if "fcntl" not in sys.modules:
        fcntl_mod = types.ModuleType("fcntl")
        fcntl_mod.ioctl = lambda *_a, **_kw: 0
        fcntl_mod.flock = lambda *_a, **_kw: 0
        fcntl_mod.LOCK_EX = 2
        fcntl_mod.LOCK_NB = 4
        fcntl_mod.LOCK_UN = 8
        sys.modules["fcntl"] = fcntl_mod
    if "sherpa_onnx" not in sys.modules:
        sys.modules["sherpa_onnx"] = types.ModuleType("sherpa_onnx")
    if "thinksmart_client.aec" not in sys.modules:
        aec = types.ModuleType("thinksmart_client.aec")
        aec.Aec = MagicMock()
        sys.modules["thinksmart_client.aec"] = aec


def _make_stub_client() -> Any:
    _stub_linux_audio_deps()
    from thinksmart_client.app import Client, Events

    c: Any = object.__new__(Client)
    c.cfg = {"follow_up_seconds": 15}
    c.events = Events()
    c.state = "idle"
    c.uploading = False
    c.listen_after_reply = True
    c.listen_mode = "realtime"
    c.recognising = False
    c.vad_ended = False
    c.hub_pending = False
    c.deadline = None
    c.abort_pending = None
    c._wake_listen_pending = False
    c._tts_finished_cleanly = False
    c.bot_msg = None
    c.question = None
    c.mute_audio = False
    c.reply_packets = 0
    c.muted_packets = 0
    c.reply_samples = 0
    c.status = lambda: {"state": c.state}
    c.music = Client._default_music_state()
    c.audio = MagicMock()
    c.audio.player.buffered.return_value = 0.0
    c.audio.player.trim = MagicMock()
    c.hub = MagicMock()
    c.hub.connected = True
    c.hub.send = AsyncMock(return_value=True)
    return c


def test_on_music_updates_state_trims_on_pause_stop_and_keeps_idle_face():
    c = _make_stub_client()
    published = []
    q = asyncio.Queue()
    c.events.queues.add(q)

    c._on_music({
        "type": "music",
        "state": "playing",
        "title": "江南",
        "artist": "林俊杰",
        "can_prev": True,
        "can_next": True,
    })
    assert c.music["state"] == "playing"
    assert c.music["title"] == "江南"
    assert c.music["artist"] == "林俊杰"

    # Audio frames during music playback must not flip face to "speaking"
    mono = np.full(320, 0.2, dtype=np.float32)
    c._sync_speaking_on_audio(mono)
    assert c.state == "idle"

    # Pause immediately clears player buffer
    c._on_music({
        "type": "music",
        "state": "paused",
        "title": "江南",
        "artist": "林俊杰",
        "can_prev": True,
        "can_next": True,
    })
    c.audio.player.trim.assert_called_with(0)
    assert c.music["state"] == "paused"

    while not q.empty():
        published.append(q.get_nowait())
    assert any(ev == "music" and data["state"] == "playing" for ev, data in published)
    assert any(ev == "music" and data["state"] == "paused" for ev, data in published)


def test_tts_stop_with_music_active_skips_auto_listen_followup():
    async def _run():
        c = _make_stub_client()
        c.listen_after_reply = True
        c.music["state"] = "playing"
        c._listen_after_reply = AsyncMock()
        c._on_tts_stop({"type": "tts", "state": "stop", "interrupted": False, "music_active": True})
        await asyncio.sleep(0.02)
        assert c.listen_after_reply is False
        c._listen_after_reply.assert_not_called()

    asyncio.run(_run())


def test_music_control_sends_hub_command_and_validates_action():
    async def _run():
        c = _make_stub_client()
        c.music = {"state": "playing", "title": "江南", "artist": "林俊杰", "album": "", "position": 3.0, "index": 0, "total": 2, "can_prev": True, "can_next": True}

        res = await c.music_control("pause")
        assert res["ok"] is True
        assert res["music"]["state"] == "paused"
        c.audio.player.trim.assert_called_with(0)
        c.hub.send.assert_awaited_with({"type": "music", "action": "pause"})

        with pytest.raises(ValueError):
            await c.music_control("invalid_cmd")

    asyncio.run(_run())


def test_http_api_music_control_endpoint():
    async def _run():
        _stub_linux_audio_deps()
        from thinksmart_client.web import make_app

        c = _make_stub_client()
        c.models = {"current": None, "options": []}
        c.alarm_view = dict
        c.bt = MagicMock()
        c.bt.view.return_value = {}
        c.air = MagicMock()
        c.air.view.return_value = {}
        c.threads = {}
        c.view_entry = lambda: None
        c.status = lambda: {"state": "idle"}
        c.audio._streams = []
        c.hub_seen = 0.0

        app = make_app(c)
        async with TestClient(TestServer(app)) as cli:
            r = await cli.post("/api/music/control", json={"action": "next"})
            assert r.status == 200
            data = await r.json()
            assert data["ok"] is True
            c.hub.send.assert_awaited_with({"type": "music", "action": "next"})

            bad = await cli.post("/api/music/control", json={"action": "boom"})
            assert bad.status == 400

    asyncio.run(_run())


def test_music_widget_js_behavior_and_wiring():
    widget_path = WEB_V2 / "music-widget.js"
    css_path = WEB_V2 / "music-widget.css"
    index_html = (WEB_V2 / "index.html").read_text(encoding="utf-8")
    deploy_text = DEPLOY_SCRIPT.read_text(encoding="utf-8")
    pet_play = (WEB_V2 / "pet-play.js").read_text(encoding="utf-8")

    assert widget_path.exists()
    assert css_path.exists()
    assert "/static/v2/music-widget.css" in index_html
    assert "/static/v2/music-widget.js" in index_html
    assert 'id="musicBar"' in index_html
    assert '"web/v2/music-widget.css"' in deploy_text
    assert '"web/v2/music-widget.js"' in deploy_text
    assert "#musicBar" in pet_play

    script = f"""
const assert = require('assert');
const {{ createMusicWidget, isBarVisible, formatTrackSub }} = require({json.dumps(str(widget_path))});

function makeNode(id) {{
  const listeners = {{}};
  return {{
    id, hidden: true, textContent: '', innerHTML: '', disabled: false, dataset: {{}}, attrs: {{}},
    setAttribute(k, v) {{ this.attrs[k] = v; }},
    addEventListener(ev, fn) {{ listeners[ev] = fn; }},
    click() {{ if (listeners.click) listeners.click({{ stopPropagation() {{}} }}); }},
  }};
}}

const nodes = {{
  musicBar: makeNode('musicBar'),
  musicTitle: makeNode('musicTitle'),
  musicSub: makeNode('musicSub'),
  musicPrevBtn: makeNode('musicPrevBtn'),
  musicToggleBtn: makeNode('musicToggleBtn'),
  musicNextBtn: makeNode('musicNextBtn'),
  musicStopBtn: makeNode('musicStopBtn'),
}};
const busHandlers = {{}};
const bus = {{ on(ev, fn) {{ busHandlers[ev] = fn; return () => {{}}; }} }};
const calls = [];
const widget = createMusicWidget(
  {{ getElementById: id => nodes[id] || null }},
  {{
    events: bus,
    postJson: async (url, body) => {{ calls.push([url, body]); return {{ ok: true }}; }},
  }}
);
widget.attach();

assert.strictEqual(isBarVisible({{ state: 'stopped', title: '江南' }}), false);
assert.strictEqual(nodes.musicBar.hidden, true);

busHandlers.music({{ state: 'playing', title: '江南', artist: '林俊杰', can_prev: true, can_next: false }});
assert.strictEqual(nodes.musicBar.hidden, false);
assert.strictEqual(nodes.musicBar.attrs['data-state'], 'playing');
assert.strictEqual(nodes.musicTitle.textContent, '江南');
assert.strictEqual(nodes.musicSub.textContent, '林俊杰 · 正在播放');
assert.strictEqual(nodes.musicPrevBtn.disabled, false);
assert.strictEqual(nodes.musicNextBtn.disabled, true);
assert.strictEqual(nodes.musicToggleBtn.attrs['aria-label'], '暂停播放');

busHandlers.music({{ state: 'paused', title: '江南', artist: '林俊杰', can_prev: true, can_next: true }});
assert.strictEqual(formatTrackSub({{ state: 'paused', artist: '林俊杰' }}), '林俊杰 · 已暂停');
assert.strictEqual(nodes.musicToggleBtn.attrs['aria-label'], '继续播放');

nodes.musicStopBtn.click();
assert.deepStrictEqual(calls[0], ['/api/music/control', {{ action: 'stop' }}]);
console.log('MUSIC_WIDGET_JS_OK');
"""
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "MUSIC_WIDGET_JS_OK" in proc.stdout
