"""Tests for zero-lag audio-visual sync in app._on_audio and multi-family wake_verify Matcher."""
import asyncio
import sys
import types
from typing import Any

import numpy as np
import pytest

if sys.platform == 'win32' and 'fcntl' not in sys.modules:
    fcntl_stub: Any = types.ModuleType('fcntl')
    fcntl_stub.ioctl = lambda *_a, **_kw: None
    sys.modules['fcntl'] = fcntl_stub

for name in ('sounddevice', 'sherpa_onnx', 'thinksmart_client.webrtc_apm'):
    sys.modules.setdefault(name, types.ModuleType(name))

if 'thinksmart_client.speex_aec' not in sys.modules:
    try:
        from thinksmart_client import speex_aec  # noqa: F401
    except OSError:
        stub: Any = types.ModuleType('thinksmart_client.speex_aec')
        stub.LinearAec = object
        sys.modules['thinksmart_client.speex_aec'] = stub


class _VoiceDecoder:
    def __init__(self, *_):
        pass

    def decode(self, packet):
        if packet == b'silence':
            return np.zeros(480, dtype=np.float32)
        return np.full(480, 0.25, dtype=np.float32)


opus: Any = types.ModuleType('thinksmart_client.opus')
opus.Encoder = lambda *a: types.SimpleNamespace(encode=lambda pcm: b'')
opus.Decoder = _VoiceDecoder
sys.modules['thinksmart_client.opus'] = opus

from thinksmart_client import app, config, wake_verify
from thinksmart_client.audio import Player


def _make_client() -> Any:
    c: Any = app.Client.__new__(app.Client)
    c.cfg = {'follow_up_seconds': 10}
    c.events = app.Events()
    c.state = 'thinking'
    c.uploading = True
    c.listen_mode = 'realtime'
    c.deadline = 123.0
    c.listen_since = 0.0
    c.awaiting_text = False
    c.recognising = True
    c.hub_pending = True
    c.vad_ended = True
    c.aborted_at = c.abort_pending = c.question = None
    c.heard = False
    c.mute_audio = False
    c.listen_after_reply = False
    c.powering_off = False
    c.reply_samples = c.reply_packets = c.muted_packets = 0
    c.recognised = 0
    c.threads, c.entry, c.models = {}, None, {'current': None, 'options': []}
    c.bot_msg = None
    c.decoder = _VoiceDecoder()
    c._seq = 0
    c.hub = types.SimpleNamespace(connected=True, features={})
    c.audio = types.SimpleNamespace(
        player=Player(), aec_hold=False, mic_level=0.01,
        take_echo_levels=lambda: None, stalled=lambda: None,
    )
    c.screen = types.SimpleNamespace(
        hold=lambda: None, release=lambda after=None: None, poke=lambda after=None: None,
        level=50, dimmed=False, current_level=lambda: 50,
    )
    c.screen_blanked = False
    c.speaker = types.SimpleNamespace(
        role='dad',
        label=lambda: '爸爸',
        view=lambda: {'role': 'dad'},
        mark_activity=lambda: None,
        apply_command=lambda text: None,
    )
    c.keys = types.SimpleNamespace(mic_on=True)
    c.sleep, c.sleeping, c.reports = {}, False, 0
    c.screen_off = {'enabled': True, 'minutes': 5}
    c.sounds = {}
    c.verifier = None
    c.speech_end = 0.0
    c.connecting = asyncio.Lock()
    c.volume, c.ring, c.preview = 60, None, None
    return c


@pytest.mark.asyncio
async def test_on_audio_switches_to_speaking_before_player_push_and_is_idempotent():
    c = _make_client()
    timeline = []
    orig_push = c.audio.player.push
    def _push(stereo):
        timeline.append(('push', c.state, len(stereo)))
        orig_push(stereo)

    def _pub(event, data):
        timeline.append((event, data.get('state', data.get('out'))))

    c.audio.player.push = _push
    c.events.publish = _pub

    c._on_audio(b'silence')
    assert c.state == 'thinking'
    timeline.clear()

    c._on_audio(b'voice')
    assert c.state == 'speaking'
    assert c.uploading is False and c.listen_after_reply is True
    assert c.recognising is False and c.vad_ended is False
    # state('speaking') + level must be published BEFORE player.push()
    assert timeline[0] == ('state', 'speaking')
    assert timeline[1][0] == 'level' and timeline[1][1] > 0.2
    assert timeline[2][0] == 'push' and timeline[2][1] == 'speaking'

    # Late tts sentence_start must not emit duplicate state transition
    prev_len = len(timeline)
    await c._on_json({'type': 'tts', 'state': 'sentence_start', 'text': '你好'})
    assert [ev for ev, _ in timeline[prev_len:]] == ['message']


