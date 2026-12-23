"""Daikin air quality monitor polling, evaluation, proactive voice alerts, and Hub context provider."""
from __future__ import annotations

import logging
import math
import time
import uuid

import aiohttp

log = logging.getLogger(__name__)

DEFAULT_CFG = {
    'enabled': True,
    'host': '192.168.1.50',
    'poll_seconds': 5,
    'proactive_voice': True,
}

FETCH_TIMEOUT = 4.0
OFFLINE_FAILURES = 3
OFFLINE_SECONDS = 30.0
SENSOR_MAX_AGE_MS = 20000

ALERT_DWELL_SECONDS = 60.0
ALERT_ITEM_COOLDOWN = 45 * 60.0
ALERT_GLOBAL_COOLDOWN = 10 * 60.0

METRIC_ORDER = ('temperature', 'humidity', 'co2', 'tvoc', 'pm25', 'pm10')
POLLUTANT_KEYS = ('co2', 'tvoc', 'pm25', 'pm10')
LEVEL_RANK = {'offline': -1, 'ok': 0, 'warn': 1, 'bad': 2}

SHORT_LABELS = {
    'temperature': '温度',
    'humidity': '湿度',
    'co2': 'CO₂',
    'tvoc': 'TVOC',
    'pm25': 'PM2.5',
    'pm10': 'PM10',
}

# Threshold tables: (upper_bound_inclusive_or_None, level, feeling, advice, alert_key)
METRIC_SPECS = {
    'temperature': {
        'label': '温度',
        'unit': '°C',
        'decimals': 1,
        'range': (0.0, 40.0),
        'thresholds': (
            (18.0, 'warn', '偏冷', '温度偏冷，注意保暖或关窗', 'temp_low'),
            (26.0, 'ok', '舒适', '', None),
            (28.0, 'warn', '偏热', '温度偏热，适当通风或降温', 'temp_high'),
            (None, 'bad', '过热', '温度过高，建议开空调降温', 'temp_high'),
        ),
    },
    'humidity': {
        'label': '湿度',
        'unit': '%',
        'decimals': 0,
        'range': (0.0, 100.0),
        'thresholds': (
            (35.0, 'bad', '过干', '空气过干，建议开加湿器', 'hum_low'),
            (40.0, 'warn', '偏干', '湿度偏干，注意补水加湿', 'hum_low'),
            (60.0, 'ok', '舒适', '', None),
            (70.0, 'warn', '偏湿', '湿度偏高，建议开窗或除湿', 'hum_high'),
            (None, 'bad', '潮湿', '湿度过高，建议开启除湿', 'hum_high'),
        ),
    },
    'co2': {
        'label': '二氧化碳',
        'unit': 'ppm',
        'decimals': 0,
        'range': (0.0, 2500.0),
        'thresholds': (
            (1000.0, 'ok', '清新', '', None),
            (1500.0, 'warn', '偏闷', '二氧化碳偏高，建议开窗通风', 'co2_high'),
            (None, 'bad', '闷热缺氧', '二氧化碳过高，请尽快开窗通风', 'co2_high'),
        ),
    },
    'tvoc': {
        'label': 'TVOC',
        'unit': 'ppb',
        'decimals': 0,
        'range': (0.0, 1000.0),
        'thresholds': (
            (300.0, 'ok', '清新', '', None),
            (600.0, 'warn', '建议通风', 'TVOC偏高，建议开窗通风', 'tvoc_high'),
            (None, 'bad', '异味明显', 'TVOC过高，请开窗或开净化器', 'tvoc_high'),
        ),
    },
    'pm25': {
        'label': 'PM2.5',
        'unit': 'µg/m³',
        'decimals': 0,
        'range': (0.0, 250.0),
        'thresholds': (
            (35.0, 'ok', '优', '', None),
            (60.0, 'ok', '良', '', None),
            (115.0, 'warn', '轻度污染', 'PM2.5偏高，建议开净化器', 'pm25_high'),
            (150.0, 'warn', '中度污染', 'PM2.5较高，请开净化器', 'pm25_high'),
            (None, 'bad', '重度污染', 'PM2.5超标，请关窗开净化器', 'pm25_high'),
        ),
    },
    'pm10': {
        'label': 'PM10',
        'unit': 'µg/m³',
        'decimals': 0,
        'range': (0.0, 420.0),
        'thresholds': (
            (50.0, 'ok', '优', '', None),
            (120.0, 'ok', '良', '', None),
            (250.0, 'warn', '轻度污染', '灰尘偏多，建议净化', 'pm10_high'),
            (None, 'bad', '重度污染', '灰尘严重，请开净化器', 'pm10_high'),
        ),
    },
}

