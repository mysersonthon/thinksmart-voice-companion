"""The page the kiosk shows (127.0.0.1 only): static files, an event stream and button actions."""
import asyncio
import json
import logging
import time
from functools import partial
from pathlib import Path

from aiohttp import web

from . import __version__, update
from .app import ROOT, Client, local_ip

log = logging.getLogger(__name__)
WEB = ROOT / 'web'
# changes on every restart (every deploy restarts the client): the page reloads itself when it
# reconnects to a different run, so the kiosk never keeps running an old app.js
BUILD = str(int(time.time()))

_BACKLIGHT_PATHS = (
    Path('/sys/class/backlight/backlight/brightness'),
    Path('/sys/class/backlight/backlight/actual_brightness'),
)


def _read_pi_shell_defaults():
    from . import config as _cfg
    raw = (_cfg.load().get('pi_shell') or {}) if hasattr(_cfg, 'load') else {}
    if not isinstance(raw, dict):
        return {}
    return {k: str(v).strip() for k, v in raw.items() if k in ('laptop', 'desktop') and str(v or '').strip()}


async def _index(_request):
    # the second design (orb with a face) is the UI since 2026-10-31; /v1 keeps the first one
    defaults = _read_pi_shell_defaults()
    html = (WEB / 'v2' / 'index.html').read_text(encoding='utf-8')
    if defaults:
        import json as _json
        payload = _json.dumps(defaults, ensure_ascii=False).replace('<', '\\u003c')
        inject = f'<script>window.__PI_SHELL_DEFAULTS__={payload};</script>'
        html = html.replace('</head>', inject + '</head>', 1)
    return web.Response(text=html, content_type='text/html', headers={'Cache-Control': 'no-cache'})


async def _index_v1(_request):
    return web.FileResponse(WEB / 'index.html', headers={'Cache-Control': 'no-cache'})


async def _events(client: Client, request):
    resp = web.StreamResponse(headers={'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache'})
    await resp.prepare(request)
    q = asyncio.Queue()
    client.events.queues.add(q)
    try:
        q.put_nowait(('snapshot', {**client.snapshot(), 'build': BUILD, 'version': __version__, 'update': update.read()}))
        while True:
            try:
                event, data = await asyncio.wait_for(q.get(), timeout=15)
                await resp.write(f'event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n'.encode())
            except TimeoutError:
                await resp.write(b': keepalive\n\n')
    except (ConnectionResetError, asyncio.CancelledError):
        pass
    finally:
        client.events.queues.discard(q)
    return resp


async def _action(coro_fn, _request):
    asyncio.create_task(coro_fn())
    return web.json_response({'ok': True})


async def _text(client: Client, request):
    body = await request.json()
    asyncio.create_task(client.say(body.get('text', '')))
    return web.json_response({'ok': True})


async def _gemini_chat(client: Client, request):
    try:
        body = await request.json()
    except (ValueError, TypeError):
        return web.json_response({'ok': False, 'error': '请求体不是合法 JSON'}, status=400)
    if not isinstance(body, dict):
        return web.json_response({'ok': False, 'error': '请求体必须是 JSON 对象'}, status=400)
    messages = body.get('messages')
    if not isinstance(messages, list) or not messages:
        return web.json_response({'ok': False, 'error': 'messages 不能为空'}, status=400)
    try:
        status, data = await client.gemini_chat(messages, body.get('model'))
    except TimeoutError:
        return web.json_response({'ok': False, 'error': '等待网页 Gemini 回复超时'}, status=504)
    except Exception as e:
        log.warning('gemini chat proxy failed: %s', e)
        return web.json_response({'ok': False, 'error': '连接网页 Gemini 网关失败'}, status=502)
    return web.json_response(data, status=status)


async def _gemini_speak(client: Client, request):
    try:
        body = await request.json()
    except (ValueError, TypeError):
        return web.json_response({'ok': False, 'error': '请求体不是合法 JSON'}, status=400)
    if not isinstance(body, dict):
        return web.json_response({'ok': False, 'error': '请求体必须是 JSON 对象'}, status=400)
    text = str(body.get('text') or '').strip()
    if not text:
        return web.json_response({'ok': False, 'error': '朗读文本不能为空'}, status=400)
    res = await client.gemini_speak(text)
    return web.json_response(res, status=200 if res.get('ok') else 400)


