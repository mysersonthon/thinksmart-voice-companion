"""Regression tests for waking up after long idle / farewell / half-closed channel races."""
import asyncio
import time
from types import SimpleNamespace
from typing import Any

import pytest
import test_barge_in
from thinksmart_client import app as app_mod
from thinksmart_client.hub import Hub


class ReconnectableHub:
    def __init__(self, fail_first_send=False):
        self.ws = object()
        self.features = {'vad_end': True}
        self.sent = []
        self.connects = 0
        self.drops = 0
        self.fail_first_send = fail_first_send
        self.close_reason: str | None = None

    @property
    def connected(self):
        return self.ws is not None

    async def connect(self, speaker=None):
        self.connects += 1
        self.ws = object()

    async def send(self, msg):
        if self.fail_first_send and msg.get('type') == 'listen' and msg.get('state') == 'start':
            self.fail_first_send = False
            return False
        self.sent.append(msg)
        return True

    async def drop(self):
        self.drops += 1
        self.ws = None

    async def close(self):
        self.ws = None


def _make_client(hub) -> Any:
    c: Any = test_barge_in.make_client()
    c.hub = hub
    c.tools_listed = asyncio.Event()
    c.play = lambda name: c._played.append(name)
    c._played = []
    c._hub_activity_at = time.monotonic()
    c._wake_recovered = False
    c._session_seq = 0
    c.listen_mode = None
    return c


@pytest.mark.asyncio
async def test_wake_after_long_idle_replaces_stale_channel_silently():
    hub = ReconnectableHub()
    c = _make_client(hub)
    c._hub_activity_at = time.monotonic() - (app_mod.STALE_IDLE_HUB_SECONDS + 5)

    await c.wake('voice')

    assert hub.drops == 1
    assert hub.connects == 1
    assert 'bye' not in c._played
    assert c.state == 'listening' and c.uploading
    assert hub.sent[-1] == {'type': 'listen', 'state': 'start', 'mode': 'realtime'}


@pytest.mark.asyncio
async def test_wake_retries_once_when_listen_start_hits_closed_socket():
    hub = ReconnectableHub(fail_first_send=True)
    c = _make_client(hub)

    await c.wake('voice')

    assert hub.drops == 1
    assert hub.connects == 1
    assert 'bye' not in c._played
    assert c.state == 'listening' and c.uploading
    assert hub.sent[-1] == {'type': 'listen', 'state': 'start', 'mode': 'realtime'}


@pytest.mark.asyncio
async def test_close_right_after_wake_recovers_without_bye_chime():
    hub = ReconnectableHub()
    c = _make_client(hub)

    await c.wake('voice')
    assert c.state == 'listening' and c.uploading

    hub.ws = None
    await c._on_closed()
    await asyncio.sleep(0)
    await asyncio.sleep(0)

    assert 'bye' not in c._played
    assert hub.connects == 1
    assert c.state == 'listening' and c.uploading
    assert len([m for m in hub.sent if m.get('type') == 'listen' and m.get('state') == 'start']) == 2


@pytest.mark.asyncio
async def test_hub_drop_suppresses_on_closed_callback():
    closed = []

    class FakeWs:
        def __init__(self):
            self.closed = False
            self._gate = asyncio.Event()

        def __aiter__(self):
            return self

        async def __anext__(self):
            await self._gate.wait()
            raise StopAsyncIteration

        async def close(self):
            self.closed = True
            self._gate.set()

    async def on_closed():
        closed.append(True)

    hub: Any = Hub('ws://x', 'd', 'c', 't', lambda m: asyncio.sleep(0), lambda b: None, on_closed)
    ws = hub.ws = FakeWs()
    reader = asyncio.create_task(hub._read(ws))
    await asyncio.sleep(0)
    await hub.drop()
    await reader
    assert ws.closed and not hub.connected and closed == []


@pytest.mark.asyncio
async def test_end_button_does_not_trigger_wake_recovery():
    hub = ReconnectableHub()
    c = _make_client(hub)

    await c.wake('voice')
    assert c.state == 'listening' and c.uploading

    await c.end()
    await c._on_closed()
    await asyncio.sleep(0)

    assert 'bye' in c._played
    assert c.state == 'idle' and not c.uploading
    assert hub.connects == 0


@pytest.mark.asyncio
async def test_wake_during_farewell_tts_interrupts_and_starts_fresh_listening():
    hub = ReconnectableHub()
    c = _make_client(hub)
    c.state = 'speaking'
    c.bot_msg = {'role': 'bot', 'text': '好一会儿没听到你说话，我先休息啦'}
    c._hub_activity_at = time.monotonic() - 200  # must NOT drop when in_turn()

    await c.wake('voice')

    assert hub.drops == 0
    assert c.state == 'listening' and c.uploading
    assert [(m.get('type'), m.get('state')) for m in hub.sent[-2:]] == [('abort', None), ('listen', 'start')]


