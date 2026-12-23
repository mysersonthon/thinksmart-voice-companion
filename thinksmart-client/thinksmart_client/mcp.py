"""Device tools the hub's models may call (MCP over the xiaozhi channel): speaker volume, sleep hours,
screen brightness, countdowns / alarms / reminders and their volume.

For alarms the model passes what the user meant (a duration, or a clock time with a date, a repeat
rule, what it is about); the device works out the time point and answers with it for the model to
repeat (alarms.py)."""
import asyncio
import json
import logging
import re

log = logging.getLogger(__name__)

TOOLS = [
    {
        'name': 'self.audio_speaker.set_volume',
        'description': '设置设备扬声器的音量。用户说「声音大一点」「音量调到 50」这类话时调用；'
                       '相对调整时先用 get_volume 读当前音量。',
        'inputSchema': {'type': 'object',
                        'properties': {'volume': {'type': 'integer', 'minimum': 0, 'maximum': 100}},
                        'required': ['volume']},
    },
    {
        'name': 'self.audio_speaker.get_volume',
        'description': '读取设备扬声器当前的音量（0-100）。',
        'inputSchema': {'type': 'object', 'properties': {}},
    },
    {
        'name': 'self.sleep_mode.set',
        'description': '设置设备的睡眠时段：时段内后台任务做完的汇报不主动念，只在屏幕上提示，'
                       '等用户点一下或唤醒再念；屏幕调暗；唤醒和对话照常，音量不变。'
                       '用户说「晚上十点到早上七点别念了」时 enabled=true, start="22:00", end="07:00"；'
                       '说「关掉睡眠模式」时 enabled=false。时间用 24 小时制 HH:MM，可以跨午夜；只改开关时不用传时间。',
        'inputSchema': {'type': 'object',
                        'properties': {'enabled': {'type': 'boolean'},
                                       'start': {'type': 'string', 'description': '开始时间 HH:MM'},
                                       'end': {'type': 'string', 'description': '结束时间 HH:MM'}},
                        'required': ['enabled']},
    },
    {
        'name': 'self.sleep_mode.get',
        'description': '读取睡眠时段的设置，以及现在是否在睡眠时段内。',
        'inputSchema': {'type': 'object', 'properties': {}},
    },
    {
        'name': 'self.screen.set_brightness',
        'description': '调节设备屏幕亮度，两个参数只传一个。亮度 0-100：0 是最暗（仍看得清），100 最亮。'
                       '「屏幕亮一点」change=20，「暗一点」change=-20（「再亮一点」同样传 change，不用先读）；'
                       '「调到最亮」brightness=100，「调到最暗」brightness=0，「亮度调到 60」brightness=60。'
                       '设备没有自动亮度。调过之后一直保持；睡眠时段屏幕会自动调暗，时段内调的亮度用到这次时段结束。',
        'inputSchema': {'type': 'object',
                        'properties': {'brightness': {'type': 'integer', 'minimum': 0, 'maximum': 100},
                                       'change': {'type': 'integer', 'minimum': -100, 'maximum': 100,
                                                  'description': '在当前亮度上加减'}}},
    },
    {
        'name': 'self.screen.get_brightness',
        'description': '读取屏幕亮度：level 当前亮度 0-100，dimmed 是否因睡眠时段调暗。',
        'inputSchema': {'type': 'object', 'properties': {}},
    },
    {
        'name': 'self.alarm.create',
        'description': '新建倒计时、闹钟或提醒，设备到点响铃。只传用户的意思，具体几点由设备算好返回，'
                       '你照返回的 when（和 repeat）跟用户复述一遍，例如「好的，明天早上 7 点叫你」。\n'
                       'kind：「倒计时 5 分钟」「计时 3 分钟」是 timer；「明早 7 点叫我」「定个 6 点半的闹钟」是 alarm；'
                       '「10 分钟后提醒我晾衣服」「下午 3 点提醒我开会」是 reminder（到点念 say）。\n'
                       '时间二选一：多久以后传 hours/minutes/seconds（「一个半小时后」hours=1, minutes=30）；'
                       '某个钟点传 time（24 小时制 HH:MM，「早上 7 点」07:00、「晚上 7 点」19:00），'
                       '是哪天用 days_from_today（今天 0、明天 1、后天 2）或 date（YYYY-MM-DD），都不传就是最近的那个钟点。'
                       '用户没说早上还是晚上、又猜不出时先问清楚。\n'
                       '循环用 repeat：daily 每天；workdays 工作日（只按周一到周五算，不管法定节假日和调休）；'
                       'weekly 每周几，配 weekdays（1 是周一……7 是周日，可多选）；monthly 每月几号，配 month_day'
                       '（这个月没有这一天时在当月最后一天响）。循环的必须传 time，不传日期。\n'
                       'label 是屏幕上显示的简短内容（「晾衣服」「开会」），没说就不传；'
                       'say 是提醒到点念的一句话（「该晾衣服了」），只用于 reminder，不传就念「提醒你，<label>」。',
        'inputSchema': {'type': 'object',
                        'properties': {'kind': {'type': 'string', 'enum': ['timer', 'alarm', 'reminder']},
                                       'hours': {'type': 'number'}, 'minutes': {'type': 'number'},
                                       'seconds': {'type': 'number'},
                                       'time': {'type': 'string', 'description': 'HH:MM，24 小时制'},
                                       'days_from_today': {'type': 'integer', 'minimum': 0},
                                       'date': {'type': 'string', 'description': 'YYYY-MM-DD'},
                                       'repeat': {'type': 'string', 'enum': ['daily', 'workdays', 'weekly', 'monthly']},
                                       'weekdays': {'type': 'array', 'items': {'type': 'integer', 'minimum': 1, 'maximum': 7}},
                                       'month_day': {'type': 'integer', 'minimum': 1, 'maximum': 31},
                                       'label': {'type': 'string'}, 'say': {'type': 'string'}},
                        'required': ['kind']},
    },
    {
        'name': 'self.alarm.list',
        'description': '列出设备上还没响的倒计时、闹钟和提醒（「我有哪些闹钟」「明天几点叫我」），'
                       '每条有 id、type、when（下次响的时间）、in（还有多久）、repeat、label；还有最近错过的条数。'
                       '取消某一条前先用它找到 id。',
        'inputSchema': {'type': 'object',
                        'properties': {'kind': {'type': 'string', 'enum': ['timer', 'alarm', 'reminder'],
                                                'description': '只看这一种，不传就全部'}}},
    },
    {
        'name': 'self.alarm.cancel',
        'description': '取消倒计时、闹钟或提醒：传 id（先用 self.alarm.list 找到）；用户明确说「全部取消」时传 all=true，'
                       '可以配 kind 只取消这一种。用户说的那条不确定是哪个时先问清楚，不要猜。正在响的也能取消。',
        'inputSchema': {'type': 'object',
                        'properties': {'id': {'type': 'integer'}, 'all': {'type': 'boolean'},
                                       'kind': {'type': 'string', 'enum': ['timer', 'alarm', 'reminder']}}},
    },
    {
        'name': 'self.alarm.snooze',
        'description': '再睡一会儿：用户叫停刚响的闹钟后说「再睡 10 分钟」「过 5 分钟再叫我」时调用，'
                       '让正在响或 15 分钟内响过的那一条过 minutes 分钟（默认 10）再响一次，内容和循环都不变。'
                       '返回 success=false 表示没有这样的一条，这时问用户要不要设一个几分钟后的闹钟。',
        'inputSchema': {'type': 'object',
                        'properties': {'minutes': {'type': 'integer', 'minimum': 1, 'maximum': 60}}},
    },
    {
        'name': 'self.alarm.set_volume',
        'description': '设置闹钟音量（倒计时、闹钟、提醒响铃的音量，和平时的设备音量分开），两个参数只传一个：'
                       '「闹钟声音大一点」change=10，「闹钟音量调到 80」volume=80。平时说话的音量用 self.audio_speaker.set_volume。',
        'inputSchema': {'type': 'object',
                        'properties': {'volume': {'type': 'integer', 'minimum': 0, 'maximum': 100},
                                       'change': {'type': 'integer', 'minimum': -100, 'maximum': 100}}},
    },
    {
        'name': 'self.alarm.get_volume',
        'description': '读取闹钟音量（0-100）。',
        'inputSchema': {'type': 'object', 'properties': {}},
    },
    {
        'name': 'self.speaker.switch',
        'description': '切换小麦当前陪伴的家人模式（爸爸模式 或 小螃蟹/宝宝模式）。'
                       '只要用户说「切换模式」「换个模式」「切换为宝宝模式」「切到小螃蟹模式」「我是小螃蟹」「我是爸爸」「切回爸爸模式」「给宝宝玩」等，必须调用此工具（不要调用 change_role）。'
                       '如果用户只说「切换模式」没说切到哪个，先调用 self.speaker.get 看当前模式再切换为另一种。'
                       'dad=爸爸模式（清澈冷蓝形象，温和靠谱称呼爸爸）；crab=小螃蟹/宝宝模式（柔粉紫形象，甜美配音和哄娃语气称呼小螃蟹）。',
        'inputSchema': {'type': 'object',
                        'properties': {'role': {'type': 'string', 'enum': ['dad', 'crab']}},
                        'required': ['role']},
    },
    {
        'name': 'self.speaker.get',
        'description': '读取当前小麦正在陪伴的模式（dad=爸爸模式，crab=小螃蟹/宝宝模式）。',
        'inputSchema': {'type': 'object', 'properties': {}},
    },
    {
        'name': 'self.camera.take_photo',
        'description': '用设备前置摄像头拍照并识别画面内容。用户说「帮我看看这是什么」「看看我手里拿的什么」'
                       '「拍张照看看」「现在前面有什么」这类需要看图的问题时调用。',
        'inputSchema': {'type': 'object',
                        'properties': {'question': {'type': 'string', 'description': '想针对照片问的问题'}},
                        'required': ['question']},
    },
    {
        'name': 'self.ui.switch_mode',
        'description': '切换平板屏幕显示的界面模式。daily=日常会话（小麦语音主页），'
                       'gemini=网页 Gemini 对话页，agy=反重力工作台。',
        'inputSchema': {'type': 'object',
                        'properties': {'mode': {'type': 'string', 'enum': ['daily', 'gemini', 'agy']}},
                        'required': ['mode']},
    },
]