async def _gemini_speak_stop(client: Client, request):
    reason = 'user'
    try:
        body = await request.json()
        if isinstance(body, dict) and body.get('reason'):
            reason = str(body.get('reason'))[:40]
    except (ValueError, TypeError):
        pass
    return web.json_response(await client.gemini_speak_stop(reason=reason))


async def _gemini_speak_status(client: Client, _request):
    return web.json_response(client.gemini_speak_status())


async def _model(client: Client, request):
    body = await request.json()
    return web.json_response(await client.set_model(body.get('kind'), body.get('vendor'), body.get('entry')))


async def _sleep_setting(client: Client, request):
    body = await request.json()
    try:
        value = await client.set_sleep(**{k: body.get(k) for k in ('enabled', 'start', 'end')})
    except ValueError as e:
        return web.json_response({'ok': False, 'error': str(e)}, status=400)
    return web.json_response({'ok': True, 'sleep': value})


async def _brightness(client: Client, request):
    body = await request.json()
    try:
        value = await client.set_brightness(body.get('level'))
    except (TypeError, ValueError) as e:
        return web.json_response({'ok': False, 'error': str(e)}, status=400)
    return web.json_response({'ok': True, 'brightness': value})


async def _screen_off(client: Client, request):
    body = await request.json()
    try:
        value = await client.set_screen_off(**{k: body.get(k) for k in ('enabled', 'minutes')})
    except ValueError as e:
        return web.json_response({'ok': False, 'error': str(e)}, status=400)
    return web.json_response({'ok': True, 'screen_off': value})


async def _volume(client: Client, request):
    body = await request.json()
    try:
        value = await client.set_volume(body.get('volume'))
    except (TypeError, ValueError) as e:
        return web.json_response({'ok': False, 'error': str(e)}, status=400)
    return web.json_response({'ok': True, 'volume': value})


async def _alarm_volume(client: Client, request):
    body = await request.json()
    try:
        value = await client.set_alarm_volume(body.get('volume'))
    except (TypeError, ValueError) as e:
        return web.json_response({'ok': False, 'error': str(e)}, status=400)
    return web.json_response({'ok': True, 'volume': value})


async def _alarm_tone(client: Client, request):
    body = await request.json()
    try:
        if body.get('stop'):
            await client._stop_preview()      # the settings closed while a tone was being tried
        elif body.get('preview'):
            await client.preview_tone(body.get('tone'))
        else:
            client.set_alarm_tone(body.get('tone'))
    except ValueError as e:
        return web.json_response({'ok': False, 'error': str(e)}, status=400)
    return web.json_response({'ok': True})


async def _alarm_delete(client: Client, request):
    body = await request.json()
    try:
        item = await client.delete_alarm(int(body.get('id')))
    except (TypeError, ValueError):
        return web.json_response({'ok': False, 'error': 'id must be a number'}, status=400)
    return web.json_response({'ok': bool(item), **({} if item else {'error': '这一条已经没有了'})})


async def _alarm_snooze(client: Client, _request):
    found = await client.snooze_alarm()
    return web.json_response({'ok': bool(found), **({} if found else {'error': '没有刚响过的闹钟'})})


async def _alarm_stop(client: Client, _request):
    return web.json_response({'ok': await client.stop_alarm()})


async def _pet_sfx(client: Client, request):
    body = await request.json()
    played = client.play_pet_sfx(str(body.get('kind') or ''))
    return web.json_response({'ok': True, 'played': played})


async def _speaker_select(client: Client, request):
    body = await request.json()
    try:
        view = await client.select_speaker(str(body.get('role') or ''), source='manual')
    except ValueError as e:
        return web.json_response({'ok': False, 'error': str(e)}, status=400)
    return web.json_response({'ok': True, 'speaker': view})


async def _speaker_enroll_start(client: Client, request):
    body = await request.json()
    try:
        view = client.start_speaker_enroll(str(body.get('role') or ''))
    except (ValueError, RuntimeError) as e:
        return web.json_response({'ok': False, 'error': str(e)}, status=400)
    return web.json_response({'ok': True, 'speaker': view})


async def _speaker_enroll_cancel(client: Client, _request):
    client.cancel_speaker_enroll()
    return web.json_response({'ok': True, 'speaker': client.speaker.view()})


async def _speaker_delete(client: Client, request):
    body = await request.json()
    try:
        existed = client.delete_speaker_voiceprint(str(body.get('role') or ''))
    except ValueError as e:
        return web.json_response({'ok': False, 'error': str(e)}, status=400)
    return web.json_response({'ok': True, 'deleted': existed, 'speaker': client.speaker.view()})


