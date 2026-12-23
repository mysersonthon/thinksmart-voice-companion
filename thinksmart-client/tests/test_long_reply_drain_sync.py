"""Regression tests for ThinkSmart staying in speaking state until long reply audio drains."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest
from test_barge_in import ask, make_client, tick


class _DrainablePlayer:
    def __init__(self, initial_buffered: float = 0.0):
        self._buf = initial_buffered
        self.last_sound = time.monotonic()
        self.ran_out = []
        self.late = []
        self.trimmed = False

    def buffered(self) -> float:
        return self._buf

    def push(self, _pcm) -> None:
        return None

    def trim(self, secs: float = 0.0) -> None:
        self._buf = secs
        self.trimmed = True

    def finish(self) -> None:
        return None

    def drain_step(self, secs: float) -> None:
        self._buf = max(0.0, self._buf - secs)
        if self._buf > 0:
            self.last_sound = time.monotonic()


@pytest.mark.asyncio
async def test_long_reply_keeps_speaking_until_buffered_audio_drains_listen_after_reply():
    c: Any = make_client()
    player = _DrainablePlayer(initial_buffered=0.0)
    c.audio.player = player
    await ask(c, '讲个五分钟的睡前故事')
    assert c.state == 'speaking' and c.listen_after_reply

    # Simulate long reply with 8.0s of audio buffered when hub sends tts stop (interrupted=False)
    player._buf = 8.0
    await c._on_json({'type': 'tts', 'state': 'stop', 'interrupted': False})

    # Even if >3s pass (previously hardcoded 3s timeout!), state MUST remain speaking while audio plays
    await asyncio.sleep(0.05)
    assert c.state == 'speaking'

    # Run real _listen_after_reply with virtual clock advancing >3s while 8s audio drains
    real_monotonic = time.monotonic
    offset = 0.0

    def _fake_monotonic():
        return real_monotonic() + offset

    orig_sleep = asyncio.sleep
    sleeps = 0

    async def _step_sleep(_dt):
        nonlocal offset, sleeps
        sleeps += 1
        assert c.state == 'speaking'
        if sleeps == 1:
            # 4.0s elapsed (> old 3s hardcoded cap!), still 4.0s buffered
            offset = 4.0
            player._buf = 4.0
        else:
            offset = 8.1
            player.drain_step(4.0)
        await orig_sleep(0)

    c.listen_after_reply = True
    c.set_state('speaking')
    player._buf = 8.0
    from thinksmart_client import app as client_app

    old_mono = client_app.time.monotonic
    old_sleep = client_app.asyncio.sleep
    client_app.time.monotonic = _fake_monotonic
    client_app.asyncio.sleep = _step_sleep
    try:
        await c._listen_after_reply()
    finally:
        client_app.time.monotonic = old_mono
        client_app.asyncio.sleep = old_sleep

    assert sleeps >= 2
    assert c.state == 'listening'


@pytest.mark.asyncio
async def test_long_reply_with_mic_off_no_listen_after_reply_stays_speaking_until_drained():
    c: Any = make_client()
    player = _DrainablePlayer(initial_buffered=0.0)
    c.audio.player = player
    c.keys.mic_on = False
    c.listen_after_reply = False
    c.uploading = False
    c.set_state('speaking')
    c.bot_msg = c.add_message('bot', '很长一段回复内容，正在播放中')

    player._buf = 5.0
    await c._on_json({'type': 'tts', 'state': 'stop', 'interrupted': False})

    # Must NOT immediately drop to idle while 5.0s of audio remain buffered!
    assert c.state == 'speaking', "Must stay in speaking (keeping animation & subtitles) while audio plays"

    # Once audio buffer finishes draining, state transitions cleanly to idle
    player._buf = 0.0
    await tick(c)
    await asyncio.sleep(0.05)
    assert c.state == 'idle'
    assert not player.trimmed


@pytest.mark.asyncio
async def test_interrupted_tts_stop_trims_immediately_and_does_not_hang_in_speaking():
    c: Any = make_client()
    player = _DrainablePlayer(initial_buffered=6.0)
    c.audio.player = player
    c.listen_after_reply = False
    c.uploading = False
    c.set_state('speaking')

    await c._on_json({'type': 'tts', 'state': 'stop', 'interrupted': True})
    assert player.trimmed is True
    assert c.state == 'idle'
