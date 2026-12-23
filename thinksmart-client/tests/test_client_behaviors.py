"""Behavior tests covering Client lifecycle helpers, speaker/ambient flows, loops, and config fallbacks."""
import asyncio
import io
import socket
import time
import types
import wave
from typing import Any

import numpy as np
import pytest
import test_barge_in
from thinksmart_client import app as app_mod


def _wav_bytes(frames=480, rate=48000):
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(np.zeros(frames * 2, dtype=np.int16).tobytes())
    return buf.getvalue()


async def _ret(val=None):
    return val


def _make_client() -> Any:
    c: Any = test_barge_in.make_client()
    c.cfg = {'follow_up_seconds': 10, 'device_id': 'dev-1', 'hub_http': 'http://127.0.0.1:16688'}
    c.loop = asyncio.get_running_loop()
    c.tools_listed = asyncio.Event()
    c.play = lambda name: c._played.append(name)
    c._played = []
    c._hub_activity_at = time.monotonic()
    c.hub_seen = 0.0
    c.held_volume = None
    c.alarm_volume = 70
    c.alarm_tone = 'chime'
    return c


@pytest.mark.asyncio
async def test_play_pet_sfx_guards_and_cooldown(monkeypatch):
    c = _make_client()
    c.pet_sounds = {'poke': np.zeros((480, 2), dtype=np.float32)}
    c._last_pet_sfx = 0.0
    now = [10.0]
    monkeypatch.setattr(app_mod.time, 'monotonic', lambda: now[0])

    assert c.play_pet_sfx('poke') is True
    assert c.play_pet_sfx('poke') is False  # cooldown active
    c.audio.player.trim(0)
    now[0] += 1.0
    c.keys.mic_on = False
    assert c.play_pet_sfx('poke') is False
    c.keys.mic_on = True
    c.sleeping = True
    assert c.play_pet_sfx('poke') is False
    assert c.play_pet_sfx('unknown') is False


@pytest.mark.asyncio
async def test_background_target_and_bluetooth_controls():
    c = _make_client()
    c.audio.background = types.SimpleNamespace(target=1.0)
    calls = []

    class FakeBt:
        def __init__(self):
            self._streaming = True

        def streaming(self):
            return self._streaming

        async def pause(self):
            calls.append('pause')

        async def set_enabled(self, v):
            calls.append(('enabled', v))
            return True

        async def open_window(self, v):
            calls.append(('window', v))
            return True

        async def remove(self, addr):
            calls.append(('remove', addr))
            return True

        async def disconnect(self, addr):
            calls.append(('disconnect', addr))
            return True

    c.bt = FakeBt()
    assert c.background_target() == 1.0
    c.state = 'speaking'
    assert c.background_target() == app_mod.BACKGROUND_DUCKED
    ring = {'items': []}
    c.ring = ring
    assert c.background_target() == 0.0
    assert await c._bluetooth_step(None) is ring
    assert await c._bluetooth_step(ring) is ring
    assert calls == ['pause']

    calls.clear()
    assert await c.bluetooth(enabled=True, window=False, remove='AA', disconnect='BB') is True
    assert calls == [('enabled', True), ('window', False), ('remove', 'AA'), ('disconnect', 'BB')]


@pytest.mark.asyncio
async def test_ambient_crab_and_speaker_flows(monkeypatch):
    c = _make_client()
    real_sleep = asyncio.sleep
    monkeypatch.setattr(app_mod.asyncio, 'sleep', lambda _t: real_sleep(0))
    notified = []
    c._notify_speaker = lambda: _ret(notified.append(c.speaker.role))
    c._speech = lambda text, speaker=None: _ret(_wav_bytes())

    speaker_events = []
    c.speaker = types.SimpleNamespace(
        role='dad',
        label=lambda: '爸爸',
        view=lambda: {'role': c.speaker.role},
        mark_activity=lambda: None,
        apply_command=lambda txt: 'crab' if '宝宝' in txt else None,
        is_enrolling=lambda: False,
        should_listen_ambient=lambda **_kw: not c.sleeping,
        feed_ambient=lambda _blk: np.ones(160, dtype=np.float32),
        check_ambient_crab=lambda _seg: (True, 0.91),
        select=lambda role, source=None: (setattr(c.speaker, 'role', role), speaker_events.append((role, source)))[1] or True,
        mark_greeted=lambda txt: speaker_events.append(('greeted', txt)),
        clear_greeting=lambda: speaker_events.append(('cleared', None)),
        identify_audio=lambda _samples, **_kw: ('crab', 0.88),
        feed_enroll=lambda _blk: (True, True),
    )
    c._finish_enroll = lambda: _ret(speaker_events.append(('enrolled', None)))

    c._maybe_feed_ambient(np.zeros(320, dtype=np.float32))
    assert c._ambient_busy is True
    for _ in range(150):
        if not c._ambient_busy:
            break
        await real_sleep(0.01)
    assert ('crab', 'ambient') in speaker_events
    assert ('cleared', None) in speaker_events

    c.sleeping = True
    await c._greet_ambient_crab(0.9)
    c.sleeping = False

    c._feed_speaker_enroll(np.zeros(320, dtype=np.float32))
    await real_sleep(0.01)
    assert ('enrolled', None) in speaker_events

    c._speaker_locked_in_session = False
    await c._identify_speaker_audio(np.ones(160, dtype=np.float32))
    assert ('crab', 'voiceprint') in speaker_events

    c._turn_audio = [np.ones(80, dtype=np.float32)]
    c._turn_audio_samples = 80
    c._apply_turn_speaker('普通问题')
    await real_sleep(0.02)
    assert c._turn_audio == []

    c._apply_turn_speaker('换成宝宝模式')
    await real_sleep(0)
    assert c._speaker_locked_in_session is True
    c._apply_turn_speaker('锁定后问题')