async def _speaker_settings(client: Client, request):
    body = await request.json()
    if 'auto_greet' in body:
        client.set_speaker_auto_greet(bool(body['auto_greet']))
    return web.json_response({'ok': True, 'speaker': client.speaker.view()})


async def _dictation_status(client: Client, _request):
    return web.json_response({'ok': True, 'dictation': client.dictation_view()})


async def _dictation_mode(client: Client, request):
    body = await request.json()
    if 'enabled' not in body:
        return web.json_response({'ok': False, 'error': 'enabled is required'}, status=400)
    try:
        view = await client.set_dictation_mode(bool(body['enabled']))
    except PermissionError as e:
        return web.json_response({'ok': False, 'error': str(e)}, status=403)
    except ValueError as e:
        return web.json_response({'ok': False, 'error': str(e)}, status=400)
    return web.json_response({'ok': True, 'dictation': view})


async def _dictation_start(client: Client, _request):
    try:
        res = await client.start_dictation()
    except PermissionError as e:
        return web.json_response({'ok': False, 'error': str(e)}, status=403)
    return web.json_response(res, status=200 if res.get('ok') else 400)


async def _dictation_send(client: Client, _request):
    res = await client.send_dictation()
    return web.json_response(res, status=200 if res.get('ok') else 400)


async def _dictation_cancel(client: Client, _request):
    return web.json_response(await client.cancel_dictation(reason='user_cancel'))


async def _air_status(client: Client, _request):
    return web.json_response(client.air.view())


async def _air_context(client: Client, _request):
    return web.json_response(client.air.context_payload())


async def _air_settings(client: Client, request):
    body = await request.json()
    try:
        view = client.set_air_settings(
            proactive_voice=bool(body['proactive_voice']) if 'proactive_voice' in body else None,
            host=body.get('host') if 'host' in body else None,
        )
    except ValueError as e:
        return web.json_response({'ok': False, 'error': str(e)}, status=400)
    return web.json_response({'ok': True, 'air': view})


async def _air_speak(client: Client, _request):
    spoken = await client.speak_air_now()
    return web.json_response({'ok': True, 'spoken': bool(spoken)})


async def _alarm_missed_clear(client: Client, _request):
    client.clear_missed()
    return web.json_response({'ok': True})


async def _clear_history(client: Client, request):
    body = await request.json()
    return web.json_response(await client.clear_history(bool(body.get('memory_only'))))


async def _bluetooth(client: Client, request):
    body = await request.json()
    args = {k: body[k] for k in ('enabled', 'window', 'remove', 'disconnect') if k in body}
    ok = await client.bluetooth(**args)
    return web.json_response({'ok': bool(ok), **({} if ok else {'error': '蓝牙没有响应'})})


async def _health(client: Client, _request):
    return web.json_response({'version': __version__, **client.health()})


async def _power_off(client: Client, _request):
    return web.json_response(await client.power_off())


async def _pi_shell_defaults(client: Client, _request):
    return web.json_response(_read_pi_shell_defaults())


async def _ui_mode(client: Client, request):
    body = await request.json()
    mode = str((body or {}).get('mode') or '').strip().lower()
    if mode not in ('daily', 'gemini', 'agy'):
        return web.json_response({'ok': False, 'error': '不支持的模式'}, status=400)
    client.ui_mode = mode
    if mode != 'gemini':
        coord = client.__dict__.get('_gemini_tts')
        if coord is not None and coord.is_speaking():
            await coord.stop(reason='mode_switch')
    return web.json_response({'ok': True, 'mode': mode})


async def _network(_request):
    return web.json_response({'ip': local_ip()})


async def _update_check(_request):
    return web.json_response({'ok': update.request('check')})


async def _update_install(client: Client, request):
    if client.state != 'idle':
        return web.json_response({'ok': False, 'error': '对话结束后再更新'}, status=409)
    body = await request.json()
    return web.json_response({'ok': update.request('install', str(body.get('version') or ''), str(body.get('system') or ''))})


def _read_screen_blanked():
    for p in _BACKLIGHT_PATHS:
        try:
            return int(p.read_text().strip()) <= 100
        except (OSError, ValueError):
            continue
    return None


async def _watch_screen(client: Client):
    cur = _read_screen_blanked()
    if cur is None:
        return
    client.screen_blanked = cur
    while True:
        await asyncio.sleep(0.25)
        nxt = _read_screen_blanked()
        if nxt is not None and nxt != client.screen_blanked:
            client.screen_blanked = nxt
            client.events.publish('screen', {'off': nxt})