# Proactive voice alert rules: metric key, direction ('high'/'low'), warn/bad thresholds, hysteresis recovery
ALERT_RULES = {
    'temp_high': {'metric': 'temperature', 'op': '>', 'bad': 28.0, 'warn': 26.5, 'recover': 25.5,
                  'issue_warn': '温度偏热', 'issue_bad': '温度过热',
                  'cause_warn': '温度偏热', 'cause_bad': '温度过高'},
    'temp_low': {'metric': 'temperature', 'op': '<', 'bad': None, 'warn': 16.5, 'recover': 18.5,
                 'issue_warn': '温度偏冷', 'issue_bad': '温度偏冷',
                 'cause_warn': '温度偏冷', 'cause_bad': '温度偏冷'},
    'hum_high': {'metric': 'humidity', 'op': '>', 'bad': 75.0, 'warn': 68.0, 'recover': 62.0,
                 'issue_warn': '湿度偏湿', 'issue_bad': '湿度潮湿',
                 'cause_warn': '湿度偏高', 'cause_bad': '湿度过高'},
    'hum_low': {'metric': 'humidity', 'op': '<', 'bad': None, 'warn': 35.0, 'recover': 42.0,
                'issue_warn': '湿度偏干', 'issue_bad': '湿度过干',
                'cause_warn': '湿度偏干', 'cause_bad': '空气过干'},
    'co2_high': {'metric': 'co2', 'op': '>', 'bad': 1500.0, 'warn': 1200.0, 'recover': 1000.0,
                 'issue_warn': 'CO₂偏闷', 'issue_bad': 'CO₂过高',
                 'cause_warn': '二氧化碳偏高', 'cause_bad': '二氧化碳过高'},
    'tvoc_high': {'metric': 'tvoc', 'op': '>', 'bad': 650.0, 'warn': 450.0, 'recover': 320.0,
                  'issue_warn': 'TVOC建议通风', 'issue_bad': 'TVOC异味明显',
                  'cause_warn': 'TVOC偏高', 'cause_bad': 'TVOC过高'},
    'pm25_high': {'metric': 'pm25', 'op': '>', 'bad': 150.0, 'warn': 115.0, 'recover': 75.0,
                  'issue_warn': 'PM2.5偏高', 'issue_bad': 'PM2.5超标',
                  'cause_warn': 'PM2.5偏高', 'cause_bad': 'PM2.5超标'},
}

CAUSE_NAMES = {
    'temperature': {'warn': {'temp_low': '温度偏冷', 'temp_high': '温度偏热'}, 'bad': {'temp_high': '温度过高'}},
    'humidity': {'warn': {'hum_low': '湿度偏干', 'hum_high': '湿度偏高'}, 'bad': {'hum_low': '空气过干', 'hum_high': '湿度过高'}},
    'co2': {'warn': {'co2_high': '二氧化碳偏高'}, 'bad': {'co2_high': '二氧化碳过高'}},
    'tvoc': {'warn': {'tvoc_high': 'TVOC偏高'}, 'bad': {'tvoc_high': 'TVOC过高'}},
    'pm25': {'warn': {'pm25_high': 'PM2.5偏高'}, 'bad': {'pm25_high': 'PM2.5超标'}},
    'pm10': {'warn': {'pm10_high': '灰尘偏多'}, 'bad': {'pm10_high': '灰尘严重'}},
}

OVERALL_LABELS = {'ok': '良好', 'warn': '一般', 'bad': '较差', 'offline': '暂无数据'}


def _is_valid_number(val) -> bool:
    """Return True if val is a finite int/float and not a bool."""
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _format_value(val: float, decimals: int) -> str:
    """Format a metric value with fixed precision."""
    if decimals <= 0:
        return str(int(round(val)))
    return f'{val:.{decimals}f}'