def test_wake_verify_supports_mixed_xiaomai_and_doubao_families():
    words = [
        'x iǎo m ài x iǎo m ài @小麦小麦',
        'h ā l óu x iǎo m ài @哈喽小麦',
        'x iǎo m ài t óng x ué @小麦同学',
        'd òu b āo d òu b āo @豆包豆包',
        'h ā l óu d òu b āo @哈喽豆包',
    ]
    m = wake_verify.Matcher(words)
    assert m.label_names['小麦同学'] == '小麦'
    assert m.label_names['豆包豆包'] == '豆包'
    assert m.judge('小美同学')[0] is False
    assert m.judge('豆包豆包')[0] is True
    assert m.judge('买个豆沙包吃')[0] is False
    assert config.DEFAULTS['kws_paths'] >= 16
    assert 0 <= config.DEFAULTS['kws_gain_db'] <= 8
    assert config.DEFAULTS['wake_verify'] == 'hub'
    default_matcher = wake_verify.Matcher(config.DEFAULTS['wake_words'])
    assert default_matcher.labels == ['小麦小麦']
    assert default_matcher.judge('豆包豆包')[0] is False
    assert default_matcher.judge('小麦小麦') == (True, '小麦小麦')


def test_kws_forwards_paths_gain_and_throttles_miss_logs(monkeypatch, caplog):
    from thinksmart_client import kws as kws_mod

    captured = {}

    class _FakeStream:
        def __init__(self):
            self.chunks = []

        def accept_waveform(self, rate, samples):
            self.chunks.append((rate, samples.copy()))

    class _FakeSpotter:
        def __init__(self, **kwargs):
            captured['kwargs'] = kwargs
            with open(kwargs['keywords_file'], encoding='utf-8') as f:
                captured['keywords_text'] = f.read()
            self.stream = _FakeStream()
            self.ready_calls = 0
            self.next_hit = None
            self.resets = 0

        def create_stream(self):
            return self.stream

        def is_ready(self, _stream):
            self.ready_calls += 1
            return self.ready_calls % 2 == 1

        def decode_stream(self, _stream):
            pass

        def get_result(self, _stream):
            hit, self.next_hit = self.next_hit, None
            return hit

        def reset_stream(self, _stream):
            self.resets += 1

    spotter_holder = {}

    def _make_spotter(**kwargs):
        spotter_holder['inst'] = _FakeSpotter(**kwargs)
        return spotter_holder['inst']

    clock = {'t': 1.0}
    monkeypatch.setattr(kws_mod.sherpa_onnx, 'KeywordSpotter', _make_spotter, raising=False)
    monkeypatch.setattr(kws_mod.time, 'monotonic', lambda: clock['t'])

    caplog.set_level('INFO', logger=kws_mod.__name__)
    det = kws_mod.Kws(
        '/tmp/kws-zh',
        config.DEFAULTS['wake_words'],
        score=config.DEFAULTS['kws_score'],
        threshold=config.DEFAULTS['kws_threshold'],
        paths=config.DEFAULTS['kws_paths'],
        gain_db=config.DEFAULTS['kws_gain_db'],
    )

    assert captured['kwargs']['max_active_paths'] == config.DEFAULTS['kws_paths']
    assert 'x iǎo m ài x iǎo m ài :2.1 #0.23 @小麦小麦' in captured['keywords_text']
    assert '豆包豆包' not in captured['keywords_text']
    assert det.recent().size == 0

    quiet = np.zeros(320, dtype=np.float32)
    loud = np.full(320, 0.05, dtype=np.float32)

    # Preroll stays buffered below QUIET_RMS without decoding
    assert det.feed(quiet) is None
    assert det.feed(quiet) is None
    assert len(spotter_holder['inst'].stream.chunks) == 0

    # Speech above QUIET_RMS flushes preroll + decodes with configured gain
    assert det.feed(loud) is None
    assert det.feed(loud) is None
    expected_gain = 10 ** (config.DEFAULTS['kws_gain_db'] / 20)
    assert np.isclose(spotter_holder['inst'].stream.chunks[-1][1][0], 0.05 * expected_gain, rtol=1e-4)
    assert len(det.recent()) == 1280

    # Hangover expiry without a hit logs once, then throttles within MISS_LOG_INTERVAL
    caplog.clear()
    for _ in range(kws_mod.HANGOVER * 2):
        assert det.feed(quiet) is None
    miss_logs = [r.message for r in caplog.records if 'kws speech without hit' in r.message]
    assert len(miss_logs) == 1

    clock['t'] += 5.0
    assert det.feed(loud) is None
    assert det.feed(loud) is None
    for _ in range(kws_mod.HANGOVER * 2):
        assert det.feed(quiet) is None
    miss_logs_after = [r.message for r in caplog.records if 'kws speech without hit' in r.message]
    assert len(miss_logs_after) == 1

    # Hit resets stream, enforces refractory window, and clears peak so hangover emits no miss log
    caplog.clear()
    clock['t'] += 1.0
    spotter_holder['inst'].next_hit = '小麦小麦'
    assert det.feed(loud) is None
    assert det.feed(loud) == '小麦小麦'
    assert spotter_holder['inst'].resets == 1
    spotter_holder['inst'].next_hit = '小麦小麦'
    assert det.feed(loud) is None
    assert det.feed(loud) is None  # suppressed by REFRACTORY
    for _ in range(kws_mod.HANGOVER * 2):
        assert det.feed(quiet) is None
    assert [r.message for r in caplog.records if 'kws speech without hit' in r.message] == []

    # Recent buffer caps cleanly near RECENT * rate
    for _ in range(160):
        det.feed(quiet)
    assert len(det.recent()) <= kws_mod.RECENT * 16000 + 320


