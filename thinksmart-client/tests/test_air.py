"""Unit tests for Daikin air quality monitor, alert state machine, context, web, and MCP integration."""
import asyncio
import contextlib
import io
import json
import math
import sys
import types
import wave

import numpy as np
import pytest
from aiohttp import web as aiohttp_web
from aiohttp.test_utils import TestClient, TestServer

from thinksmart_client import air, config, mcp


def _sensor(value, valid=True, age_ms=500):
    return {'valid': valid, 'value': value, 'age_ms': age_ms}


def _payload(temp=23.0, hum=50, co2=500, tvoc=120, pm25=12, pm10=20, warmup=0):
    return {
        'co2_warmup_seconds_remaining': warmup,
        'sensors': {
            'temperature': _sensor(temp) if temp is not None else {'valid': False, 'value': None},
            'humidity': _sensor(hum) if hum is not None else {'valid': False, 'value': None},
            'co2': _sensor(co2) if co2 is not None else {'valid': False, 'value': None},
            'tvoc': _sensor(tvoc) if tvoc is not None else {'valid': False, 'value': None},
            'pm25': _sensor(pm25) if pm25 is not None else {'valid': False, 'value': None},
            'pm10': _sensor(pm10) if pm10 is not None else {'valid': False, 'value': None},
        },
    }


def _wav_bytes(duration_s=0.1, rate=16000):
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(np.zeros(int(rate * duration_s), dtype=np.int16).tobytes())
    return buf.getvalue()


@contextlib.contextmanager
def _client_imports():
    """Import app and web cleanly on Windows where POSIX fcntl/libspeexdsp are absent."""
    if sys.platform != 'win32':
        import test_barge_in
        from thinksmart_client import app, web
        yield app, web, test_barge_in.make_client
        return

    saved = {}
    stubs = {
        'fcntl': types.ModuleType('fcntl'),
        'sounddevice': types.ModuleType('sounddevice'),
        'sherpa_onnx': types.ModuleType('sherpa_onnx'),
        'thinksmart_client.webrtc_apm': types.ModuleType('thinksmart_client.webrtc_apm'),
    }
    stubs['fcntl'].ioctl = lambda *_a, **_kw: None
    speex = types.ModuleType('thinksmart_client.speex_aec')
    speex.LinearAec = lambda *_a, **_kw: None
    stubs['thinksmart_client.speex_aec'] = speex
    opus = types.ModuleType('thinksmart_client.opus')
    opus.Encoder = lambda *_a: types.SimpleNamespace(encode=lambda _pcm: b'')
    opus.Decoder = lambda *_a: types.SimpleNamespace(decode=lambda p: np.zeros(len(p), dtype=np.float32))
    stubs['thinksmart_client.opus'] = opus

    for name, mod in stubs.items():
        saved[name] = sys.modules.get(name)
        sys.modules[name] = mod
    try:
        from thinksmart_client import app, web
        from thinksmart_client.audio import Player

        def make_fake_client():
            c = app.Client.__new__(app.Client)
            c.cfg = {'follow_up_seconds': 10, 'hub_http': 'http://127.0.0.1:16688'}
            c.events = app.Events()
            c.state = 'idle'
            c.hub = types.SimpleNamespace(connected=False)
            c.audio = types.SimpleNamespace(player=Player())
            c.screen = types.SimpleNamespace(poke=lambda: None)
            c.keys = types.SimpleNamespace(mic_on=True)
            c.speaker = types.SimpleNamespace(role='dad')
            c.sleeping = False
            c.ring = None
            c.powering_off = False
            c.sounds = {}
            c.models = {'current': None, 'options': []}
            c.threads = {}
            c.entry = None
            c.sleep = {'enabled': False, 'start': '22:00', 'end': '07:00'}
            c.screen_off = {'enabled': True, 'minutes': 5}
            c.reports = 0
            c.volume = 60
            c.air = air.AirMonitor()
            c.status = lambda: {'state': c.state}
            c.alarm_view = lambda: {'items': [], 'missed': []}
            c.bt = types.SimpleNamespace(view=lambda: {'enabled': True})
            return c

        yield app, web, make_fake_client
    finally:
        for name, old in saved.items():
            if old is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old


# ---- 1. Thresholds, evaluation, spotlight, headline, advice ----