ALARM_WHEN = ('hours', 'minutes', 'seconds', 'time', 'date', 'days_from_today')


def _alarm_args(args):
    """self.alarm.create's arguments as Client.create_alarm takes them."""
    rule = args.get('repeat')
    repeat = rule and {'type': rule, 'days': args.get('weekdays'), 'day': args.get('month_day')}
    return {'kind': args.get('kind'), 'label': args.get('label') or '', 'say': args.get('say') or '',
            'repeat': repeat, **{k: args[k] for k in ALARM_WHEN if args.get(k) is not None}}


def _brief(view):
    return {k: view[k] for k in ('id', 'type', 'label', 'when', 'in', 'repeat') if view.get(k) not in (None, '')}


async def _wpctl(*args):
    p = await asyncio.create_subprocess_exec('wpctl', *args, stdout=asyncio.subprocess.PIPE,
                                             stderr=asyncio.subprocess.DEVNULL)
    out, _ = await p.communicate()
    return out.decode()


async def get_volume():
    m = re.search(r'([\d.]+)', await _wpctl('get-volume', '@DEFAULT_AUDIO_SINK@'))
    return round(float(m.group(1)) * 100) if m else None


async def set_volume(volume):
    await _wpctl('set-volume', '@DEFAULT_AUDIO_SINK@', f'{max(0, min(100, int(volume))) / 100:.2f}')