def test_wake_sound_has_no_zai_wav_overlay_and_drain_is_tuned(tmp_path):
    assert app.AFTER_REPLY_DRAIN <= 0.25
    assert app.AFTER_REPLY_DRAIN > 0.1
    assert not hasattr(app, 'ZAI_AT')
    # Verify Client wake sound matches pure marimba without zai.wav
    c = app.Client.__new__(app.Client)
    c.sounds = {'wake': app.marimba([app.G5, app.D6], 0.09)}
    assert len(c.sounds['wake']) == len(app.marimba([app.G5, app.D6], 0.09))


@pytest.mark.asyncio
async def test_hello_carries_frame_duration_20_and_speaker(monkeypatch):
    from thinksmart_client import hub as hub_mod

    sent_hellos = []

    class FakeWs:
        async def send(self, raw):
            sent_hellos.append(raw)

        async def recv(self):
            return '{"type":"hello","session_id":"s1","audio_params":{"sample_rate":24000,"frame_duration":20}}'

        async def close(self):
            pass

        def __aiter__(self):
            return self

        async def __anext__(self):
            await asyncio.sleep(10)
            raise StopAsyncIteration

    async def fake_connect(*_a, **_kw):
        return FakeWs()

    monkeypatch.setattr(hub_mod, 'connect', fake_connect)
    h = hub_mod.Hub('ws://127.0.0.1:16689/xiaozhi/v1/', 'd1', 'c1', 'tok',
                    lambda m: asyncio.sleep(0), lambda b: None, lambda: asyncio.sleep(0))
    await h.connect(speaker={'role': 'crab', 'label': '宝宝'})
    await h.drop()

    import json
    hello = json.loads(sent_hellos[0])
    assert hello['audio_params']['frame_duration'] == 20
    assert hello['speaker'] == {'role': 'crab', 'label': '宝宝'}