@pytest.mark.asyncio
async def test_wake_detect_fallback_voice_wake_verifier_and_say(monkeypatch):
    c = _make_client()
    real_sleep = asyncio.sleep
    monkeypatch.setattr(app_mod.asyncio, 'sleep', lambda _t: real_sleep(0))

    c._wake_listen_pending = True
    await c._wake_detect_fallback(c._session_epoch())
    assert c.uploading is True and c.heard is False

    c._wake_listen_pending = False
    c._wake_detect_fallback_ran = False
    await c._wake_detect_fallback(c._session_epoch())

    # Voice wake with verifier: false wake -> idle; true wake -> connects; in_turn -> aborts
    c.verifier = object()
    checks = iter([{'ok': False}, {'ok': True}, {'ok': True}])
    c._check_wake = lambda _lbl, _aud: _ret(next(checks))
    c.uploading = False
    c.state = 'idle'
    await c.voice_wake('小麦小麦', np.zeros(320, dtype=np.float32))
    assert c.state == 'idle'

    c.hub = types.SimpleNamespace(
        connected=True, features={}, send=lambda m: _ret(c.sent_msgs.append(m) or True),
        connect=lambda speaker=None: _ret(),
    )
    c.sent_msgs = []
    await c.voice_wake('小麦小麦', np.zeros(320, dtype=np.float32))
    assert c._wake_listen_pending is True
    assert c.sent_msgs[-1] == {'type': 'listen', 'state': 'detect', 'text': '小麦小麦'}

    c.state = 'speaking'
    await c.voice_wake('小麦小麦', np.zeros(320, dtype=np.float32))
    assert any(m.get('type') == 'abort' for m in c.sent_msgs)
    await real_sleep(0)

    # say(): empty ignored, speaker command + text sent, offline fails cleanly
    await c.say('   ')
    c.tools_listed.set()
    c.speaker.apply_command = lambda _t: 'dad'
    await c.say('爸爸模式')
    assert c.state == 'thinking'
    c.hub.connected = False
    c.hub.connect = lambda speaker=None: (_ for _ in ()).throw(OSError('offline'))
    await c.say('离线测试')
    assert c.state == 'idle'