def _dumps(value):
    return json.dumps(value, ensure_ascii=False)


async def _tool_alarm_cancel(client, args):
    if args.get('all'):
        ids = [i['id'] for i in client.alarm_view()['items'] if not args.get('kind') or i['kind'] == args['kind']]
    elif args.get('id') is not None:
        ids = [int(args['id'])]
    else:
        raise ValueError('要传 id，或者 all=true')
    gone = [_brief(v) for v in [await client.delete_alarm(i) for i in ids] if v]
    if gone or args.get('all'):
        return _dumps({'success': True, 'cancelled': gone})
    return _dumps({'success': False, 'reason': f"没有 id 为 {args['id']} 的，先用 self.alarm.list 查"})


async def _tool_alarm_snooze(client, args):
    minutes = int(args.get('minutes') or 10)
    found = await client.snooze_alarm(minutes)
    if found:
        return _dumps({'success': True, 'minutes': minutes, 'snoozed': [_brief(v) for v in found]})
    return _dumps({'success': False, 'reason': '现在没有正在响、也没有 15 分钟内响过的闹钟',
                   'suggest': f'问用户要不要设一个 {minutes} 分钟后的闹钟（self.alarm.create）'})


async def _tool_alarm_list(client, args):
    view = client.alarm_view()
    items = [_brief(i) for i in view['items'] if not args.get('kind') or i['kind'] == args['kind']]
    extra = {} if view['synced'] else {'note': '设备时间还没同步，闹钟暂停中'}
    return _dumps({'items': items, 'missed_recently': len(view['missed']), **extra})


async def _tool_set_volume(client, args):
    return json.dumps({'success': True, 'volume': await client.set_volume(args['volume'], 'voice')})


async def _tool_get_volume(client, _args):
    return json.dumps({'volume': await client.device_volume()})


