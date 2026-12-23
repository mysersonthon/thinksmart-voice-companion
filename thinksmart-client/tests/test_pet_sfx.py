"""Unit tests for M2-2 pet touch sound effects (pet_sfx.py, Client.play_pet_sfx, /api/pet/sfx)."""
import sys

import numpy as np
import pytest
from aiohttp.test_utils import TestClient, TestServer

from thinksmart_client import pet_sfx

if sys.platform != 'win32':
    import test_barge_in
    from thinksmart_client import web
else:
    test_barge_in = None
    web = None


def _make_sfx_client():
    c = test_barge_in.make_client()
    c.pet_sounds = pet_sfx.build_pet_sounds()
    c._last_pet_sfx = 0.0
    return c


def test_build_pet_sounds_shapes_and_soft_peak():
    sounds = pet_sfx.build_pet_sounds()
    expected = {'poke', 'dodge', 'dizzy', 'shy', 'tickle', 'pet', 'starry'}
    assert set(sounds) == expected
    for kind, wave in sounds.items():
        assert wave.dtype == np.float32
        assert wave.ndim == 2 and wave.shape[1] == 2
        assert 0.01 < float(np.max(np.abs(wave))) <= 0.16, f'{kind} peak out of gentle range'
        assert float(np.max(np.abs(wave[-1]))) < 0.005, f'{kind} missing tail fade'


@pytest.mark.skipif(sys.platform == 'win32', reason='Client audio stack requires POSIX fcntl/libspeexdsp')
def test_play_pet_sfx_guards_and_cooldown(monkeypatch):
    c = _make_sfx_client()
    now = [10.0]
    monkeypatch.setattr('thinksmart_client.app.time.monotonic', lambda: now[0])

    assert c.play_pet_sfx('poke') is True
    assert c.audio.player.buffered() > 0.05

    assert c.play_pet_sfx('dodge') is False
    c.audio.player.trim(0)
    now[0] += 0.30
    assert c.play_pet_sfx('dodge') is True

    now[0] += 0.30
    assert c.play_pet_sfx('unknown') is False

    c.audio.player.trim(0)
    c.sleeping = True
    assert c.play_pet_sfx('pet') is False
    c.sleeping = False

    c.keys.mic_on = False
    assert c.play_pet_sfx('pet') is False
    c.keys.mic_on = True

    c.state = 'listening'
    assert c.play_pet_sfx('pet') is False
    c.state = 'idle'

    c.ring = object()
    assert c.play_pet_sfx('pet') is False


@pytest.mark.skipif(sys.platform == 'win32', reason='Client audio stack requires POSIX fcntl/libspeexdsp')
@pytest.mark.asyncio
async def test_web_pet_sfx_route(monkeypatch):
    c = _make_sfx_client()
    now = [20.0]
    monkeypatch.setattr('thinksmart_client.app.time.monotonic', lambda: now[0])
    app = web.make_app(c)
    async with TestClient(TestServer(app)) as cli:
        resp = await cli.post('/api/pet/sfx', json={'kind': 'starry'})
        assert resp.status == 200
        data = await resp.json()
        assert data == {'ok': True, 'played': True}