def test_all_normal_and_boundary_thresholds():
    mon = air.AirMonitor()
    view = mon.update_from_payload(_payload(temp=26.0, hum=60, co2=1000, tvoc=300, pm25=35, pm10=50), now=100.0)
    assert view['online'] is True
    assert view['overall'] == {'level': 'ok', 'label': '良好'}
    assert view['worst_level'] == 'ok'
    assert view['spotlight'] == {'key': 'air', 'label': '空气', 'feeling': '清新', 'sub': 'CO₂/TVOC 正常', 'level': 'ok'}
    assert view['headline'] == '室内舒适 · 空气清新'
    assert view['advice'] == '温湿度和空气质量都很适宜'
    assert view['issues'] == []
    assert view['metrics']['temperature']['display'] == '26.0'
    assert view['metrics']['pm25']['feeling'] == '优'
    assert view['metrics']['pm10']['feeling'] == '优'

    # Upper ok boundaries for pm25=60 (良) and pm10=120 (良), lower temp/hum ok
    v2 = mon.update_from_payload(_payload(temp=18.1, hum=41, co2=800, tvoc=200, pm25=60, pm10=120), now=105.0)
    assert v2['overall']['level'] == 'ok'
    assert v2['metrics']['pm25']['feeling'] == '良'
    assert v2['metrics']['pm10']['feeling'] == '良'

    # Temperature cold & humidity dry thresholds
    v3 = mon.update_from_payload(_payload(temp=18.0, hum=35), now=110.0)
    assert v3['metrics']['temperature']['level'] == 'warn'
    assert v3['metrics']['temperature']['feeling'] == '偏冷'
    assert v3['metrics']['humidity']['level'] == 'bad'
    assert v3['metrics']['humidity']['feeling'] == '过干'
    assert v3['worst_level'] == 'bad'


def test_daikin_screenshot_case_229_70_454_528():
    mon = air.AirMonitor()
    view = mon.update_from_payload(_payload(temp=22.9, hum=70, co2=454, tvoc=528, pm25=18, pm10=32), now=200.0)
    assert view['overall'] == {'level': 'warn', 'label': '一般'}
    assert view['worst_level'] == 'warn'
    assert view['spotlight'] == {
        'key': 'tvoc', 'label': 'TVOC', 'feeling': '建议通风', 'sub': '528 ppb', 'level': 'warn',
    }
    assert view['headline'] == '湿度偏湿 · TVOC建议通风'
    assert view['advice'] == '湿度偏高且TVOC偏高，建议开窗通风或除湿'


def test_high_temp_co2_pm25_and_priority():
    mon = air.AirMonitor()

    # Temperature too hot (>28.0)
    v_temp = mon.update_from_payload(_payload(temp=29.2), now=300.0)
    assert v_temp['metrics']['temperature']['level'] == 'bad'
    assert v_temp['metrics']['temperature']['feeling'] == '过热'
    assert v_temp['overall'] == {'level': 'ok', 'label': '良好'}
    assert v_temp['spotlight']['level'] == 'ok'
    assert v_temp['worst_level'] == 'bad'
    assert v_temp['headline'] == '温度过热'
    assert v_temp['advice'] == '温度过高，建议开空调降温'

    # CO2 bad (>1500) takes spotlight priority over TVOC warn/bad and PM2.5 warn
    v_co2 = mon.update_from_payload(_payload(co2=1620, tvoc=650, pm25=120), now=305.0)
    assert v_co2['overall'] == {'level': 'bad', 'label': '较差'}
    assert v_co2['spotlight']['key'] == 'co2'
    assert v_co2['spotlight']['feeling'] == '闷热缺氧'
    assert v_co2['spotlight']['sub'] == '1620 ppm'

    # PM2.5 severe (>150)
    v_pm = mon.update_from_payload(_payload(pm25=165, pm10=260), now=310.0)
    assert v_pm['metrics']['pm25']['level'] == 'bad'
    assert v_pm['metrics']['pm25']['feeling'] == '重度污染'
    assert v_pm['metrics']['pm10']['level'] == 'bad'
    assert '关窗开净化器' in v_pm['advice']


def test_invalid_values_age_and_co2_warmup():
    mon = air.AirMonitor()
    data = {
        'co2_warmup_seconds_remaining': 95,
        'sensors': {
            'temperature': {'valid': True, 'value': True, 'age_ms': 100},          # bool rejected
            'humidity': {'valid': True, 'value': float('nan'), 'age_ms': 100},    # NaN rejected
            'co2': {'valid': False, 'value': 500, 'age_ms': 100},                 # warming up
            'tvoc': {'valid': True, 'value': 200, 'age_ms': 20000},               # stale age_ms >= 20000
            'pm25': {'valid': True, 'value': math.inf, 'age_ms': 100},            # Inf rejected
            'pm10': {'valid': True, 'value': 45, 'age_ms': 19999},                # valid
        },
    }
    view = mon.update_from_payload(data, now=400.0)
    assert view['metrics']['temperature']['valid'] is False
    assert view['metrics']['humidity']['valid'] is False
    assert view['metrics']['co2']['valid'] is False
    assert view['metrics']['co2']['warmup_seconds'] == 95
    assert view['metrics']['tvoc']['valid'] is False
    assert view['metrics']['pm25']['valid'] is False
    assert view['metrics']['pm10']['valid'] is True
    assert view['overall'] == {'level': 'ok', 'label': '良好'}