@pytest.mark.asyncio
async def test_say_retries_once_when_idle_channel_already_closed():
    class SayRetryHub(ReconnectableHub):
        def __init__(self):
            super().__init__()
            self.fail_detect = True

        async def send(self, msg):
            if self.fail_detect and msg.get('state') == 'detect':
                self.fail_detect = False
                return False
            self.sent.append(msg)
            return True

    hub = SayRetryHub()
    c = _make_client(hub)
    c.tools_listed.set()
    await c.say('今天天气')

    assert hub.drops == 1 and hub.connects == 1
    assert c.state == 'thinking'
    assert hub.sent[-1] == {'type': 'listen', 'state': 'detect', 'text': '今天天气'}


@pytest.mark.asyncio
async def test_close_right_after_wake_recovers_only_once_per_wake():
    hub = ReconnectableHub()
    c = _make_client(hub)

    await c.wake('voice')
    assert c.state == 'listening' and c.uploading

    hub.ws = None
    await c._on_closed()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert hub.connects == 1
    assert c.state == 'listening' and c.uploading
    assert c._wake_recovered is True

    # A second immediate close within WAKE_RECOVER_WINDOW must NOT loop.
    hub.ws = None
    await c._on_closed()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert hub.connects == 1
    assert 'bye' in c._played
    assert c.state == 'idle' and not c.uploading
    assert len([m for m in hub.sent if m.get('type') == 'listen' and m.get('state') == 'start']) == 2

    # A fresh wake() resets the recovery budget.
    c._played.clear()
    await c.wake('voice')
    assert c._wake_recovered is False
    hub.ws = None
    await c._on_closed()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert hub.connects == 3
    assert c.state == 'listening' and c.uploading


class _GatedConnectHub(ReconnectableHub):
    def __init__(self):
        super().__init__()
        self.ws = None
        self.connect_gate = asyncio.Event()

    async def connect(self, speaker=None):
        self.connects += 1
        await self.connect_gate.wait()
        self.ws = object()


@pytest.mark.asyncio
async def test_end_during_async_connect_cancels_wake_ptt_and_recovery():
    # 1. wake() awaiting ensure_connected() when end() fires
    hub = _GatedConnectHub()
    c = _make_client(hub)
    wake_task = asyncio.create_task(c.wake('voice'))
    await asyncio.sleep(0)
    assert c.state == 'connecting' and not hub.connected

    await c.end()
    assert c.state == 'idle' and not c.uploading
    hub.connect_gate.set()
    await wake_task
    assert c.state == 'idle' and not c.uploading and not hub.connected
    assert hub.drops == 1
    assert not any(m.get('type') == 'listen' and m.get('state') == 'start' for m in hub.sent)

    # 2. ptt_start() awaiting ensure_connected() when end() fires
    hub = _GatedConnectHub()
    c = _make_client(hub)
    ptt_task = asyncio.create_task(c.ptt_start())
    await asyncio.sleep(0)
    assert c.state == 'connecting' and c.ptt_held

    await c.end()
    hub.connect_gate.set()
    await ptt_task
    assert c.state == 'idle' and not c.uploading and not c.ptt_held and not hub.connected
    assert hub.drops == 1
    assert not any(m.get('type') == 'listen' and m.get('state') == 'start' for m in hub.sent)

    # 3. _recover_wake_listen() awaiting ensure_connected() when end() fires
    hub = _GatedConnectHub()
    hub.ws = object()
    c = _make_client(hub)
    await c.wake('voice')
    assert len([m for m in hub.sent if m.get('type') == 'listen' and m.get('state') == 'start']) == 1

    hub.ws = None
    hub.connect_gate.clear()
    await c._on_closed()
    await asyncio.sleep(0)
    assert c.state == 'connecting'

    await c.end()
    hub.connect_gate.set()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert c.state == 'idle' and not c.uploading and not hub.connected
    assert len([m for m in hub.sent if m.get('type') == 'listen' and m.get('state') == 'start']) == 1


@pytest.mark.asyncio
async def test_new_wake_after_end_while_previous_connect_pending_succeeds():
    hub = _GatedConnectHub()
    c = _make_client(hub)

    first = asyncio.create_task(c.wake('voice'))
    await asyncio.sleep(0)
    await c.end()

    second = asyncio.create_task(c.wake('button'))
    await asyncio.sleep(0)
    hub.connect_gate.set()
    await asyncio.gather(first, second)

    assert c.state == 'listening' and c.uploading and hub.connected
    assert len([m for m in hub.sent if m.get('type') == 'listen' and m.get('state') == 'start']) == 1


@pytest.mark.asyncio
async def test_recover_wake_listen_resets_to_idle_when_reconnect_fails():
    hub = ReconnectableHub()
    c = _make_client(hub)

    await c.wake('voice')
    assert c.state == 'listening' and c.uploading

    async def fail_reconnect(epoch=None):
        return False

    c.ensure_connected = fail_reconnect
    hub.ws = None
    await c._on_closed()
    await asyncio.sleep(0)
    await asyncio.sleep(0)

    assert c.state == 'idle'
    assert not c.uploading