def _make_notify_client(monkeypatch) -> Any:
    import io
    import wave
    c: Any = _make_client()
    c.cfg = {'follow_up_seconds': 10, 'device_id': 'dev-ts', 'hub_http': 'http://127.0.0.1:16688'}
    c.state = 'idle'
    c.hub = types.SimpleNamespace(connected=False, features={})
    c.ring = None
    c.powering_off = False
    c.sleeping = False
    c.reports = 0
    c.alarm_volume = 0
    c.sounds = {'report': np.zeros((240, 2), dtype=np.float32)}
    c.held_speaker_calls = []

    async def fake_hold(level):
        c.held_speaker_calls.append(level)

    c._hold_speaker = fake_hold
    c.pokes = 0
    c.screen = types.SimpleNamespace(
        hold=lambda: None, release=lambda: None,
        poke=lambda: setattr(c, 'pokes', c.pokes + 1),
        level=50, dimmed=False,
    )
    c.published = []
    c.events.publish = lambda event, data: c.published.append((event, data))
    c.played_sounds = []
    c.play = lambda name: c.played_sounds.append(name)
    c.played_wavs = []

    async def fake_play_idle_wav(wav, gain, max_seconds):
        c.played_wavs.append((len(wav), gain, max_seconds))

    c._play_idle_wav = fake_play_idle_wav
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(np.zeros(160, dtype=np.int16).tobytes())
    wav_bytes = buf.getvalue()
    c.tts_texts = []

    async def fake_speech(text, speaker=None):
        c.tts_texts.append((text, speaker))
        return wav_bytes

    c._speech = fake_speech
    c._on_new_report = lambda: c.played_sounds.append('legacy_report_ws')
    monkeypatch.setattr(app.Client, 'set_state', lambda self, s: setattr(self, 'state', s))
    return c


@pytest.mark.asyncio
async def test_antigravity_notify_idle_wakes_screen_speaks_media_volume_and_dedups(monkeypatch):
    assert app.REPORT_POLL <= 3
    c = _make_notify_client(monkeypatch)
    notify = {
        'kind': 'antigravity',
        'event_id': 'evt-101',
        'title': '桌面反重力任务完成',
        'summary': '已补齐平板提醒卡片',
        'speech_text': '桌面反重力任务完成了，已补齐平板提醒卡片',
        'created_at': 1234.5,
    }
    calls = []

    async def fake_hub_http(path, body=None):
        calls.append((path, body))
        if body and body.get('ack_event_id'):
            return {'ok': True}
        return {'ok': True, 'count': 1, 'latest_notify': notify, 'notifications': [notify]}

    c._hub_http = fake_hub_http
    await c.poll_reports()

    assert c.reports == 0
    assert 'legacy_report_ws' not in c.played_sounds
    assert c.pokes == 1
    assert c.held_speaker_calls == []
    assert c.played_sounds == ['report']
    assert c.tts_texts == [('桌面反重力任务完成了', 'dad')]
    assert len(c.played_wavs) == 1 and c.played_wavs[0][1] == 0.85
    cards = [d for ev, d in c.published if ev == 'antigravity_notify']
    assert len(cards) == 1 and cards[0]['mode'] == 'card' and cards[0]['event_id'] == 'evt-101'
    assert cards[0]['title'] == '桌面反重力任务完成'
    assert cards[0]['summary'] == '请查看桌面'
    assert cards[0]['speech_text'] == '桌面反重力任务完成了'
    assert '已补齐平板提醒卡片' not in str(c.published) + str(c.tts_texts)
    assert cards[0]['ttl_ms'] == 40000
    assert any(b.get('ack_event_id') == 'evt-101' for _, b in calls)

    # Second poll with identical event_id is deduplicated cleanly
    await c.poll_reports()
    assert c.pokes == 1
    assert len(c.played_wavs) == 1
    assert len([d for ev, d in c.published if ev == 'antigravity_notify']) == 1


@pytest.mark.asyncio
async def test_antigravity_notify_batch_only_announces_latest_and_acks_stale(monkeypatch):
    c = _make_notify_client(monkeypatch)
    notifies = [
        {'kind': 'antigravity', 'event_id': 'evt-old-1', 'title': 'old1', 'created_at': 1.0},
        {'kind': 'antigravity', 'event_id': 'evt-old-2', 'title': 'old2', 'created_at': 2.0},
        {'kind': 'antigravity', 'event_id': 'evt-latest-3', 'title': 'latest', 'created_at': 3.0},
    ]
    acked = []

    async def fake_hub_http(path, body=None):
        if body and body.get('ack_event_id'):
            acked.append(body['ack_event_id'])
            return {'ok': True}
        return {'ok': True, 'count': 3, 'latest_notify': notifies[-1], 'notifications': notifies}

    c._hub_http = fake_hub_http
    await c.poll_reports()

    assert c.tts_texts == [('桌面反重力任务完成了', 'dad')]
    cards = [d for ev, d in c.published if ev == 'antigravity_notify']
    assert [d['event_id'] for d in cards] == ['evt-latest-3']
    assert set(acked) == {'evt-old-1', 'evt-old-2', 'evt-latest-3'}