async def _revalidate(request, response):
    # the kiosk keeps a disk cache; without this it goes on running the old app.js/css after
    # an update (heuristic freshness from Last-Modified). no-cache = check the ETag every load.
    if request.path.startswith('/static/'):
        response.headers['Cache-Control'] = 'no-cache'


async def _music_control(client: Client, request):
    try:
        body = await request.json()
    except (ValueError, TypeError):
        return web.json_response({'ok': False, 'error': '请求体不是合法 JSON'}, status=400)
    action = str((body or {}).get('action') or '').strip().lower()
    try:
        result = await client.music_control(action)
    except ValueError as e:
        return web.json_response({'ok': False, 'error': str(e)}, status=400)
    return web.json_response(result)


def make_app(client: Client):
    """Build local aiohttp kiosk web application with separated route handlers."""
    app = web.Application()
    watchers = []

    async def watch_updates(_app):
        watchers.append(asyncio.create_task(update.watch(client.events.publish)))
        watchers.append(asyncio.create_task(_watch_screen(client)))

    app.on_startup.append(watch_updates)
    app.router.add_get('/', _index)
    app.router.add_get('/v2', _index)
    app.router.add_get('/v1', _index_v1)
    app.router.add_get('/events', partial(_events, client))

    for path, coro_fn in (
        ('/api/wake', lambda: client.wake('button')),
        ('/api/end', client.end),
        ('/api/abort', client.abort),
        ('/api/ptt/start', client.ptt_start),
        ('/api/ptt/stop', client.ptt_stop),
        ('/api/reports/play', client.play_reports),
    ):
        app.router.add_post(path, partial(_action, coro_fn))

    for method, path, handler in (
        ('POST', '/api/model', _model), ('POST', '/api/text', _text),
        ('POST', '/api/gemini/chat', _gemini_chat),
        ('POST', '/api/gemini/speak', _gemini_speak),
        ('POST', '/api/gemini/speak/stop', _gemini_speak_stop),
        ('GET', '/api/gemini/speak/status', _gemini_speak_status),
        ('POST', '/api/sleep', _sleep_setting), ('POST', '/api/brightness', _brightness),
        ('POST', '/api/screen-off', _screen_off), ('POST', '/api/volume', _volume),
        ('POST', '/api/alarm-volume', _alarm_volume), ('POST', '/api/alarm-tone', _alarm_tone),
        ('POST', '/api/alarms/delete', _alarm_delete), ('POST', '/api/alarms/snooze', _alarm_snooze),
        ('POST', '/api/alarms/stop', _alarm_stop), ('POST', '/api/pet/sfx', _pet_sfx),
        ('POST', '/api/speaker/select', _speaker_select), ('POST', '/api/speaker/enroll/start', _speaker_enroll_start),
        ('POST', '/api/speaker/enroll/cancel', _speaker_enroll_cancel),
        ('POST', '/api/speaker/delete', _speaker_delete), ('POST', '/api/speaker/settings', _speaker_settings),
        ('GET', '/api/dictation', _dictation_status), ('POST', '/api/dictation/mode', _dictation_mode),
        ('POST', '/api/dictation/start', _dictation_start), ('POST', '/api/dictation/send', _dictation_send),
        ('POST', '/api/dictation/cancel', _dictation_cancel), ('GET', '/api/air', _air_status),
        ('GET', '/api/air/context', _air_context), ('POST', '/api/air/settings', _air_settings),
        ('POST', '/api/air/speak', _air_speak), ('POST', '/api/alarms/missed/clear', _alarm_missed_clear),
        ('POST', '/api/history/clear', _clear_history), ('POST', '/api/bluetooth', _bluetooth),
        ('GET', '/api/health', _health), ('POST', '/api/power-off', _power_off),
        ('GET', '/api/pi-shell/defaults', _pi_shell_defaults),
        ('POST', '/api/ui-mode', _ui_mode),
        ('POST', '/api/music/control', _music_control),
        ('POST', '/api/update/install', _update_install),
    ):
        app.router.add_route(method, path, partial(handler, client))

    app.router.add_get('/api/network', _network)
    app.router.add_post('/api/update/check', _update_check)
    app.router.add_static('/static/', WEB)
    app.on_response_prepare.append(_revalidate)
    return app