def _evaluate_metric(key: str, entry, warmup_seconds: int = 0) -> dict:
    """Evaluate a single sensor entry against its threshold specification."""
    spec = METRIC_SPECS[key]
    vmin, vmax = spec['range']
    age_ms = entry.get('age_ms') if isinstance(entry, dict) else None
    age_ok = age_ms is None or (_is_valid_number(age_ms) and age_ms < SENSOR_MAX_AGE_MS)
    valid = isinstance(entry, dict) and entry.get('valid') is True and _is_valid_number(entry.get('value')) and age_ok

    if not valid:
        is_warmup = key == 'co2' and warmup_seconds > 0
        return {
            'key': key,
            'label': spec['label'],
            'value': None,
            'display': '预热中' if is_warmup else '--',
            'unit': spec['unit'],
            'level': 'offline',
            'feeling': f'预热中 {warmup_seconds}s' if is_warmup else '暂无数据',
            'advice': '',
            'ratio': 0.0,
            'valid': False,
            'warmup_seconds': warmup_seconds if is_warmup else 0,
            'alert_key': None,
        }

    raw = float(entry['value'])
    ratio = round(max(0.0, min(1.0, (raw - vmin) / (vmax - vmin))), 4)
    level, feeling, advice, alert_key = 'ok', '舒适', '', None
    for bound, lvl, feel, adv, akey in spec['thresholds']:
        if bound is None or raw <= bound:
            level, feeling, advice, alert_key = lvl, feel, adv, akey
            break

    stored_val = round(raw, spec['decimals']) if spec['decimals'] > 0 else int(round(raw))
    return {
        'key': key,
        'label': spec['label'],
        'value': stored_val,
        'display': _format_value(raw, spec['decimals']),
        'unit': spec['unit'],
        'level': level,
        'feeling': feeling,
        'advice': advice,
        'ratio': ratio,
        'valid': True,
        'warmup_seconds': 0,
        'alert_key': alert_key,
    }


def _offline_metrics() -> dict[str, dict]:
    """Build empty invalid metric entries for all six metrics."""
    return {k: _evaluate_metric(k, None, 0) for k in METRIC_ORDER}


def _collect_causes(abnormal: list[dict]) -> str:
    """Build concise Chinese cause summary from sorted abnormal metrics."""
    causes = []
    for item in abnormal:
        cause = CAUSE_NAMES.get(item['key'], {}).get(item['level'], {}).get(item['alert_key'])
        if cause and cause not in causes:
            causes.append(cause)
    if len(causes) <= 2:
        return '且'.join(causes)
    return f"{'、'.join(causes[:2])}且{causes[2]}"


def _collect_actions(by_akey: dict[str, str]) -> list[str]:
    """Derive deduplicated action phrases from abnormal alert keys."""
    actions: list[str] = []
    has_co2_tvoc = 'co2_high' in by_akey or 'tvoc_high' in by_akey
    has_hum_high = 'hum_high' in by_akey

    if by_akey.get('pm25_high') == 'bad':
        actions.append('开启净化器并适度短时通风' if has_co2_tvoc else '关窗开净化器')
    else:
        if has_hum_high and has_co2_tvoc:
            actions.append('开窗通风或除湿')
        elif has_co2_tvoc:
            actions.append('开窗或开净化器' if by_akey.get('tvoc_high') == 'bad' else '开窗通风')
        elif has_hum_high:
            actions.append('开启除湿' if by_akey['hum_high'] == 'bad' else '开窗或除湿')

        if ('pm25_high' in by_akey or 'pm10_high' in by_akey) and '开窗或开净化器' not in actions:
            actions.append('开净化器')

    if by_akey.get('temp_high') == 'bad':
        actions.append('开空调降温')
    elif 'temp_high' in by_akey and not any('通风' in a or '开窗' in a for a in actions):
        actions.append('适当通风或降温')
    elif 'temp_low' in by_akey:
        actions.append('注意保暖' if any('开窗' in a or '通风' in a for a in actions) else '注意保暖或关窗')

    if 'hum_low' in by_akey:
        actions.append('开加湿器' if by_akey['hum_low'] == 'bad' else '注意补水加湿')
    return actions