async def _tool_sleep_set(client, args):
    sleep = await client.set_sleep(enabled=args.get('enabled'), start=args.get('start'), end=args.get('end'))
    return _dumps({'success': True, 'sleep': sleep})


async def _tool_sleep_get(client, _args):
    return _dumps({**client.sleep, 'active': client.sleeping})


async def _tool_brightness_set(client, args):
    return json.dumps({'success': True, **await client.set_brightness(level=args.get('brightness'), change=args.get('change'))})


async def _tool_brightness_get(client, _args):
    return json.dumps(client.brightness())


async def _tool_alarm_create(client, args):
    return _dumps({'success': True, **_brief(await client.create_alarm(**_alarm_args(args)))})


async def _tool_alarm_set_volume(client, args):
    vol = await client.set_alarm_volume(volume=args.get('volume'), change=args.get('change'))
    return json.dumps({'success': True, 'volume': vol})


async def _tool_alarm_get_volume(client, _args):
    return json.dumps({'volume': client.alarm_volume})


async def _tool_speaker_switch(client, args):
    view = await client.select_speaker(str(args.get('role') or ''), source='mcp')
    return _dumps({'success': True, 'role': view['role'], 'label': view['label']})


async def _tool_speaker_get(client, _args):
    view = client.speaker.view()
    return _dumps({'role': view['role'], 'label': view['label']})


async def _tool_camera_take_photo(client, args):
    question = str(args.get('question') or '').strip() or '请描述你看到的内容'
    vision = getattr(client, 'vision_config', None) or {}
    res = await client.camera.take_photo(
        question,
        vision_url=vision.get('url') or '',
        token=vision.get('token') or '',
    )
    return _dumps(res)


async def _tool_ui_switch_mode(client, args):
    res = await client.switch_mode(str(args.get('mode') or ''))
    return _dumps({'success': True, **res})


_TOOL_HANDLERS = {
    'self.audio_speaker.set_volume': _tool_set_volume,
    'self.audio_speaker.get_volume': _tool_get_volume,
    'self.sleep_mode.set': _tool_sleep_set,
    'self.sleep_mode.get': _tool_sleep_get,
    'self.screen.set_brightness': _tool_brightness_set,
    'self.screen.get_brightness': _tool_brightness_get,
    'self.alarm.create': _tool_alarm_create,
    'self.alarm.list': _tool_alarm_list,
    'self.alarm.cancel': _tool_alarm_cancel,
    'self.alarm.snooze': _tool_alarm_snooze,
    'self.alarm.set_volume': _tool_alarm_set_volume,
    'self.alarm.get_volume': _tool_alarm_get_volume,
    'self.speaker.switch': _tool_speaker_switch,
    'self.speaker.get': _tool_speaker_get,
    'self.camera.take_photo': _tool_camera_take_photo,
    'self.ui.switch_mode': _tool_ui_switch_mode,
}


async def _dispatch_tool_call(name, args, client):
    handler = _TOOL_HANDLERS.get(name) if client else None
    if handler is None:
        return None
    try:
        return {'content': [{'type': 'text', 'text': await handler(client, args)}], 'isError': False}
    except Exception as e:
        log.exception('tool %s failed', name)
        return {'content': [{'type': 'text', 'text': str(e)}], 'isError': True}


async def handle(payload, client=None):
    """One JSON-RPC request from the hub; returns the reply payload (None for notifications)."""
    method, req_id, params = payload.get('method'), payload.get('id'), payload.get('params') or {}
    if req_id is None:
        return None

    if method == 'initialize':
        vision = (params.get('capabilities') or {}).get('vision')
        if client is not None and isinstance(vision, dict):
            setter = getattr(client, 'set_vision_config', None)
            if callable(setter):
                setter(vision.get('url') or '', vision.get('token') or '')
        return {'jsonrpc': '2.0', 'id': req_id, 'result': {
            'protocolVersion': '2024-11-05', 'capabilities': {'tools': {}},
            'serverInfo': {'name': 'thinksmart-client', 'version': '0.1.0'},
        }}
    if method == 'tools/list':
        return {'jsonrpc': '2.0', 'id': req_id, 'result': {'tools': TOOLS}}
    if method == 'tools/call':
        name = params.get('name')
        res = await _dispatch_tool_call(name, params.get('arguments') or {}, client)
        if res is not None:
            return {'jsonrpc': '2.0', 'id': req_id, 'result': res}
        return {'jsonrpc': '2.0', 'id': req_id, 'error': {'code': -32601, 'message': f'Unknown tool: {name}'}}
    return {'jsonrpc': '2.0', 'id': req_id, 'error': {'code': -32601, 'message': f'Method not implemented: {method}'}}
