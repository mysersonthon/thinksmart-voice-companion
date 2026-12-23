"""Client-side unit & Web API tests for no-60s-cap upload and Dad-mode long dictation."""

from __future__ import annotations

import asyncio
import types
from typing import Any

import pytest
import test_barge_in
from aiohttp.test_utils import TestClient, TestServer
from thinksmart_client import app as app_mod
from thinksmart_client import web
from thinksmart_client.long_dictation import (
    LongDictationManager,
    merge_dictation_segments,
)


def _make_dad_client() -> Any:
    c: Any = test_barge_in.make_client()
    c.cfg = {'follow_up_seconds': 10, 'device_id': '94:08:53:2c:f0:4b', 'hub_http': 'http://127.0.0.1:16688'}
    c.tools_listed = asyncio.Event()
    c.tools_listed.set()
    c.play = lambda _name: None
    c.speaker = types.SimpleNamespace(
        role='dad',
        label=lambda: '爸爸',
        view=lambda: {'role': 'dad', 'label': '爸爸'},
        mark_activity=lambda: None,
        apply_command=lambda _text: None,
        select=lambda role, source='manual': setattr(c.speaker, 'role', role) or True,
        is_enrolling=lambda: False,
        should_listen_ambient=lambda *_a, **_kw: False,
    )
    c.long_dictation = LongDictationManager()
    c._dictation_flush_event = asyncio.Event()
    c._notify_speaker = lambda: asyncio.sleep(0)
    return c


def test_long_dictation_manager_segment_merging_and_role_guard():
    assert merge_dictation_segments(['第一句', '第二句。', 'Hello', 'world']) == '第一句，第二句。Hello world'
    mgr = LongDictationManager()
    with pytest.raises(PermissionError):
        mgr.set_enabled(True, 'crab')
    assert mgr.enabled is False
    view = mgr.start('dad', now=10.0)
    assert view['active'] is True and view['recording_lock'] is True
    mgr.append_segment('今天讨论一下边缘硬件V2方案', now=20.0)
    v2 = mgr.append_segment('重点解决60秒截断和长口述', now=50.0)
    assert v2 is not None
    assert v2['char_count'] == len(v2['draft'])
    assert '今天讨论一下边缘硬件V2方案，重点解决60秒截断和长口述' == v2['draft']
    assert mgr.on_role_changed('crab') is True
    assert mgr.active is False and mgr.enabled is False and mgr.recording_lock is False and mgr.draft_text == ''


@pytest.mark.asyncio
async def test_no_60s_hard_cap_180s_realtime_and_manual_upload():
    assert not hasattr(app_mod, 'MAX_LISTEN')
    c = _make_dad_client()
    await c.start_listening('realtime')
    c.listen_since = 0.0
    c.deadline = 10.0
    c.audio.mic_level = app_mod.SPEECH_RMS + 0.02

    for t in (30.0, 60.0, 61.0, 120.0, 180.0):
        await c._tick_active_upload(t)
        await c._tick_deadline(t)
        assert c.uploading is True
        assert c.state == 'listening'
        assert c.deadline == t + 2.5

    # Stop talking and verify normal follow-up deadline still closes cleanly
    c.audio.mic_level = 0.0
    await c._tick_deadline(183.0)
    assert c.uploading is False