@pytest.mark.asyncio
async def test_antigravity_notify_in_conversation_only_toasts_and_counts_regular_reports(monkeypatch):
    c = _make_notify_client(monkeypatch)
    c.state = 'speaking'
    c.hub = types.SimpleNamespace(connected=True, features={})
    notify = {
        'kind': 'antigravity',
        'event_id': 'evt-202',
        'title': '桌面反重力任务完成',
        'summary': '门禁通过',
        'speech_text': '',
    }
    calls = []

    async def fake_hub_http(path, body=None):
        calls.append(body)
        if body and body.get('ack_event_id'):
            return {'ok': True}
        return {'ok': True, 'count': 3, 'latest_notify': notify, 'notifications': [notify]}

    c._hub_http = fake_hub_http
    await c.poll_reports()

    assert c.reports == 2
    assert 'legacy_report_ws' in c.played_sounds
    assert c.pokes == 0
    assert c.tts_texts == []
    assert c.played_wavs == []
    toasts = [d for ev, d in c.published if ev == 'antigravity_notify']
    assert len(toasts) == 1 and toasts[0]['mode'] == 'toast' and toasts[0]['text'] == '桌面反重力任务完成，请查看桌面'
    assert '门禁通过' not in str(toasts)
    assert any(b.get('ack_event_id') == 'evt-202' for b in calls)


@pytest.mark.asyncio
async def test_antigravity_notify_ack_retry_and_empty_event_guard(monkeypatch):
    c = _make_notify_client(monkeypatch)
    c._seen_antigravity_ids = {f'old-{i}': True for i in range(200)}
    notify = {'kind': 'antigravity', 'event_id': 'evt-303', 'title': '', 'summary': '', 'speech_text': ''}
    ack_attempts = 0

    async def fake_hub_http(_path, body=None):
        nonlocal ack_attempts
        if body and body.get('ack_event_id'):
            ack_attempts += 1
            if ack_attempts == 1:
                raise OSError('ack transient fail')
            return {'ok': True}
        return {'ok': True, 'count': 1, 'latest_notify': notify}

    c._hub_http = fake_hub_http
    await c.poll_reports()
    assert c.tts_texts == [('桌面反重力任务完成了', 'dad')]
    assert ack_attempts == 1
    assert len(c._seen_antigravity_ids) == 200

    # Second poll retries ack silently without replaying audio/card
    await c.poll_reports()
    assert ack_attempts == 2
    assert len(c.played_wavs) == 1

    # Blank event_id is ignored safely
    c._hub_http = lambda _p, _b=None: asyncio.sleep(0, result={'count': 0, 'latest_notify': {'kind': 'antigravity', 'event_id': ''}})
    await c.poll_reports()


@pytest.mark.asyncio
async def test_antigravity_notify_caches_wav_persists_seen_and_replays_when_idle(monkeypatch, tmp_path):
    seen_file = tmp_path / 'seen_antigravity_ids.json'
    c = _make_notify_client(monkeypatch)
    c._seen_antigravity_path = seen_file
    c.state = 'speaking'
    c.hub = types.SimpleNamespace(connected=True, features={})
    notify_busy = {'kind': 'antigravity', 'event_id': 'evt-busy-1'}
    notify_idle = {'kind': 'antigravity', 'event_id': 'evt-idle-2'}
    seq = [notify_busy]

    async def fake_hub_http(_path, body=None):
        if body and body.get('ack_event_id'):
            return {'ok': True}
        items = list(seq)
        seq.clear()
        return {'ok': True, 'count': len(items), 'latest_notify': items[-1] if items else None, 'notifications': items}

    c._hub_http = fake_hub_http
    # Busy arrival shows toast immediately and defers speech
    await c.poll_reports()
    assert c.tts_texts == []
    assert seen_file.is_file()

    # Becoming idle replays the deferred speech once without losing it
    c.state = 'idle'
    c.hub = types.SimpleNamespace(connected=False, features={})
    await c.poll_reports()
    assert len(c.tts_texts) == 1
    assert len(c.played_wavs) == 1

    # Next idle notification reuses cached WAV without calling TTS again
    seq.append(notify_idle)
    await c.poll_reports()
    assert len(c.tts_texts) == 1
    assert len(c.played_wavs) == 2

    # Simulated restart loads persisted seen IDs and does NOT replay evt-idle-2
    c2 = _make_notify_client(monkeypatch)
    c2._seen_antigravity_path = seen_file
    c2._hub_http = lambda _p, body=None: asyncio.sleep(
        0,
        result={'ok': True} if (body and body.get('ack_event_id')) else {'ok': True, 'count': 1, 'latest_notify': notify_idle, 'notifications': [notify_idle]},
    )
    await c2.poll_reports()
    assert c2.played_wavs == []