@pytest.mark.asyncio
async def test_fetch_once_success_and_offline_thresholds():
    clock = [1000.0]
    mode = {'kind': 'ok'}

    async def handle_cmd(request):
        body = await request.json()
        assert body['action'] == 'status.get'
        assert body['request_id']
        if mode['kind'] == 'ok':
            return aiohttp_web.json_response({
                'request_id': body['request_id'],
                'code': 'accepted',
                'data': _payload(temp=24.5, hum=55, co2=600, tvoc=180, pm25=20, pm10=30),
            })
        return aiohttp_web.Response(status=500, text='err')

    app_http = aiohttp_web.Application()
    app_http.router.add_post('/api/v1/command', handle_cmd)

    async with TestServer(app_http) as srv, TestClient(srv) as cli:
        mon = air.AirMonitor({'host': f'127.0.0.1:{srv.port}'}, now_fn=lambda: clock[0])
        assert await mon.fetch_once(session=cli.session) is True
        assert mon.online is True
        assert mon.metrics['temperature']['value'] == 24.5

        # 1-2 quick failures within 30s stay online
        mode['kind'] = 'err'
        clock[0] += 5.0
        assert await mon.fetch_once(session=cli.session) is False
        assert mon.online is True and mon.failures == 1
        clock[0] += 5.0
        assert await mon.fetch_once(session=cli.session) is False
        assert mon.online is True and mon.failures == 2

        # 3rd consecutive failure marks offline
        clock[0] += 5.0
        assert await mon.fetch_once(session=cli.session) is False
        assert mon.online is False
        assert mon.view()['headline'] == '空气检测仪未连接'

        # Recover, then single failure >= 30s after last success marks offline immediately
        mode['kind'] = 'ok'
        clock[0] += 5.0
        assert await mon.fetch_once(session=cli.session) is True
        assert mon.online is True

        mode['kind'] = 'err'
        clock[0] += 30.0
        assert await mon.fetch_once(session=cli.session) is False
        assert mon.online is False


# ---- 2. Proactive alert state machine ----

def test_alert_state_machine_dwell_cooldowns_upgrade_and_hysteresis():
    mon = air.AirMonitor()

    # t=0: CO2=1300 (warn >1200) -> dwell starts, <60s does NOT trigger
    mon.update_from_payload(_payload(co2=1300), now=0.0)
    assert mon.evaluate_alert(now=0.0) is None
    mon.update_from_payload(_payload(co2=1300), now=59.0)
    assert mon.evaluate_alert(now=59.0) is None

    # t=60: dwell == 60s -> triggers warn alert
    mon.update_from_payload(_payload(co2=1300), now=60.0)
    a1 = mon.evaluate_alert(now=60.0)
    assert a1 is not None
    assert a1['keys'] == ['co2_high']
    assert a1['level'] == 'warn'
    assert 'dad' in mon.build_spoken_alert(a1, 'dad') or '提醒' in a1['spoken_dad']
    assert '小螃蟹' in a1['spoken_crab']

    # t=120..300: TVOC=500 (warn >450) dwells >= 60s, blocked by 10-min global cooldown
    mon.update_from_payload(_payload(co2=1300, tvoc=500), now=120.0)
    assert mon.evaluate_alert(now=120.0) is None
    mon.update_from_payload(_payload(co2=1300, tvoc=500), now=300.0)
    assert mon.evaluate_alert(now=300.0) is None

    # t=660 (10 min after t=60): TVOC triggers now; CO2 still in 45-min per-item cooldown
    mon.update_from_payload(_payload(co2=1300, tvoc=500), now=660.0)
    a2 = mon.evaluate_alert(now=660.0)
    assert a2 is not None
    assert a2['keys'] == ['tvoc_high']
    assert a2['level'] == 'warn'

    # t=1300 (10+ min after t=660, < 45 min after t=60): CO2 escalates warn -> bad (>1500)
    mon.update_from_payload(_payload(co2=1600, tvoc=500), now=1300.0)
    assert mon.evaluate_alert(now=1300.0) is None   # bad dwell starts
    mon.update_from_payload(_payload(co2=1600, tvoc=500), now=1360.0)
    a3 = mon.evaluate_alert(now=1360.0)
    assert a3 is not None
    assert a3['keys'] == ['co2_high']
    assert a3['level'] == 'bad'

    # Hysteresis: CO2 drops to 1100 (in deadband >1000, <=1200) -> NOT recovered
    mon.update_from_payload(_payload(co2=1100, tvoc=250), now=2000.0)
    assert mon.evaluate_alert(now=2000.0) is None
    # Rises back to 1350 before 45m cooldown (2060 - 1360 = 700s < 2700s) -> blocked
    mon.update_from_payload(_payload(co2=1350, tvoc=250), now=2060.0)
    assert mon.evaluate_alert(now=2060.0) is None
    mon.update_from_payload(_payload(co2=1350, tvoc=250), now=2130.0)
    assert mon.evaluate_alert(now=2130.0) is None

    # Drops to 950 (<= 1000 recover threshold) -> resets CO2 cooldown!
    mon.update_from_payload(_payload(co2=950, tvoc=250), now=2200.0)
    assert mon.evaluate_alert(now=2200.0) is None

    # Rises to 1350 at t=2210, dwells 60s to t=2270 (still < 45m since t=1360, but > 10m global) -> triggers!
    mon.update_from_payload(_payload(co2=1350, tvoc=250), now=2210.0)
    assert mon.evaluate_alert(now=2210.0) is None
    mon.update_from_payload(_payload(co2=1350, tvoc=250), now=2270.0)
    a4 = mon.evaluate_alert(now=2270.0)
    assert a4 is not None
    assert a4['keys'] == ['co2_high']