def _combine_advice(abnormal: list[dict]) -> str:
    """Merge advice across multiple abnormal metrics without duplicating window/purifier actions."""
    if not abnormal:
        return '温湿度和空气质量都很适宜'
    if len(abnormal) == 1:
        return abnormal[0]['advice']

    cause_text = _collect_causes(abnormal)
    by_akey = {item['alert_key']: item['level'] for item in abnormal}
    actions = _collect_actions(by_akey)
    action_text = '并'.join(actions[:2]) if actions else abnormal[0]['advice']
    if not action_text.startswith(('注意', '适当', '建议')):
        return f'{cause_text}，建议{action_text}'
    return f'{cause_text}，{action_text}'


def _rule_state(rule: dict, val: float) -> tuple[str | None, bool]:
    """Return (level_if_triggered, recovered_bool) for an alert rule."""
    if rule['op'] == '>':
        if rule['bad'] is not None and val > rule['bad']:
            return 'bad', False
        if val > rule['warn']:
            return 'warn', False
        return None, val <= rule['recover']
    if rule['bad'] is not None and val < rule['bad']:
        return 'bad', False
    if val < rule['warn']:
        return 'warn', False
    return None, val >= rule['recover']


class AirMonitor:
    """Single source of truth for Daikin air sensor polling, evaluation, alerts, and Hub context."""

    def __init__(self, cfg=None, now_fn=time.time):
        merged = {**DEFAULT_CFG, **(cfg or {})}
        self.enabled = bool(merged['enabled'])
        self.host = str(merged['host'] or DEFAULT_CFG['host']).strip()
        poll = merged.get('poll_seconds', DEFAULT_CFG['poll_seconds'])
        self.poll_seconds = max(1.0, float(poll)) if _is_valid_number(poll) else float(DEFAULT_CFG['poll_seconds'])
        self.proactive_voice = bool(merged['proactive_voice'])
        self._now = now_fn

        self.online = False
        self.failures = 0
        self.last_ok_at: float | None = None
        self.updated_at: float | None = None

        self.metrics = _offline_metrics()
        self.overall = {'level': 'offline', 'label': '暂无数据'}
        self.worst_level = 'offline'
        self.spotlight = {'key': 'air', 'label': '空气', 'feeling': '暂无数据', 'sub': '等待读数', 'level': 'offline'}
        self.headline = '空气检测仪未连接'
        self.advice = '请检查空气检测仪电源或网络连接'
        self.issues: list[str] = []

        self._rule_states: dict[str, dict] = {}
        self._last_global_alert_at: float | None = None
        self._active_alert: dict | None = None

    def to_config(self) -> dict:
        """Return persistable air_sensor configuration dictionary."""
        return {
            'enabled': self.enabled,
            'host': self.host,
            'poll_seconds': int(self.poll_seconds) if self.poll_seconds.is_integer() else self.poll_seconds,
            'proactive_voice': self.proactive_voice,
        }

    def configure(self, proactive_voice=None, host=None, enabled=None, poll_seconds=None) -> dict:
        """Update air monitor runtime settings and validate host."""
        if host is not None:
            cleaned = str(host).strip()
            if not cleaned:
                raise ValueError('空气检测仪地址不能为空')
            if cleaned != self.host:
                self.host = cleaned
                self.failures = 0
                self.last_ok_at = None
                self._mark_offline()
        if proactive_voice is not None:
            self.proactive_voice = bool(proactive_voice)
        if enabled is not None:
            self.enabled = bool(enabled)
            if not self.enabled:
                self._mark_offline()
        if poll_seconds is not None:
            if not _is_valid_number(poll_seconds) or float(poll_seconds) < 1:
                raise ValueError('轮询间隔必须大于等于 1 秒')
            self.poll_seconds = float(poll_seconds)
        return self.to_config()

    def _command_url(self) -> str:
        if self.host.startswith(('http://', 'https://')):
            return f"{self.host.rstrip('/')}/api/v1/command"
        return f'http://{self.host}/api/v1/command'

    def _mark_offline(self) -> None:
        self.online = False
        self.metrics = _offline_metrics()
        self.overall = {'level': 'offline', 'label': '暂无数据'}
        self.worst_level = 'offline'
        self.spotlight = {'key': 'air', 'label': '空气', 'feeling': '暂无数据', 'sub': '等待读数', 'level': 'offline'}
        self.headline = '空气检测仪未连接'
        self.advice = '请检查空气检测仪电源或网络连接'
        self.issues = []
        self._active_alert = None
        for st in self._rule_states.values():
            st['since'] = None
            st['bad_since'] = None

    def _record_failure(self, now: float) -> None:
        self.failures += 1
        if (
            self.failures >= OFFLINE_FAILURES
            or self.last_ok_at is None
            or (now - self.last_ok_at) >= OFFLINE_SECONDS
        ):
            self._mark_offline()

    async def fetch_once(self, session=None) -> bool:
        """Poll the Daikin air quality monitor once over HTTP."""
        if not self.enabled or not self.host:
            return False
        now = float(self._now())
        body = {'request_id': uuid.uuid4().hex, 'action': 'status.get', 'params': {}}
        timeout = aiohttp.ClientTimeout(total=FETCH_TIMEOUT)
        try:
            if session is not None:
                async with session.post(self._command_url(), json=body, timeout=timeout) as resp:
                    ok = await self._consume_response(resp, now)
            else:
                async with aiohttp.ClientSession(timeout=timeout) as own_session:
                    async with own_session.post(self._command_url(), json=body, timeout=timeout) as resp:
                        ok = await self._consume_response(resp, now)
        except Exception as exc:
            log.debug('air fetch failed (%s): %s', self.host, exc)
            self._record_failure(now)
            return False
        if not ok:
            self._record_failure(now)
        return ok

    async def _consume_response(self, resp, now: float) -> bool:
        if getattr(resp, 'status', 200) != 200:
            return False
        payload = await resp.json(content_type=None)
        if not isinstance(payload, dict) or payload.get('code') not in ('ok', 'accepted'):
            return False
        data = payload.get('data')
        if not isinstance(data, dict) or not isinstance(data.get('sensors'), dict):
            return False
        self.update_from_payload(data, now=now)
        return True

    def update_from_payload(self, data: dict, now: float | None = None) -> dict:
        """Parse and evaluate sensor payload from Daikin status.get response."""
        ts = float(self._now()) if now is None else float(now)
        sensors = data.get('sensors') if isinstance(data, dict) and isinstance(data.get('sensors'), dict) else {}
        raw_warmup = data.get('co2_warmup_seconds_remaining', 0) if isinstance(data, dict) else 0
        warmup = int(round(float(raw_warmup))) if _is_valid_number(raw_warmup) and raw_warmup > 0 else 0

        self.online = True
        self.failures = 0
        self.last_ok_at = ts
        self.updated_at = ts

        self.metrics = {
            k: _evaluate_metric(k, sensors.get(k), warmup if k == 'co2' else 0)
            for k in METRIC_ORDER
        }
        self._recompute_summary()
        return self.view()

    def _recompute_summary(self) -> None:
        valid_items = [self.metrics[k] for k in METRIC_ORDER if self.metrics[k]['valid']]
        valid_pollutants = [self.metrics[k] for k in POLLUTANT_KEYS if self.metrics[k]['valid']]

        if not valid_pollutants:
            self.overall = {'level': 'offline', 'label': OVERALL_LABELS['offline']}
            self.spotlight = {'key': 'air', 'label': '空气', 'feeling': '暂无数据', 'sub': '等待读数', 'level': 'offline'}
        else:
            worst_pol = max(valid_pollutants, key=lambda m: LEVEL_RANK[m['level']])
            lvl = worst_pol['level']
            self.overall = {'level': lvl, 'label': OVERALL_LABELS[lvl]}
            abnormal_pol = [m for m in valid_pollutants if m['level'] in ('warn', 'bad')]
            if not abnormal_pol:
                self.spotlight = {'key': 'air', 'label': '空气', 'feeling': '清新',
                                  'sub': 'CO₂/TVOC 正常', 'level': 'ok'}
            else:
                # bad > warn, then priority co2 > tvoc > pm25 > pm10
                top = max(abnormal_pol, key=lambda m: (LEVEL_RANK[m['level']], -POLLUTANT_KEYS.index(m['key'])))
                self.spotlight = {
                    'key': top['key'],
                    'label': SHORT_LABELS[top['key']],
                    'feeling': top['feeling'],
                    'sub': f"{top['display']} {top['unit']}",
                    'level': top['level'],
                }

        if not valid_items:
            self.worst_level = 'offline'
            self.issues = []
            self.headline = '等待传感器读数'
            self.advice = '传感器正在采集数据，请稍候'
            return

        self.worst_level = max((m['level'] for m in valid_items), key=lambda lv: LEVEL_RANK[lv])
        abnormal = [m for m in valid_items if m['level'] in ('warn', 'bad')]
        abnormal.sort(key=lambda m: (-LEVEL_RANK[m['level']], METRIC_ORDER.index(m['key'])))

        self.issues = [f"{SHORT_LABELS[m['key']]}{m['feeling']}" for m in abnormal]
        if self.issues:
            self.headline = ' · '.join(self.issues[:3])
            self.advice = _combine_advice(abnormal)
        else:
            self.headline = '室内舒适 · 空气清新'
            self.advice = '温湿度和空气质量都很适宜'

    def _eval_rule(self, akey: str, rule: dict, ts: float) -> str | None:
        """Update dwell/recovery state for one rule; return triggered level or None."""
        st = self._rule_states.setdefault(akey, {
            'since': None, 'bad_since': None, 'last_alert_at': None, 'last_level': None,
        })
        metric = self.metrics[rule['metric']]
        if not metric['valid']:
            st['since'] = st['bad_since'] = None
            return None

        level, recovered = _rule_state(rule, float(metric['value']))
        if recovered:
            st['since'] = st['bad_since'] = st['last_alert_at'] = st['last_level'] = None
            return None
        if level is None:
            st['since'] = st['bad_since'] = None
            return None

        st['since'] = ts if st['since'] is None else st['since']
        st['bad_since'] = (ts if st['bad_since'] is None else st['bad_since']) if level == 'bad' else None
        if (ts - st['since']) < ALERT_DWELL_SECONDS:
            return None

        last_at = st['last_alert_at']
        upgraded = (
            st['last_level'] == 'warn'
            and level == 'bad'
            and st['bad_since'] is not None
            and (ts - st['bad_since']) >= ALERT_DWELL_SECONDS
        )
        if last_at is None or (ts - last_at) >= ALERT_ITEM_COOLDOWN or upgraded:
            return level
        return None

    def _build_alert(self, eligible: list[tuple[str, str]], ts: float) -> dict:
        """Record cooldown timestamps and construct alert payload with dad/crab speeches."""
        eligible.sort(key=lambda item: (-LEVEL_RANK[item[1]], list(ALERT_RULES).index(item[0])))
        keys = [k for k, _ in eligible]
        top_level = 'bad' if any(lv == 'bad' for _, lv in eligible) else 'warn'

        for akey, lv in eligible:
            st = self._rule_states[akey]
            st['last_alert_at'] = ts
            st['last_level'] = lv
        self._last_global_alert_at = ts

        headline = ' · '.join(ALERT_RULES[k][f'issue_{lv}'] for k, lv in eligible[:3])
        seen_metrics: set[str] = set()
        triggered_metrics = []
        for k, _ in eligible:
            mkey = ALERT_RULES[k]['metric']
            if mkey not in seen_metrics:
                seen_metrics.add(mkey)
                triggered_metrics.append(self.metrics[mkey])
        advice = _combine_advice(triggered_metrics)
        spoken_body = '，'.join(ALERT_RULES[k][f'cause_{lv}'] for k, lv in eligible[:2])
        self._active_alert = {'keys': keys, 'level': top_level, 'headline': headline, 'advice': advice}
        return {
            **self._active_alert,
            'spoken_dad': f'提醒一下，现在室内{spoken_body}。{advice}。',
            'spoken_crab': f'小螃蟹注意啦，现在屋里{spoken_body}，{advice}哦。',
        }

    def evaluate_alert(self, now: float | None = None) -> dict | None:
        """Run the dwell + hysteresis + cooldown state machine for proactive voice alerts."""
        ts = float(self._now()) if now is None else float(now)
        if not self.online:
            self._active_alert = None
            return None

        eligible = [
            (akey, lv)
            for akey, rule in ALERT_RULES.items()
            if (lv := self._eval_rule(akey, rule, ts)) is not None
        ]
        if self._active_alert and not any(
            self._rule_states.get(k, {}).get('last_alert_at') is not None
            for k in self._active_alert['keys']
        ):
            self._active_alert = None

        if not eligible:
            return None
        if self._last_global_alert_at is not None and (ts - self._last_global_alert_at) < ALERT_GLOBAL_COOLDOWN:
            return None
        return self._build_alert(eligible, ts)

    def build_spoken_alert(self, alert: dict, role: str = 'dad') -> str:
        """Select role-appropriate spoken alert text."""
        if role == 'crab':
            return alert.get('spoken_crab') or f"小螃蟹注意啦，{alert.get('headline', '')}，{alert.get('advice', '')}哦。"
        return alert.get('spoken_dad') or f"提醒一下，{alert.get('headline', '')}。{alert.get('advice', '')}。"

    def build_spoken_report(self, role: str = 'dad') -> str:
        """Build a concise, role-personalized spoken summary of the current air quality."""
        if not self.online:
            if role == 'crab':
                return '小螃蟹，空气检测仪现在没有连上哦，等它连好小麦再告诉你。'
            return '大金空气检测仪现在没有连上，暂时读不到室内空气数据。'

        valid_items = [self.metrics[k] for k in METRIC_ORDER if self.metrics[k]['valid']]
        if not valid_items:
            if role == 'crab':
                return '小螃蟹，空气检测仪还在准备读数哦，稍等一下下。'
            return '空气检测仪刚连上，还在等待传感器读数。'

        parts = []
        t = self.metrics['temperature']
        h = self.metrics['humidity']
        if t['valid']:
            parts.append(f"温度{t['display']}度")
        if h['valid']:
            parts.append(f"湿度百分之{h['display']}")
        if self.overall['level'] != 'offline':
            parts.append(f"空气质量{self.overall['label']}")
        if self.issues:
            parts.append(self.advice)
        else:
            parts.append('温湿度和空气都很适宜')
        if not self.metrics['co2']['valid'] and self.metrics['co2']['warmup_seconds'] > 0:
            parts.append('二氧化碳传感器还在预热中')

        summary = '，'.join(parts)
        if role == 'crab':
            return f'小螃蟹，现在屋里{summary}。'
        return f'现在室内{summary}。'

    def context_payload(self) -> dict:
        """Return Hub ContextDataProvider-compatible payload."""
        if not self.online:
            return {
                'code': 0,
                'data': {'室内空气传感器': '当前暂时离线，请勿编造室内空气读数'},
            }

        def fmt(key: str) -> str:
            m = self.metrics[key]
            if m['valid']:
                return f"{m['display']} {m['unit']}（{m['feeling']}）"
            if key == 'co2' and m['warmup_seconds'] > 0:
                return f"传感器预热中（约剩 {m['warmup_seconds']} 秒）"
            return '暂无有效读数'

        t = self.metrics['temperature']
        h = self.metrics['humidity']
        pm25 = self.metrics['pm25']
        pm10 = self.metrics['pm10']
        pm_parts = []
        if pm25['valid']:
            pm_parts.append(f"PM2.5 {pm25['display']} {pm25['unit']}（{pm25['feeling']}）")
        if pm10['valid']:
            pm_parts.append(f"PM10 {pm10['display']} {pm10['unit']}（{pm10['feeling']}）")

        overall_str = (
            f"{self.overall['label']}（{self.headline}）"
            if self.overall['level'] != 'offline'
            else '暂无有效污染物读数'
        )
        return {
            'code': 0,
            'data': {
                '室内空气总评': overall_str,
                '室内温度': f"{t['display']}°C（{t['feeling']}）" if t['valid'] else '暂无有效读数',
                '室内湿度': f"{h['display']}%（{h['feeling']}）" if h['valid'] else '暂无有效读数',
                '室内二氧化碳': fmt('co2'),
                '室内TVOC': fmt('tvoc'),
                '室内PM2.5与PM10': '，'.join(pm_parts) if pm_parts else '暂无有效读数',
                '室内环境互动指引': self.advice,
            },
        }

    def view(self) -> dict:
        """Return JSON-serializable state snapshot for UI, SSE, and MCP."""
        return {
            'enabled': self.enabled,
            'online': self.online,
            'host': self.host,
            'poll_seconds': self.poll_seconds,
            'proactive_voice': self.proactive_voice,
            'updated_at': self.updated_at,
            'overall': dict(self.overall),
            'worst_level': self.worst_level,
            'spotlight': dict(self.spotlight),
            'headline': self.headline,
            'advice': self.advice,
            'issues': list(self.issues),
            'order': list(METRIC_ORDER),
            'metrics': {k: dict(v) for k, v in self.metrics.items()},
            'alert': dict(self._active_alert) if self._active_alert else None,
        }
