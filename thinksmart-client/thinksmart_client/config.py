"""Settings: DEFAULTS, overridden by ~/.config/thinksmart-client/config.json.

The file holds only what belongs to this device or its user (ids, settings changed on the page or
by voice), never copies of the defaults, so a client update can change a default."""
import json
import logging
import pathlib
import uuid

log = logging.getLogger(__name__)

PATH = pathlib.Path.home() / '.config' / 'thinksmart-client' / 'config.json'

DEFAULTS = {
    'hub_ws': 'ws://127.0.0.1:16689/xiaozhi/v1/',
    'hub_http': 'http://127.0.0.1:16688',
    'token': 'test-token',
    'device_id': '',      # filled from the Wi-Fi MAC; the hub remembers the model per device id
    'client_id': '',
    # sherpa-onnx keywords: pinyin initials/finals with tones, then @label
    # Converged to the single primary wake word 小麦小麦 to eliminate far-field TV false wakes.
    'wake_words': [
        'x iǎo m ài x iǎo m ài :2.1 #0.23 @小麦小麦',
    ],
    'kws_score': 2.0,
    'kws_threshold': 0.25,
    # beam width: 16 keeps decoding paths stable across noisy environments
    # (~20.8% of one core while decoding vs 20.6% at 8, 0% when quiet)
    'kws_paths': 16,
    # digital gain in front of the wake word model (anti-saturation range <= 8 dB;
    # pulled back from +16 dB to prevent far-field TV audio from clipping into false wakes)
    'kws_gain_db': 6,
    # second look at each wake word hit (wake_verify.py): 'hub' asks the hub's speech recogniser
    # whether the wake word is really there (fail-closed); '' disables second-stage verification
    'wake_verify': 'hub',
    'follow_up_seconds': 10,   # after a reply: keep listening this long for a follow-up
    'port': 8090,
    'sleep': {'enabled': False, 'start': '22:00', 'end': '07:00'},   # sleep.py
    'brightness': 100,    # the screen's 0-100, set on the page or by voice (no automatic brightness: the user asked)
    # blank this long after the last touch or conversation (device.SCREEN_OFF_MINUTES); off: never
    'screen_off': {'enabled': True, 'minutes': 5},
    'alarm_volume': 70,   # countdowns, alarms and reminders ring at this, whatever the device volume (alarms.py)
    'alarm_tone': 'coffee',   # alarms.TONES
    'bluetooth': True,    # the Bluetooth speaker switch (bt.py): off powers the adapter down
    'speaker_role': 'dad',
    'speaker_auto_greet': False,
    'speaker_quiet_seconds': 900,
    'speaker_cooldown_seconds': 5400,
    'air_sensor': {
        'enabled': True,
        'host': '192.168.1.50',
        'poll_seconds': 5,
        'proactive_voice': True,
    },
}


MAX_KWS_GAIN_DB = 8.0
MIN_KWS_GAIN_DB = -20.0


def clamp_kws_gain_db(value):
    """Clamp kws_gain_db into the anti-saturation range [-20, 8] dB."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return float(DEFAULTS['kws_gain_db'])
    return max(MIN_KWS_GAIN_DB, min(MAX_KWS_GAIN_DB, float(value)))


def _mac():
    for iface in ('wlan0', 'eth0', 'end0'):
        try:
            return pathlib.Path(f'/sys/class/net/{iface}/address').read_text().strip()
        except OSError:
            continue
    return ''


def load():
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(PATH.read_text()))
    except FileNotFoundError:
        pass
    except ValueError:
        log.error('%s is not valid JSON, using defaults', PATH)
    raw_gain = cfg.get('kws_gain_db', DEFAULTS['kws_gain_db'])
    clamped_gain = clamp_kws_gain_db(raw_gain)
    if clamped_gain != raw_gain:
        log.warning('clamping kws_gain_db from %r to %.1f dB (anti-saturation <= %.1f dB)',
                    raw_gain, clamped_gain, MAX_KWS_GAIN_DB)
    cfg['kws_gain_db'] = clamped_gain
    changed = False
    if not cfg['device_id']:
        cfg['device_id'], changed = _mac() or uuid.uuid4().hex[:12], True
    if not cfg['client_id']:
        cfg['client_id'], changed = str(uuid.uuid4()), True
    if changed:
        save(device_id=cfg['device_id'], client_id=cfg['client_id'])
    return cfg


def save(**values):
    """Store these keys in the user file, keeping whatever else it has."""
    try:
        data = json.loads(PATH.read_text())
    except (FileNotFoundError, ValueError):
        data = {}
    data.update(values)
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    tmp.replace(PATH)