@pytest.mark.asyncio
async def test_long_dictation_120s_multi_pauses_zero_premature_submit():
    c = _make_dad_client()
    published: list[tuple[str, dict]] = []
    orig_pub = c.events.publish

    def _capture(ev, data):
        published.append((ev, data))
        orig_pub(ev, data)

    c.events.publish = _capture

    res = await c.start_dictation()
    assert res['ok'] is True
    assert c.hub.sent[-1] == {'type': 'listen', 'state': 'start', 'mode': 'manual', 'dictation': True}
    assert c.uploading is True and c.listen_mode == 'manual' and c.deadline is None

    # Simulate 120s with 3 pauses (2.5s~4.0s) and incremental partial stt
    c.listen_since = 0.0
    for pause_t, chunk in ((30.0, '首先把门禁和语音合成拆清楚'), (65.0, '然后把普通停顿调到九百毫秒'), (115.0, '最后确保爸爸模式能连续口述三分钟')):
        c.audio.mic_level = 0.0
        await c._tick_active_upload(pause_t)
        await c._on_json({'type': 'vad', 'state': 'empty'})
        await c._on_json({'type': 'stt', 'text': chunk, 'partial': True})
        assert c.uploading is True
        assert c.state == 'listening'
        assert not any(m.get('state') == 'detect' for m in c.hub.sent)

    await c._tick_active_upload(120.0)
    assert c.uploading is True
    view = c.dictation_view()
    assert view['segment_count'] == 3
    assert view['char_count'] == len(view['draft'])
    assert any(ev == 'dictation' and d.get('char_count') == view['char_count'] for ev, d in published)

    # Manual send commits once
    send_res = await c.send_dictation()
    assert send_res['ok'] is True
    assert {'type': 'listen', 'state': 'stop', 'dictation': 'flush'} in c.hub.sent
    detects = [m for m in c.hub.sent if m.get('type') == 'listen' and m.get('state') == 'detect']
    assert len(detects) == 1
    assert detects[0]['text'] == send_res['text']
    assert '首先把门禁和语音合成拆清楚' in detects[0]['text']
    assert '最后确保爸爸模式能连续口述三分钟' in detects[0]['text']
    assert c.state == 'thinking'
    assert c.dictation_view()['active'] is False
    assert c.dictation_view()['recording_lock'] is False


@pytest.mark.asyncio
async def test_long_dictation_cancel_and_crab_auto_disable():
    c = _make_dad_client()
    await c.start_dictation()
    await c._on_json({'type': 'stt', 'text': '写到一半取消的草稿', 'partial': True})
    assert c.dictation_view()['char_count'] > 0

    cancel_res = await c.cancel_dictation(reason='user_cancel')
    assert cancel_res['ok'] is True
    assert c.uploading is False and c.state == 'idle'
    assert c.dictation_view()['active'] is False
    assert c.dictation_view()['recording_lock'] is False
    assert c.dictation_view()['draft'] == ''
    assert not any(m.get('state') == 'detect' for m in c.hub.sent)

    # Switching to Crab mid-dictation disables and cancels cleanly
    await c.start_dictation()
    await c._on_json({'type': 'stt', 'text': '切换角色前的话', 'partial': True})
    await c.select_speaker('crab', source='manual')
    view = c.dictation_view()
    assert view['allowed'] is False and view['enabled'] is False and view['active'] is False
    assert view['recording_lock'] is False and c.uploading is False

    with pytest.raises(PermissionError):
        await c.set_dictation_mode(True)
    with pytest.raises(PermissionError):
        await c.start_dictation()


@pytest.mark.asyncio
async def test_dictation_web_api_routes():
    c = _make_dad_client()
    app = web.make_app(c)
    async with TestClient(TestServer(app)) as cli:
        r0 = await cli.get('/api/dictation')
        assert r0.status == 200
        assert (await r0.json())['dictation']['allowed'] is True

        r_mode = await cli.post('/api/dictation/mode', json={'enabled': True})
        assert r_mode.status == 200
        assert (await r_mode.json())['dictation']['enabled'] is True

        r_start = await cli.post('/api/dictation/start')
        assert r_start.status == 200
        assert (await r_start.json())['dictation']['active'] is True

        await c._on_json({'type': 'stt', 'text': '通过网页接口口述的内容', 'partial': True})
        r_send = await cli.post('/api/dictation/send')
        assert r_send.status == 200
        send_body = await r_send.json()
        assert send_body['ok'] is True and send_body['text'] == '通过网页接口口述的内容'

        await cli.post('/api/dictation/start')
        r_cancel = await cli.post('/api/dictation/cancel')
        assert r_cancel.status == 200
        assert (await r_cancel.json())['dictation']['active'] is False

        await c.select_speaker('crab', source='manual')
        r_crab = await cli.post('/api/dictation/start')
        assert r_crab.status == 403