@pytest.mark.asyncio
async def test_idle_voice_wake_sends_detect_waits_for_greeting_then_opens_realtime(monkeypatch):
    monkeypatch.setattr(app_mod, 'AFTER_REPLY_DRAIN', 0.12)
    hub = ReconnectableHub()
    hub.ws = None
    recorded_speakers = []

    async def connect_with_speaker(speaker=None):
        recorded_speakers.append(speaker)
        hub.connects += 1
        hub.ws = object()
    hub.connect = connect_with_speaker

    c = _make_client(hub)
    c.speaker = SimpleNamespace(
        role='crab',
        label=lambda: '宝宝',
        view=lambda: {'role': 'crab'},
        mark_activity=lambda: None,
        apply_command=lambda text: None,
        is_enrolling=lambda: False,
        should_listen_ambient=lambda *a, **kw: False,
    )
    c.audio.player.last_sound = 0.0

    await c.voice_wake('小麦小麦', [0.0] * 320)

    assert recorded_speakers == [{'role': 'crab', 'label': '宝宝'}]
    assert hub.sent == [{'type': 'listen', 'state': 'detect', 'text': '小麦小麦'}]
    assert not c.uploading
    assert 'wake' not in c._played

    # Server sends cached greeting: tts start -> sentence_start -> audio -> tts stop(interrupted=False)
    await c._on_json({'type': 'tts', 'state': 'start'})
    await c._on_json({'type': 'tts', 'state': 'sentence_start', 'text': '来啦'})
    c._on_audio(test_barge_in.PACKET)
    await c._on_json({'type': 'tts', 'state': 'stop', 'interrupted': False})
    assert not c.uploading

    test_barge_in.play(c, 0.06)
    await asyncio.sleep(app_mod.AFTER_REPLY_DRAIN + 0.08)

    assert c.uploading and c.state == 'listening'
    assert c.heard is False
    assert hub.sent[-1] == {'type': 'listen', 'state': 'start', 'mode': 'realtime'}


@pytest.mark.asyncio
async def test_idle_voice_wake_offline_plays_error_and_returns_idle():
    class FailingHub(ReconnectableHub):
        def __init__(self):
            super().__init__()
            self.ws = None

        async def connect(self, speaker=None):
            raise OSError('network unreachable')

    hub = FailingHub()
    c = _make_client(hub)
    toasts = []
    c.events.publish = lambda event, data: toasts.append((event, data))

    await c.voice_wake('小麦小麦', [0.0] * 320)

    assert 'error' in c._played
    assert c.state == 'idle' and not c.uploading
    assert any(ev == 'toast' and data.get('kind') == 'error' for ev, data in toasts)


@pytest.mark.asyncio
async def test_normal_farewell_close_skips_bye_chime_while_error_close_keeps_it():
    # 1. Server plays farewell and closes normally -> no extra 'bye' chime
    hub = ReconnectableHub()
    hub.close_reason = 'server_close'
    c = _make_client(hub)
    await c.start_listening('realtime')
    await c._on_json({'type': 'stt', 'text': '退下了'})
    await c._on_json({'type': 'tts', 'state': 'start'})
    await c._on_json({'type': 'tts', 'state': 'sentence_start', 'text': '我先退下啦'})
    await c._on_json({'type': 'tts', 'state': 'stop', 'interrupted': False})
    hub.ws = None
    await c._on_closed()

    assert 'bye' not in c._played
    assert c.state == 'idle' and not c.uploading

    # 2. Unexpected error disconnect after farewell stop -> still distinguishable
    hub2 = ReconnectableHub()
    hub2.close_reason = 'error'
    c2 = _make_client(hub2)
    c2._tts_finished_cleanly = True
    hub2.ws = None
    await c2._on_closed()
    assert 'bye' in c2._played


@pytest.mark.asyncio
async def test_hub_records_close_reason_for_server_client_and_error_closes():
    class OkCloseWs:
        def __aiter__(self):
            return self

        async def __anext__(self):
            raise StopAsyncIteration

        async def close(self):
            pass

    closed = []

    async def on_closed():
        closed.append(True)

    hub: Any = Hub('ws://x', 'd', 'c', 't', lambda m: asyncio.sleep(0), lambda b: None, on_closed)
    ws = hub.ws = OkCloseWs()
    await hub._read(ws)
    assert hub.close_reason == 'server_close' and closed == [True]

    class ErrorWs:
        def __aiter__(self):
            return self

        async def __anext__(self):
            raise RuntimeError('boom')

        async def close(self):
            pass

    hub2: Any = Hub('ws://x', 'd', 'c', 't', lambda m: asyncio.sleep(0), lambda b: None, on_closed)
    ws2 = hub2.ws = ErrorWs()
    await hub2._read(ws2)
    assert hub2.close_reason == 'error'

    class ClientCloseWs:
        async def close(self):
            pass

    hub3: Any = Hub('ws://x', 'd', 'c', 't', lambda m: asyncio.sleep(0), lambda b: None, on_closed)
    hub3.ws = ClientCloseWs()
    await hub3.close()
    assert hub3.close_reason == 'client_close'