def test_spoken_report_roles():
    mon = air.AirMonitor()
    assert '没有连上' in mon.build_spoken_report('dad')
    assert '小螃蟹' in mon.build_spoken_report('crab')

    mon.update_from_payload(_payload(temp=22.9, hum=70, co2=454, tvoc=528), now=100.0)
    dad_rep = mon.build_spoken_report('dad')
    crab_rep = mon.build_spoken_report('crab')
    assert '22.9度' in dad_rep and '70' in dad_rep
    assert crab_rep.startswith('小螃蟹')


# ---- 3. Hub ContextDataProvider contract ----

def test_context_payload_online_and_offline():
    mon = air.AirMonitor()
    off = mon.context_payload()
    assert off['code'] == 0
    assert off['data'] == {'室内空气传感器': '当前暂时离线，请勿编造室内空气读数'}

    mon.update_from_payload(_payload(temp=22.9, hum=70, co2=None, tvoc=528, pm25=18, pm10=32, warmup=42), now=100.0)
    on = mon.context_payload()
    assert on['code'] == 0
    expected_keys = {'室内空气总评', '室内温度', '室内湿度', '室内二氧化碳', '室内TVOC', '室内PM2.5与PM10', '室内环境互动指引'}
    assert set(on['data']) == expected_keys
    assert '22.9°C' in on['data']['室内温度']
    assert '预热中' in on['data']['室内二氧化碳'] and '42' in on['data']['室内二氧化碳']


# ---- 4. MCP tool integration ----

def test_mcp_air_tool_removed_in_favor_of_hub_ha():
    async def _run():
        assert await mcp.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'}) is None
        init = await mcp.handle({'jsonrpc': '2.0', 'id': 9, 'method': 'initialize'})
        assert init['result']['serverInfo']['name'] == 'thinksmart-client'
        listed = await mcp.handle({'jsonrpc': '2.0', 'id': 0, 'method': 'tools/list'})
        tools = listed['result']['tools']
        names = {t['name'] for t in tools}
        assert 'self.air.get_status' not in names
        assert len(tools) == 14

        async def _del(i):
            return {'id': i, 'type': 'alarm', 'when': '07:00', 'in': '1h'}

        async def _snooze(m):
            return [{'id': 1, 'type': 'alarm', 'when': '07:10', 'in': f'{m}m'}]

        client = types.SimpleNamespace(
            speaker=types.SimpleNamespace(view=lambda: {'role': 'dad', 'label': '爸爸'}),
            alarm_view=lambda: {'items': [{'id': 1, 'kind': 'alarm', 'type': 'alarm', 'when': '07:00'}], 'missed': [], 'synced': True},
            delete_alarm=_del,
            snooze_alarm=_snooze,
        )
        ok = await mcp.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'self.speaker.get', 'arguments': {}}}, client=client)
        assert ok['result']['isError'] is False
        assert await mcp.handle({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'self.alarm.list', 'arguments': {}}}, client=client)
        assert await mcp.handle({'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call', 'params': {'name': 'self.alarm.cancel', 'arguments': {'id': 1}}}, client=client)
        assert await mcp.handle({'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call', 'params': {'name': 'self.alarm.snooze', 'arguments': {'minutes': 5}}}, client=client)
        reply = await mcp.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'self.air.get_status', 'arguments': {}}}, client=client)
        assert 'Unknown tool' in reply['error']['message']
        unimpl = await mcp.handle({'jsonrpc': '2.0', 'id': 6, 'method': 'other/method'})
        assert 'Method not implemented' in unimpl['error']['message']
        assert mcp._alarm_args({'kind': 'alarm', 'time': '07:00', 'repeat': 'daily'})['repeat']['type'] == 'daily'

    asyncio.run(_run())