@pytest.mark.asyncio
async def test_tick_active_upload_air_alarm_and_report_steps():
    c = _make_client()
    now = 100.0
    c.uploading = True
    c.recognising = True
    c.listen_since = 95.0
    c.speech_end = 95.0
    c.deadline = 100.5
    c.listen_mode = 'manual'
    c.audio.mic_level = app_mod.SPEECH_RMS + 0.02
    await c._tick_active_upload(now)
    assert c.recognising is False and c.deadline == 102.5

    # 180s speech in manual mode must not be cut off by the removed 60s hard cap
    c.listen_since = 0.0
    c.speech_end = 180.0
    await c._tick_active_upload(180.0)
    assert c.uploading is True

    # Only extreme prolonged silence (> EXTREME_MANUAL_SILENCE_SECONDS) stops a leaked manual lock
    c.audio.mic_level = 0.0
    await c._tick_active_upload(180.0 + app_mod.EXTREME_MANUAL_SILENCE_SECONDS + 1.0)
    assert c.uploading is False

    # Air step
    published = []
    c.events.publish = lambda ev, data: published.append((ev, data))
    c.air = types.SimpleNamespace(
        enabled=True, poll_seconds=10,
        fetch_once=lambda: _ret(),
        view=lambda: {'co2': 900, 'updated_at': 1},
        evaluate_alert=lambda: {'keys': ['co2'], 'level': 'warn', 'headline': '偏高', 'advice': '开窗'},
        proactive_voice=False,
    )
    prev = await c._air_step({'co2': 400})
    assert prev == {'co2': 900}
    assert any(ev == 'air' for ev, _ in published)
    assert any(ev == 'air_alert' for ev, _ in published)

    # Alarm step
    c.clock_ok = True
    c.alarms = types.SimpleNamespace(
        items=[1], missed=[], tidy=lambda _now: c.alarms.items.clear(),
        active=list, view=lambda i, _n=None: i,
    )
    c._alarm_tick = lambda _now: _ret()
    last_tidy = await c._alarm_step(100.0, 0.0)
    assert last_tidy == 100.0
    assert any(ev == 'alarms' for ev, _ in published)

    # Report step + poll_reports
    c.state = 'idle'
    c.sleep = app_mod.sleep.normalize(None)
    c._apply_sleep = lambda: setattr(c, 'sleeping', False)
    c.hub = types.SimpleNamespace(connected=False, features={})
    c.reports = 0
    c._hub_http = lambda _path, _body=None: _ret({'count': 2})
    c.play_reports = lambda: _ret()
    await c._report_step()
    await asyncio.sleep(0)
    assert c.reports == 2 and 'report' in c._played
    c._hub_http = lambda _path, _body=None: (_ for _ in ()).throw(OSError('down'))
    assert await c.poll_reports() is None


@pytest.mark.asyncio
async def test_mcp_speech_local_ip_and_init_display(monkeypatch):
    c = _make_client()
    sent = []
    c.hub = types.SimpleNamespace(connected=True, features={}, send=lambda m: _ret(sent.append(m) or True))
    monkeypatch.setattr(app_mod.mcp, 'handle', lambda payload, client=None: _ret({'id': 1, 'result': {}}))
    await c._on_mcp({'type': 'mcp', 'payload': {'method': 'tools/list'}})
    assert c.tools_listed.is_set() and sent == [{'type': 'mcp', 'payload': {'id': 1, 'result': {}}}]

    # _speech success, non-200, exception
    class FakeResp:
        def __init__(self, status, data):
            self.status = status
            self._data = data

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        async def read(self):
            return self._data

        async def text(self):
            return 'err'

    class FakeSession:
        def __init__(self, resp):
            self._resp = resp

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        def post(self, *_a, **_kw):
            return self._resp

    monkeypatch.setattr(app_mod.aiohttp, 'ClientSession', lambda **_kw: FakeSession(FakeResp(200, b'WAV')))
    assert await c._speech('hi', speaker='dad') == b'WAV'
    monkeypatch.setattr(app_mod.aiohttp, 'ClientSession', lambda **_kw: FakeSession(FakeResp(500, b'')))
    assert await c._speech('hi') is None
    monkeypatch.setattr(app_mod.aiohttp, 'ClientSession', lambda **_kw: (_ for _ in ()).throw(OSError('net')))
    assert await c._speech('hi') is None

    # local_ip
    class FakeSock:
        def __init__(self, ip):
            self._ip = ip

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def connect(self, _addr):
            if self._ip is None:
                raise OSError('no route')

        def getsockname(self):
            return (self._ip, 12345)

    monkeypatch.setattr(app_mod, 'socket', types.SimpleNamespace(
        AF_INET=socket.AF_INET, SOCK_DGRAM=socket.SOCK_DGRAM, socket=lambda *_a: FakeSock('192.168.1.50'),
    ))
    assert app_mod.local_ip() == '192.168.1.50'
    monkeypatch.setattr(app_mod, 'socket', types.SimpleNamespace(
        AF_INET=socket.AF_INET, SOCK_DGRAM=socket.SOCK_DGRAM, socket=lambda *_a: FakeSock('127.0.0.1'),
    ))
    assert app_mod.local_ip() is None
    monkeypatch.setattr(app_mod, 'socket', types.SimpleNamespace(
        AF_INET=socket.AF_INET, SOCK_DGRAM=socket.SOCK_DGRAM, socket=lambda *_a: FakeSock(None),
    ))
    assert app_mod.local_ip() is None

    # _init_display invalid values fall back cleanly
    monkeypatch.setattr(app_mod, 'Screen', lambda: types.SimpleNamespace(level=0, dimmed=False, idle=0))
    c._init_display({'sleep': {'start': 'bad'}, 'brightness': True, 'screen_off': {'minutes': 999}})
    assert c.screen.level == 100 and c.sleeping is False