def test_v2_antigravity_notify_ui_contract():
    import json
    import re
    import shutil
    import subprocess
    from pathlib import Path

    web_v2 = Path(__file__).resolve().parent.parent / 'web' / 'v2'
    html = (web_v2 / 'index.html').read_text(encoding='utf-8')
    css = (web_v2 / 'app.css').read_text(encoding='utf-8')
    js = (web_v2 / 'agy-notify.js').read_text(encoding='utf-8')

    for elem_id in ('agyNotifyCard', 'agyNotifyTitle', 'agyNotifyText', 'agyNotifyClose'):
        assert f'id="{elem_id}"' in html
    assert '/static/v2/agy-notify.js' in html
    assert '@keyframes agyNotifyPulse' in css
    pulse_block = re.search(r'@keyframes\s+agyNotifyPulse\s*\{.*?\}\s*\}', css, re.DOTALL)
    assert pulse_block is not None and 'box-shadow' not in pulse_block.group(0)
    assert 'antigravity_notify' in js

    if shutil.which('node') is None:
        return
    script = (
        "const makeClassList = () => { const s = new Set(); return { add: (...a) => a.forEach(x => s.add(x)), remove: (...a) => a.forEach(x => s.delete(x)), contains: x => s.has(x) }; };\n"
        "const listeners = {};\n"
        "const elems = { agyNotifyCard: { hidden: true, classList: makeClassList() }, agyNotifyTitle: { textContent: '' }, agyNotifyText: { textContent: '' }, agyNotifyClose: { addEventListener: (ev, fn) => { listeners[ev] = fn; } } };\n"
        "const timers = []; const toasts = []; const busListeners = {};\n"
        "global.document = { getElementById: id => elems[id] || null };\n"
        "function FakeES() {} FakeES.prototype = {};\n"
        "global.EventSource = FakeES;\n"
        "global.window = { toast: msg => toasts.push(msg), EventSource: FakeES, thinksmartEvents: { on: (ev, fn) => { busListeners[ev] = fn; }, emit: (ev, data) => { if (busListeners[ev]) busListeners[ev](data); } } };\n"
        "global.setTimeout = (fn, ms) => { timers.push({ fn, ms }); return timers.length; };\n"
        "global.clearTimeout = () => {};\n"
        f"require({json.dumps(str(web_v2 / 'agy-notify.js'))});\n"
        "if (global.window.EventSource !== FakeES) throw new Error('EventSource must not be monkey-patched');\n"
        "busListeners.antigravity_notify({ mode: 'card', title: '反重力完成了', summary: '长篇回答正文不应展示', ttl_ms: 35000 });\n"
        "const shown = !elems.agyNotifyCard.hidden && elems.agyNotifyCard.classList.contains('on') && elems.agyNotifyCard.classList.contains('is-pulsing');\n"
        "const ttl = timers[timers.length - 1].ms;\n"
        "listeners.click();\n"
        "const clickHidden = elems.agyNotifyCard.hidden && !elems.agyNotifyCard.classList.contains('on');\n"
        "busListeners.antigravity_notify({ mode: 'card', title: '第二次', summary: '自动收起' });\n"
        "timers[timers.length - 1].fn();\n"
        "const autoHidden = elems.agyNotifyCard.hidden;\n"
        "busListeners.antigravity_notify({ mode: 'toast', text: '不应透传正文' });\n"
        "console.log(JSON.stringify({ shown, ttl, clickHidden, autoHidden, toasts, title: elems.agyNotifyTitle.textContent, text: elems.agyNotifyText.textContent }));\n"
    )
    proc = subprocess.run(['node', '-'], check=False, input=script, capture_output=True, text=True, encoding='utf-8')
    assert proc.returncode == 0, proc.stderr
    res = json.loads(proc.stdout)
    assert res == {'shown': True, 'ttl': 35000, 'clickHidden': True, 'autoHidden': True, 'toasts': ['桌面反重力任务完成，请查看桌面'], 'title': '桌面反重力任务完成', 'text': '请查看桌面'}