# ---- 5. Web routes & Client integration ----

@pytest.mark.asyncio
async def test_web_routes_and_client_alert_delivery(monkeypatch):
    with _client_imports() as (_app, web, make_client):
        c = make_client()
        c.air.update_from_payload(_payload(temp=22.9, hum=70, co2=454, tvoc=528), now=100.0)
        saved = {}
        monkeypatch.setattr(config, 'save', lambda **kv: saved.update(kv))

        wav = _wav_bytes(0.05)

        async def fake_speech(text, speaker=None):
            return wav
        c._speech = fake_speech

        # Verify snapshot includes air
        assert c.snapshot()['air']['headline'] == '湿度偏湿 · TVOC建议通风'

        # Verify _deliver_air_alert pushes SSE and speaks when proactive_voice=True & idle
        q = asyncio.Queue()
        c.events.queues.add(q)
        alert = {
            'keys': ['co2_high'], 'level': 'warn', 'headline': 'CO₂偏闷',
            'advice': '二氧化碳偏高，建议开窗通风',
            'spoken_dad': '提醒一下，二氧化碳偏高。', 'spoken_crab': '小螃蟹，二氧化碳高啦。',
        }
        await c._deliver_air_alert(alert)
        ev, payload = q.get_nowait()
        assert ev == 'air_alert' and payload['keys'] == ['co2_high']
        assert c.audio.player.buffered() > 0

        # Web routes
        http_app = web.make_app(c)
        async with TestClient(TestServer(http_app)) as cli:
            r_air = await cli.get('/api/air')
            assert r_air.status == 200
            assert (await r_air.json())['headline'] == '湿度偏湿 · TVOC建议通风'

            r_ctx = await cli.get('/api/air/context')
            assert r_ctx.status == 200
            assert (await r_ctx.json())['code'] == 0

            r_set = await cli.post('/api/air/settings', json={'proactive_voice': False, 'host': '192.168.1.99'})
            assert r_set.status == 200
            d_set = await r_set.json()
            assert d_set['ok'] is True
            assert d_set['air']['proactive_voice'] is False
            assert d_set['air']['host'] == '192.168.1.99'
            assert saved['air_sensor']['host'] == '192.168.1.99'

            r_bad = await cli.post('/api/air/settings', json={'host': '   '})
            assert r_bad.status == 400

            c.audio.player.trim(0)
            c.air.update_from_payload(_payload(temp=23.5, hum=50, co2=500, tvoc=100), now=200.0)
            r_spk = await cli.post('/api/air/speak')
            assert r_spk.status == 200
            assert (await r_spk.json()) == {'ok': True, 'spoken': True}


@pytest.mark.asyncio
async def test_config_defaults_and_alert_guards():
    assert config.DEFAULTS['air_sensor'] == {
        'enabled': True,
        'host': '192.168.1.50',
        'poll_seconds': 5,
        'proactive_voice': True,
    }

    with _client_imports() as (_app, _web, make_client):
        c = make_client()
        played = []
        c.play = lambda name: played.append(name)

        async def no_wav(_text, speaker=None):
            return None
        c._speech = no_wav

        q = asyncio.Queue()
        c.events.queues.add(q)
        alert = {
            'keys': ['pm25_high'], 'level': 'bad', 'headline': 'PM2.5重度污染',
            'advice': 'PM2.5超标，请关窗开净化器',
            'spoken_dad': '提醒一下', 'spoken_crab': '小螃蟹注意啦',
        }

        # Sleeping suppresses voice, still publishes air_alert SSE
        c.sleeping = True
        await c._deliver_air_alert(alert)
        ev, _ = q.get_nowait()
        assert ev == 'air_alert'
        assert played == []

        # Awake + idle + wav=None falls back to light chime 'report'
        c.sleeping = False
        await c._deliver_air_alert(alert)
        assert played == ['report']

        # Busy state prevents manual speak_air_now
        c.state = 'speaking'
        assert await c.speak_air_now() is False

