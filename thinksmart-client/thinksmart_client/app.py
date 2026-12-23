"""The voice client: wake word → listen → hub replies → follow-up window → idle.

States shown to the page: idle, connecting, listening, thinking, speaking.
- Wake (voice or button): chime, connect if needed, stream the microphone ("realtime": the
  hub cuts sentences with its VAD).
- Once the hub has recognised what was said, the microphone stops uploading until the reply has
  been played: talking during a reply (to someone else, "嗯", a cough) never interrupts it. Only
  the wake word (still listened for meanwhile) or the button does: the reply stops, the hub is told
  how much of it was heard (it keeps only that in the context), and what is said next is a new turn.
  The same while the hub is still recognising what was said (the wake word is listened for again
  once its VAD says the user stopped) or thinking: the question is dropped, whatever of that turn
  still arrives (its text, its reply) is ignored, and the mic opens for a new one at once.
- After a reply the microphone stays open for follow_up_seconds, then stops uploading.
  The connection itself stays until the hub closes it (no speech for ~2 minutes, an exit
  word, the end button), so waking again within that time keeps the conversation.
- The hub keeps every model's conversation on disk (data/chat.db) and gives the next connection
  its recent part, so the page's threads survive a closed connection and a restart: they are loaded
  from the hub (/kiosk/chat/history) when not connected. Clearing them (settings, or saying
  "清除聊天记录") clears the hub's copy too.
- The screen stays on while not idle and blanks after the user's screen-off (device.Screen); the volume
  keys and the mic-mute switch are handled here too (device.Keys).
- Reports (Grok Bot finishing later) are polled from the hub: when idle the client chimes and
  connects so the hub reads them; in the sleep hours (sleep.py) they wait on the screen and the
  screen is dimmed.
- Countdowns, alarms and reminders (alarms.py) are kept and rung here; the model only sets them
  through device tools. A ring lights the screen, switches the speaker to the alarm volume until it
  stops (the wake word, 停止 or 再睡 on the page; given up on after 10 minutes, a reminder (its chime and words over and over) after 3) and stops whatever
  the conversation was doing. The volume keys then change only that ring's volume.
- Bluetooth speaker (bt.py): a phone's music is mixed under the replies, lowered from the wake to the
  end of the reply, muted while an alarm rings (the phone is asked to pause then and is not resumed).
"""
import asyncio
import io
import json
import logging
import os
import socket
import time
import urllib.parse
from pathlib import Path

import aiohttp
import numpy as np

from . import air, alarms, bt, camera, config, mcp, sleep, speaker_id, update, wake_verify
from .alarm_coordinator import AlarmCoordinator
from .antigravity_notify import AntigravityNotifyCoordinator, DEFAULT_SEEN_STORE_PATH
from .audio import OUT_RATE, Audio, load_wav
from .device import DIM_LEVEL, Keys, Screen, normalize_screen_off
from .gemini_tts import DEFAULT_GEMINI_CHUNK_MAX_SECONDS, DEFAULT_GEMINI_SPEECH_GAIN, GeminiSpeechCoordinator
from .hub import Hub
from .kws import Kws
from .long_dictation import LongDictationManager
from .opus import Decoder, Encoder
from .peripheral_coordinator import PeripheralCoordinator
from .pet_sfx import PET_SFX_COOLDOWN, PET_SFX_MAX_BUFFER, build_pet_sounds

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
# after echo cancellation, above this the user is probably still talking (keeps the mic open).
# Was 0.012 (-38 dBFS): speech from across the room (~-42 dBFS in the wake word evaluation) fell
# under it, the mic closed after 10 s while the user was mid-sentence and the hub never got the
# end of it. Room noise here is ~-57 dBFS.
SPEECH_RMS = 0.005
# halt, not poweroff: with the power cable in, the board powers straight back on after a poweroff;
# halted it stays dark with the file systems unmounted, so the cable can be pulled safely
HALT = ('sudo', '-n', 'systemctl', 'halt')
HALT_AFTER = 3           # seconds to read "正在关机 … 等 10 秒再拔" before the screen goes dark
UPDATE_BUSY = ('preparing', 'downloading', 'installing', 'testing', 'rolling_back')
# installing for a page request, or finishing an interrupted one at boot (self-test, rollback)
UPDATE_UNITS = ('thinksmart-update-run.service', 'thinksmart-update-boot.service')
EXTREME_MANUAL_SILENCE_SECONDS = 1800   # extreme guard only when a manual mic lock has no audio for 30 min
RECOGNITION_WAIT = 15    # seconds to wait for the hub's text after the user stops (long sentences)
STALE_IDLE_HUB_SECONDS = 165   # reconnect before the hub's 180 s idle close race when waking after long idle
WAKE_RECOVER_WINDOW = 1.5      # seconds after wake listen start where an unexpected close triggers one clean reconnect
NORMAL_STOP_TAIL = 0.6   # a normal "tts stop" leaves less than this queued; more means aborted
AFTER_REPLY_DRAIN = 0.20 # seconds after last speaker pull before reopening mic (aligned with 0.25s server guard)
PUNCT = set('，。！？；：、,.!?;:…')
REPORT_POLL = 2          # seconds between asking the hub for pending reports (local HTTP)
HISTORY_LIMIT = 50       # messages per model shown from the hub's saved conversations
MODEL_POLL = 30          # seconds between asking the hub for its models (changes made in its admin page)
MODEL_RETRY = 3          # until the hub answers (it takes over a minute to start after a boot)
ALARM_VOLUME = 70        # the alarms' own volume until the user sets one
TTS_TIMEOUT = 30         # seconds for the hub to synthesise a reminder's words
PREVIEW_SECONDS = 8      # the settings' 试听 plays at most this much of a tone
CLIP_GAP = 0.8           # seconds of silence after each spoken reminder in a ring
BACKGROUND_DUCKED = 0.2  # a phone's music (Bluetooth speaker) under a conversation

# Hub vendor id -> (logo file, company). Unknown vendors are guessed from the model name.
VENDORS = {
    'claude': ('claude-color', 'Anthropic'), 'claude-code': ('claude-color', 'Anthropic'),
    'claude_cli': ('claude-color', 'Anthropic'), 'openai': ('openai', 'OpenAI'),
    'gemini': ('gemini-color', 'Google'), 'deepseek': ('deepseek-color', 'DeepSeek'),
    'qwen': ('qwen-color', '阿里通义'), 'doubao': ('doubao-color', '字节豆包'),
    'glm': ('zhipu-color', '智谱'), 'kimi': ('kimi-color', '月之暗面'),
    'grok_bot': ('grok', 'Grok Bot'), 'grok': ('grok', 'xAI'),
}
BY_MODEL = [
    (('claude',), 'claude'), (('deepseek',), 'deepseek'), (('gemini',), 'gemini'),
    (('qwen', 'qwq'), 'qwen'), (('doubao',), 'doubao'), (('glm',), 'glm'),
    (('kimi', 'moonshot'), 'kimi'), (('grok',), 'grok'), (('gpt', 'o1-', 'o3', 'o4-'), 'openai'),
]


def describe(option):
    vendor = option['vendor']
    if vendor not in VENDORS:
        low = (option.get('model') or '').lower()
        vendor = next((v for keys, v in BY_MODEL if any(k in low for k in keys)), vendor)
    logo, company = VENDORS.get(vendor, ('', option.get('label', '')))
    return {'kind': option['kind'], 'vendor': option['vendor'], 'label': option['label'],
            'entry': option['entry'], 'model': option.get('model', ''), 'logo': logo, 'company': company}


def marimba(notes, gap=0.1, peak=0.2):
    """Soft marimba notes as 48 kHz stereo: every prompt sound (wake, goodbye, didn't catch that,
    no hub, a new report) is from this one family. notes: Hz, one every `gap` seconds."""
    dur = 0.45
    t = np.arange(int(OUT_RATE * dur)) / OUT_RATE
    out = np.zeros(int(OUT_RATE * (gap * (len(notes) - 1) + dur)))
    for i, f in enumerate(notes):
        # a struck bar: the fundamental rings, the 4th and ~10th partials only for the strike
        x = (np.sin(2 * np.pi * f * t) * np.exp(-9 * t)
             + 0.35 * np.sin(2 * np.pi * 4 * f * t) * np.exp(-28 * t)
             + 0.12 * np.sin(2 * np.pi * 9.9 * f * t) * np.exp(-45 * t)) * np.minimum(1, t / 0.0015)
        start = int(OUT_RATE * gap * i)
        out[start:start + len(x)] += x
    out[-int(OUT_RATE * 0.015):] *= np.linspace(1, 0, int(OUT_RATE * 0.015))
    x = (out * peak / np.max(np.abs(out))).astype(np.float32)
    return np.repeat(x[:, None], 2, axis=1)


def overlay(base, extra, at):
    """`extra` mixed into `base` starting `at` seconds in (both 48 kHz stereo)."""
    start = int(OUT_RATE * at)
    out = np.zeros((max(len(base), start + len(extra)), 2), np.float32)
    out[:len(base)] += base
    out[start:start + len(extra)] += extra
    return np.clip(out, -1, 1)


C5, E5, G5, A5, B5, C6, D6, E6 = 523.25, 659.25, 783.99, 880.0, 987.77, 1046.5, 1174.66, 1318.5


def has_default_route():
    """An IPv4 default route (/proc/net/route: destination 00000000), as a hint whether the device is online."""
    try:
        with open('/proc/net/route') as f:
            return any(line.split()[1] == '00000000' for line in f.readlines()[1:] if len(line.split()) > 1)
    except OSError:
        return True   # can't tell: don't claim it is offline


def local_ip():
    """The LAN address the device reaches the network from (the one to type into a computer's browser), or None offline.
    connect() on a UDP socket only picks the route and source address; nothing is sent."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('1.1.1.1', 53))   # a unicast address: a broadcast one is refused without SO_BROADCAST
            ip = s.getsockname()[0]
    except OSError:
        return None
    return None if ip.startswith('127.') or ip == '0.0.0.0' else ip

class Events:
    """Fan-out to the page's Server-Sent Events streams."""

    def __init__(self):
        self.queues = set()

    def publish(self, event, data):
        for q in list(self.queues):
            if q.qsize() < 500:
                q.put_nowait((event, data))


class Client:
    @staticmethod
    def _bounded_int_cfg(val, label, default):
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            log.warning('invalid %s %r, using %d', label, val, default)
            val = default
        return max(0, min(100, int(val)))

    def __init__(self, cfg):
        self._init_state(cfg)
        self._init_audio_hub(cfg)
        self._init_display(cfg)
        self._init_peripherals(cfg)

    def _init_state(self, cfg):
        self.cfg = cfg
        self.events = Events()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.state = 'idle'
        self.uploading = False
        self.deadline = None          # monotonic: stop listening if nothing is said by then
        self.listen_since = 0.0       # monotonic: when this wake started listening
        self.listen_mode = None       # 'realtime' (the hub's VAD ends it) or 'manual' (push-to-talk)
        self.ptt_held = False         # the mic button is held down (push-to-talk)
        self.powering_off = False     # 关机 was confirmed: the halt is on its way
        self.awaiting_text = False    # the user spoke, the mic is closed, the hub is still recognising
        self.recognising = False      # the hub heard the user stop (its VAD) and is recognising, mic still open
        self.hub_pending = False      # the hub said "vad end" and hasn't answered it yet (text or "empty")
        self.vad_ended = False        # the hub is recognising, kept while the user talks on: the wake word is listened for
        self.aborted_at = None        # monotonic: the last abort, until listening starts again (logged)
        self.abort_pending = None     # monotonic: abort sent, the hub hasn't confirmed it yet (its "tts stop")
        self.question = None          # the user's message of this turn, until its reply starts
        self.heard = False            # anything recognised since this wake (so a listening window that
                                      # times out after it is a follow-up: it ends quietly)
        self.mute_audio = False       # after an abort, drop the old reply's frames
        self.listen_after_reply = False   # the mic was closed for this reply: reopen it when played
        self.reply_samples = 0        # reply audio received since "tts start" (to tell what was heard)
        self.reply_packets = 0
        self.muted_packets = 0
        self.recognised = 0           # count of "stt" messages
        self.threads = {}             # model entry -> messages (the hub's saved ones, then this connection's)
        self.history_loaded = False
        self.entry = None             # the model this connection talks to
        self.models = {'current': None, 'options': []}
        self.bot_msg = None
        self.decoder = None
        self._seq = 0
        self._send_q: asyncio.Queue | None = None
        self.speech_end = 0.0         # monotonic: last time the user was heard talking
        self._hub_activity_at = 0.0   # monotonic: last hub traffic on the current channel
        self._wake_recovered = False
        self._wake_listen_pending = False
        self._after_wake_greeting = False
        self._tts_finished_cleanly = False
        self._client_ended = False
        self._session_seq = 0
        self.tools_listed = asyncio.Event()   # the hub asked for our device tools on this connection
        self.connecting = asyncio.Lock()      # one connection: a second wake while connecting waits for it
        self.reports = 0              # pending on the hub
        self._seen_antigravity_path = None
        self._antigravity_notify = None
        self._ensure_antigravity_notify()
        self.hub_seen = 0.0           # monotonic: last answer from the hub's HTTP side (health check)
        self._turn_audio = []
        self._turn_audio_samples = 0
        self._last_enroll_pub = 0.0
        self._ambient_busy = False
        self._speaker_locked_in_session = False
        self._speaker_manual_idle_until = 0.0
        self.long_dictation = LongDictationManager()
        self._dictation_flush_event = asyncio.Event()
        self.music = self._default_music_state()

    def _init_audio_hub(self, cfg):
        self.encoder = Encoder(16000, 1)
        self.kws = Kws(str(ROOT / 'models' / 'kws-zh'), cfg['wake_words'],
                       cfg['kws_score'], cfg['kws_threshold'], cfg['kws_paths'], cfg['kws_gain_db'])
        self.verifier = wake_verify.make(cfg['wake_verify'], cfg['wake_words'], cfg['hub_http'])
        self.backlog = None           # mic blocks since a wake word hit, uploaded once listening starts
        self.audio = Audio(self._on_block)
        self.hub = Hub(cfg['hub_ws'], cfg['device_id'], cfg['client_id'], cfg['token'],
                       self._on_json, self._on_audio, self._on_closed)
        # Wake: two rising marimba notes; goodbye is the same two falling
        self.sounds = {'wake': marimba([G5, D6], 0.09), 'bye': marimba([D6, G5], 0.12, 0.16),
                       'miss': marimba([E6, C6], 0.12, 0.16), 'error': marimba([A5, E5, C5], 0.14),
                       'report': marimba([G5, B5, D6], 0.08)}
        self.pet_sounds = build_pet_sounds()
        self._last_pet_sfx = 0.0

    def _init_display(self, cfg):
        self.screen = Screen()
        try:
            self.sleep = sleep.normalize(cfg.get('sleep'))
        except ValueError:
            log.warning('invalid sleep setting %r, using the default', cfg.get('sleep'))
            self.sleep = sleep.normalize(None)
        self.sleeping = False
        self.screen_blanked = False
        self.bright_in_sleep = False  # the user set a brightness in these sleep hours: don't dim
        self.screen.level = self._bounded_int_cfg(cfg.get('brightness'), 'brightness', 100)
        try:
            self.screen_off = normalize_screen_off(cfg.get('screen_off'))
        except ValueError:
            log.warning('invalid screen_off %r, using the default', cfg.get('screen_off'))
            self.screen_off = normalize_screen_off(None)
        self.screen.idle = self._screen_off_seconds()   # written by start()'s release()

    def _init_peripherals(self, cfg):
        self.keys = Keys(on_step=self.volume_step, on_mic=self._on_mic)
        self.volume = None            # the device volume 0-100 (keys, voice, the page), as last read or set
        self.volume_lock = asyncio.Lock()   # one change of the speaker's volume at a time
        self.held_volume = None       # a ring or a tone preview has the speaker: the device volume to put back
        self.alarms = alarms.Alarms()
        self.clock_ok = False         # the system clock is synchronised: alarms are judged
        self.ring = None              # the ring going on: {'items', 'notes', 'started', 'volume', 'stop', 'task'}
        self.preview = None           # task playing a ring tone from the settings
        self.alarm_volume = self._bounded_int_cfg(cfg.get('alarm_volume', ALARM_VOLUME), 'alarm_volume', ALARM_VOLUME)
        self.alarm_tone = cfg.get('alarm_tone') if cfg.get('alarm_tone') in alarms.TONES else alarms.DEFAULT_TONE
        self.bt = bt.Bluetooth(self.audio.background, self.events.publish, cfg.get('bluetooth') is not False)
        self.speaker = speaker_id.SpeakerManager(
            model_dir=ROOT / 'models' / 'speaker',
            store_path=config.PATH.parent / 'speakers.json',
            auto_greet=bool(cfg.get('speaker_auto_greet', False)),
            quiet_seconds=cfg.get('speaker_quiet_seconds', speaker_id.DEFAULT_QUIET_SECONDS),
            cooldown_seconds=cfg.get('speaker_cooldown_seconds', speaker_id.DEFAULT_COOLDOWN_SECONDS),
            initial_role=cfg.get('speaker_role', speaker_id.DEFAULT_ROLE),
        )
        self.air = air.AirMonitor(cfg.get('air_sensor'))
        self.vision_config = {'url': '', 'token': ''}
        self.camera = camera.Camera(device_id=cfg.get('device_id', ''), client_id=cfg.get('client_id', ''))

    def set_vision_config(self, url, token):
        self.vision_config = {'url': str(url or '').strip(), 'token': str(token or '').strip()}

    # ---- startup ----

    async def start(self):
        self.loop = asyncio.get_running_loop()
        self._send_q = asyncio.Queue(maxsize=200)
        self.audio.start()
        self.keys.start()
        self.screen.release()   # a hold left by a previous run must not keep the screen on
        self._apply_sleep()
        asyncio.create_task(self._sender())
        asyncio.create_task(self._ticker())
        asyncio.create_task(self._model_poller())
        asyncio.create_task(self._report_poller())
        asyncio.create_task(self._alarm_loop())
        asyncio.create_task(self._air_loop())
        await self.bt.start()
        asyncio.create_task(self._bluetooth_loop())

    # ---- microphone (worker thread) ----

    def _poll_kws(self, wake_block):
        if self.uploading and not self.vad_ended:
            return None
        return self.kws.feed(wake_block)

    def _call_soon(self, fn):
        if self.loop is not None:
            self.loop.call_soon_threadsafe(fn)

    def _handle_kws_hit(self, hit):
        log.info('wake word: %s', hit)
        if self.vad_ended:
            self.uploading = False   # keep what follows for the new question, not the old one
        # keep what follows: checking the hit, the chime and connecting take a moment, and
        # "小麦小麦，今天..." is often said in one go
        self.backlog = []
        audio = self.kws.recent()
        self._call_soon(lambda: asyncio.create_task(self.voice_wake(hit, audio)))

    def _flush_uploading_blocks(self, backlog, block, wake_block):
        self.backlog = None
        self._append_turn_audio(wake_block)
        for b in (backlog or []) + [block]:
            packet = self.encoder.encode(np.clip(b * 32768, -32768, 32767).astype(np.int16))
            self._call_soon(lambda p=packet: self._queue_packet(p))

    def _ensure_peripheral_coordinator(self) -> PeripheralCoordinator:
        coord = self.__dict__.get('_peripheral_coordinator')
        if coord is None:
            coord = PeripheralCoordinator(
                get_state=lambda: self.state,
                is_hub_connected=lambda: self.hub.connected,
                get_ring=lambda: self.ring,
                is_powering_off=lambda: self.powering_off,
                is_sleeping=lambda: self.sleeping,
                is_mic_on=lambda: self.keys.mic_on,
                get_preview=lambda: self.preview,
                get_player_buffered=lambda: self.audio.player.buffered(),
                set_background_target=lambda target: setattr(self.audio.background, 'target', target),
                get_air=lambda: self.air,
                get_bt=lambda: self.bt,
                get_speaker=lambda: self.speaker,
                get_speaker_role=lambda: self.speaker.role,
                publish_event=lambda event, payload: self.events.publish(event, payload),
                wake_screen_fn=lambda: self.screen.poke(),
                play_sound_fn=lambda name: self.play(name),
                play_wav_fn=lambda wav, gain, max_seconds: self._play_idle_wav(wav, gain, max_seconds),
                synth_fn=lambda text, speaker: self._speech(text, speaker=speaker),
                save_config_fn=lambda **kw: config.save(**kw),
                background_ducked=BACKGROUND_DUCKED,
            )
            self.__dict__['_peripheral_coordinator'] = coord
        return coord

    @property
    def _ambient_suppressed_until(self):
        return self._ensure_peripheral_coordinator().ambient_suppressed_until

    @_ambient_suppressed_until.setter
    def _ambient_suppressed_until(self, value):
        self._ensure_peripheral_coordinator().ambient_suppressed_until = value

    def _ensure_alarm_coordinator(self) -> AlarmCoordinator:
        coord = self.__dict__.get('_alarm_coordinator')
        if coord is None:
            coord = AlarmCoordinator(
                get_alarms=lambda: self.alarms,
                get_audio_buffered=lambda: self.audio.player.buffered(),
                push_audio_fn=lambda sound: self.audio.player.push(sound),
                trim_audio_fn=lambda n: self.audio.player.trim(n),
                publish_event=lambda event, payload: self.events.publish(event, payload),
                set_screen_alarm_fn=lambda on: self.screen.alarm(on),
                stop_preview_fn=lambda: self._stop_preview(),
                hold_speaker_fn=lambda level: self._hold_speaker(level),
                release_speaker_fn=lambda: self._release_speaker(),
                restore_volume_fn=lambda: self._restore_volume(),
                synth_fn=lambda text: self._speech(text),
                abort_turn_fn=lambda: self.abort(publish_state=False),
                in_turn_fn=lambda: self.in_turn(),
                on_ring_start_reset_fn=self._reset_state_for_ring,
                on_ring_end_state_fn=lambda: self.set_state(self.state),
                render_clip_fn=self._render_clip_sound,
                mix_round_fn=self._mix_alarm_round,
                alarms_module=alarms,
                wall_clock=lambda: time.time(),
                monotonic_clock=lambda: time.monotonic(),
                initial_volume=ALARM_VOLUME,
                initial_tone=alarms.DEFAULT_TONE,
            )
            self.__dict__['_alarm_coordinator'] = coord
        return coord

    def _reset_state_for_ring(self):
        self.uploading = self.listen_after_reply = False
        self.deadline = None
        self.set_state('idle')

    @staticmethod
    def _render_clip_sound(source):
        x = load_wav(io.BytesIO(source) if isinstance(source, bytes) else source)
        return [x, np.zeros((int(OUT_RATE * CLIP_GAP), 2), np.float32)]

    def _mix_alarm_round(self, reminders, words, chime, phrase, now, round_over, alarm_tone):
        if reminders:
            chime = alarms.reminder_chime() if chime is None else chime
            sound = overlay(chime, np.concatenate(words), alarms.CHIME_SPEECH_AT) if words else chime
            round_over = now + self.audio.player.buffered() + len(sound) / OUT_RATE
            sound = np.concatenate([sound, np.zeros((int(OUT_RATE * alarms.REMINDER_PAUSE), 2), np.float32)])
        else:
            phrase = alarms.tone(alarm_tone) if phrase is None else phrase
            sound = np.concatenate([phrase] + words)
        return sound, chime, phrase, round_over

    @property
    def clock_ok(self):
        return self._ensure_alarm_coordinator().clock_ok

    @clock_ok.setter
    def clock_ok(self, value):
        self._ensure_alarm_coordinator().clock_ok = value

    @property
    def ring(self):
        return self._ensure_alarm_coordinator().ring

    @ring.setter
    def ring(self, value):
        self._ensure_alarm_coordinator().ring = value

    @property
    def alarm_volume(self):
        return self._ensure_alarm_coordinator().alarm_volume

    @alarm_volume.setter
    def alarm_volume(self, value):
        self._ensure_alarm_coordinator().alarm_volume = value

    @property
    def alarm_tone(self):
        return self._ensure_alarm_coordinator().alarm_tone

    @alarm_tone.setter
    def alarm_tone(self, value):
        self._ensure_alarm_coordinator().alarm_tone = value

    def _is_ambient_ready(self):
        return self._ensure_peripheral_coordinator().is_ambient_ready()

    def _maybe_feed_ambient(self, wake_block):
        if not self._is_ambient_ready():
            return
        seg = self.speaker.feed_ambient(wake_block)
        if seg is None or self._ambient_busy:
            return
        self._ambient_busy = True
        self._call_soon(lambda s=seg: asyncio.create_task(self._handle_ambient_segment(s)))

    def _on_block(self, block, wake_block):
        if self.speaker.is_enrolling():
            self._feed_speaker_enroll(wake_block)
            return
        # While streaming to the hub the wake word isn't needed (speech already reaches it), and
        # the CPU it would take is better left to the hub's speech recognition. wake_block: what the
        # wake word hears (during a reply, echo-cancelled without suppressing the voice; audio.py)
        # (after the hub's VAD said the user stopped, the wake word interrupts the recognition)
        hit = self._poll_kws(wake_block)
        backlog = self.backlog
        if hit:
            self._handle_kws_hit(hit)
        elif backlog is not None and not self.uploading:
            backlog.append(block)
            del backlog[:-200]   # 4 s, what the send queue takes at once
        elif self.uploading:
            self._flush_uploading_blocks(backlog, block, wake_block)
        else:
            self._maybe_feed_ambient(wake_block)

    def _feed_speaker_enroll(self, wake_block):
        done, tick = self.speaker.feed_enroll(wake_block)
        now = time.monotonic()
        if tick and (done or now - self._last_enroll_pub >= 0.15):
            self._last_enroll_pub = now
            self._call_soon(lambda: self.events.publish('state', self.status()))
        if done:
            self._call_soon(lambda: asyncio.create_task(self._finish_enroll()))

    def _append_turn_audio(self, wake_block):
        self._turn_audio.append(wake_block.copy())
        self._turn_audio_samples += len(wake_block)
        while self._turn_audio and self._turn_audio_samples - len(self._turn_audio[0]) >= 48000:
            self._turn_audio_samples -= len(self._turn_audio.pop(0))

    def _queue_packet(self, packet):
        if self._send_q is not None and not self._send_q.full():
            self._send_q.put_nowait(packet)

    async def _sender(self):
        assert self._send_q is not None
        while True:
            packet = await self._send_q.get()
            if self.uploading:
                await self.hub.send_audio(packet)

    # ---- state ----

    def set_state(self, state):
        self.audio.aec_hold = self.hub.connected or self.state == 'connecting'
        if state != self.state:
            self.state = state
            self.recognising = False
            log.info('state: %s', state)
            # only on a real change: set_state(self.state) just refreshes the page
            if state == 'idle':
                self.screen.release()
            else:
                self.screen.hold()
        self.events.publish('state', self.status())

    def _dictation(self):
        mgr = getattr(self, 'long_dictation', None)
        if mgr is None:
            mgr = LongDictationManager()
            self.long_dictation = mgr
        return mgr

    def _dictation_event(self):
        ev = getattr(self, '_dictation_flush_event', None)
        if ev is None:
            ev = asyncio.Event()
            self._dictation_flush_event = ev
        return ev

    def dictation_view(self):
        return self._dictation().view(self.speaker.role)

    def publish_dictation(self):
        self.events.publish('dictation', self.dictation_view())

    def status(self):
        return {'state': self.state, 'connected': self.hub.connected, 'uploading': self.uploading,
                'recognising': self.recognising or self.awaiting_text,
                'mic': self.keys.mic_on, 'sleep': {**self.sleep, 'active': self.sleeping},
                'brightness': self.brightness(), 'screen_off': self.screen_off,
                'screen_blanked': self.screen_blanked,
                'reports': self.reports, 'volume': self.volume, 'speaker': self.speaker.view(),
                'dictation': self.dictation_view()}

    def mic_off_toast(self):
        if self.keys.mic_on:
            return False
        self.play('miss')
        self.events.publish('toast', {'kind': 'info', 'text': '麦克风已关，拨开机身侧面的开关就能说话'})
        return True

    def _stop_active_mic_on_off(self):
        if self._dictation().active:
            asyncio.create_task(self.cancel_dictation(reason='mic_off'))
        elif self.uploading:
            asyncio.create_task(self.stop_uploading())
        else:
            self.set_state(self.state)

    def _on_mic(self, on):
        log.info('mic switch: %s', 'on' if on else 'off')
        self.events.publish('toast', {'kind': 'info', 'text': '麦克风已打开' if on else '麦克风已关'})
        if on:
            self.set_state(self.state)
        else:
            self._stop_active_mic_on_off()

    def health(self):
        """For the updater's self-test after installing a version (thinksmart-update)."""
        return {'audio': bool(self.audio._streams) and all(s.active for s in self.audio._streams),
                'hub': self.hub_seen > 0 and time.monotonic() - self.hub_seen < 30}

    def snapshot(self):
        return {'status': self.status(), 'models': self.models, 'alarms': self.alarm_view(), 'bluetooth': self.bt.view(),
                'air': self.air.view(), 'music': dict(self.music),
                'thread': {'entry': self.view_entry(), 'messages': self.threads.get(self.view_entry(), [])}}

    def view_entry(self):
        cur = self.models.get('current')
        return self.entry or (cur['entry'] if cur else None)

    def play(self, name):
        sound = self.sounds.get(name)
        if sound is not None:
            self.audio.player.push(sound)

    def _pet_sfx_idle(self):
        return self.state == 'idle' and not self.sleeping and not self.ring and not self.powering_off

    def play_pet_sfx(self, kind):
        sound = self.pet_sounds.get(kind)
        if sound is None or not self._pet_sfx_idle():
            return False
        keys = getattr(self, 'keys', None)
        if keys is not None and not keys.mic_on:
            return False
        now = time.monotonic()
        if now - self._last_pet_sfx < PET_SFX_COOLDOWN or self.audio.player.buffered() > PET_SFX_MAX_BUFFER:
            return False
        self._last_pet_sfx = now
        self.audio.player.push(sound)
        return True

    # ---- actions (from the wake word and the page) ----

    def _session_epoch(self):
        return getattr(self, '_session_seq', 0)

    def _session_stale(self, epoch):
        if getattr(self, 'powering_off', False):
            return True
        return epoch is not None and epoch != getattr(self, '_session_seq', 0)

    def _clear_wake_flags(self):
        self._wake_listen_pending = False
        self._after_wake_greeting = False

    def _reset_reply_flags(self):
        self._tts_finished_cleanly = False
        self._client_ended = False

    def _cancel_session(self):
        self._session_seq = getattr(self, '_session_seq', 0) + 1
        self.uploading = False
        self.ptt_held = False
        self.listen_after_reply = False
        self._clear_wake_flags()
        self.deadline = None

    def _idle_if_active(self, epoch=None):
        if not self._session_stale(epoch) and self.state != 'idle':
            self.set_state('idle')

    async def _drop_hub(self):
        if hasattr(self.hub, 'drop'):
            await self.hub.drop()
        elif hasattr(self.hub, 'ws'):
            self.hub.ws = None

    async def ensure_connected(self, epoch=None):
        async with self.connecting:
            if self._session_stale(epoch):
                return False
            ok = await self._connect()
            if ok and self._session_stale(epoch):
                await self._drop_hub()
                return False
            return ok

    async def _connect(self):
        if self.hub.connected:
            return True
        if self.state != 'connecting':
            self.set_state('connecting')
        self.tools_listed.clear()
        try:
            await self.hub.connect(speaker={'role': self.speaker.role, 'label': self.speaker.label()})
        except Exception as e:  # noqa: BLE001
            log.warning('cannot reach the hub: %s', e)
            self.play('error')
            self.events.publish('toast', {'kind': 'error', 'text': '连不上小智网关，请检查网关是否在运行'})
            self.set_state('idle')
            return False
        self.decoder = None
        # a new connection has no old reply to drop: the hub's own announcements (reports) send no
        # "tts start", so a mute left over from the last abort/end would silence them
        self.mute_audio = False
        self._touch_hub()
        return True

    async def _voice_wake_idle_verified(self, label, audio, epoch):
        self.screen.poke()
        self.events.publish('woke', {'source': 'voice'})
        self.set_state('connecting')
        if (await self._check_wake(label, audio))['ok']:
            if not self._session_stale(epoch):
                asyncio.create_task(self._identify_speaker_audio(audio))
                await self.wake('voice', chimed=True, wake_word=label)
        else:
            log.info('not the wake word after all: back to idle')
            self._idle_if_active(epoch)

    async def _voice_wake_with_verifier(self, label, audio, epoch):
        if self.in_turn():
            # don't cut a reply off for what may not be the wake word
            if (await self._check_wake(label, audio))['ok'] and not self._session_stale(epoch):
                asyncio.create_task(self._identify_speaker_audio(audio))
                await self.wake('voice', wake_word=label)
            return
        if not self.mic_off_toast():
            await self._voice_wake_idle_verified(label, audio, epoch)

    async def voice_wake(self, label, audio):
        """The wake word model fired. With a second look (wake_verify.py), which takes 1-2 s here,
        the chime still comes at once, but connecting and listening wait for its answer: what is
        said meanwhile is kept (backlog) and sent on, and a false wake ends quietly instead of
        with the hub answering the TV or a "didn't catch that"."""
        epoch = self._session_epoch()
        if not self.verifier:
            asyncio.create_task(self._identify_speaker_audio(audio))
            await self.wake('voice', wake_word=label)
        else:
            await self._voice_wake_with_verifier(label, audio, epoch)
        if not self.uploading and not getattr(self, '_wake_listen_pending', False):
            self.backlog = None

    async def _check_wake(self, label, audio):
        assert self.verifier is not None
        return await asyncio.get_running_loop().run_in_executor(None, self.verifier.check, audio, label)

    def chime(self, source):
        self.play('wake')
        self.events.publish('woke', {'source': source})

    def in_turn(self):
        """The hub is recognising, thinking or speaking: the wake word interrupts it."""
        return (self.state in ('thinking', 'speaking') or self.vad_ended) and self.hub.connected

    def _touch_hub(self):
        self._hub_activity_at = time.monotonic()

    async def _drop_stale_hub(self):
        last = getattr(self, '_hub_activity_at', 0.0)
        if (self.hub.connected and self.state == 'idle' and last > 0
                and time.monotonic() - last >= STALE_IDLE_HUB_SECONDS):
            await self._drop_hub()

    async def _begin_listening(self, mode, epoch=None):
        if await self.start_listening(mode, epoch):
            return True
        if self._session_stale(epoch):
            return False
        await self._drop_hub()
        if await self.ensure_connected(epoch) and await self.start_listening(mode, epoch):
            return True
        self._idle_if_active(epoch)
        return False

    async def _prepare_wake(self):
        self.screen.poke()
        self.speaker.mark_activity()
        if self._speaker_locked_in_session and self._speaker_manual_idle_until:
            if time.monotonic() > self._speaker_manual_idle_until:
                self._speaker_locked_in_session = False
            self._speaker_manual_idle_until = 0.0
        self._turn_audio.clear()
        self._turn_audio_samples = 0
        if self.ring:
            await self.stop_alarm()   # the wake word stops a ring (no snooze: "再睡 10 分钟" is said next)
        if self.preview:
            await self._stop_preview()   # a tone being tried: the answer must not queue behind it
        gemini_tts = self.__dict__.get('_gemini_tts')
        if gemini_tts is not None and gemini_tts.is_speaking():
            await gemini_tts.stop(reason='wake_word')

    async def _wake_detect_fallback(self, epoch):
        await asyncio.sleep(3.0)
        if not getattr(self, '_wake_listen_pending', False) or self._session_stale(epoch):
            return
        self._clear_wake_flags()
        self.listen_after_reply = False
        if await self._begin_listening('realtime', epoch):
            self.heard = False
            self.deadline = time.monotonic() + self.cfg['follow_up_seconds']

    async def _wake_with_server_greeting(self, wake_word, epoch):
        self._wake_listen_pending = True
        self._after_wake_greeting = True
        self.listen_after_reply = True
        self.heard = False
        if not await self._send_detect(wake_word, epoch):
            self._clear_wake_flags()
            self.listen_after_reply = False
            self._idle_if_active(epoch)
            return
        self._touch_hub()
        self.listen_since = time.monotonic()
        if self.state != 'connecting':
            self.set_state('connecting')
        asyncio.create_task(self._wake_detect_fallback(epoch))

    async def _start_wake_channel(self, source, chimed, use_server_greeting, epoch):
        if not chimed:
            self.audio.aec_hold = True
            if use_server_greeting:
                self.events.publish('woke', {'source': source})
            else:
                self.chime(source)
        await self._drop_stale_hub()
        if not await self.ensure_connected(epoch):
            self._idle_if_active(epoch)
            return False
        return True

    async def _begin_wake_flow(self, source, chimed, wake_word, epoch):
        interrupted = self.in_turn()
        if interrupted:
            await self.abort('wake_word_detected', publish_state=False)
        if self._session_stale(epoch):
            return
        use_server_greeting = bool(wake_word) and not interrupted
        if not await self._start_wake_channel(source, chimed, use_server_greeting, epoch):
            return
        if use_server_greeting:
            await self._wake_with_server_greeting(wake_word, epoch)
        elif await self._begin_listening('realtime', epoch):
            self._clear_wake_flags()
            self.heard = False
            self.deadline = time.monotonic() + self.cfg['follow_up_seconds']

    async def wake(self, source='button', chimed=False, wake_word=None):
        if self._dictation().active:
            await self.cancel_dictation(reason='wake_override')
        epoch = self._session_epoch()
        self._wake_recovered = False
        self._reset_reply_flags()
        self.listen_after_reply = False
        await self._prepare_wake()
        if not self._session_stale(epoch) and not self.mic_off_toast():
            await self._begin_wake_flow(source, chimed, wake_word, epoch)

    async def start_listening(self, mode, epoch=None, *, extra=None):
        if self._session_stale(epoch):
            return False
        payload = {'type': 'listen', 'state': 'start', 'mode': mode}
        if extra:
            payload.update(extra)
        if not await self.hub.send(payload):
            return False
        if self._session_stale(epoch):
            return False
        self._touch_hub()
        self._wake_listen_pending = False
        self._reset_reply_flags()
        if getattr(self, '_after_wake_greeting', False):
            self.backlog = None
        self.uploading = True
        self.listen_mode = mode
        self.vad_ended = False
        self.listen_since = time.monotonic()
        self.awaiting_text = False
        self.hub_pending = False
        if self.aborted_at is not None:
            log.info('listening again %.0f ms after the abort', (self.listen_since - self.aborted_at) * 1000)
            self.aborted_at = None
        self.set_state('listening')
        return True

    async def stop_uploading(self, missed=False):
        self.uploading = False
        self.deadline = None
        if missed:
            self.play('miss')
            self.events.publish('toast', {'kind': 'info', 'text': '没听清，可以再说一次「小麦小麦」'})
        self.set_state('idle')

    def _mark_aborted_message(self):
        if self.bot_msg:
            self.bot_msg['interrupted'] = True
            self.publish_message(self.bot_msg)
            self.bot_msg = None
        elif self.question:
            # interrupted before any answer: the hub leaves the question out of the context
            self.question['interrupted'] = True
            self.publish_message(self.question)
        self.question = None

    async def abort(self, reason=None, *, publish_state=True):
        now = time.monotonic()
        phase = 'recognising' if self.vad_ended or self.awaiting_text else self.state
        # how much of this reply was actually heard: the hub keeps only that in the context
        played = max(self.reply_samples / OUT_RATE - self.audio.player.buffered(), 0)
        msg = {'type': 'abort', 'played_ms': int(played * 1000)}
        if reason:
            msg['reason'] = reason
        self.audio.player.trim(0)
        gemini_tts = self.__dict__.get('_gemini_tts')
        if gemini_tts is not None and gemini_tts.is_speaking():
            await gemini_tts.stop(reason=reason or 'abort')
        self.mute_audio = True
        self.listen_after_reply = False
        self._clear_wake_flags()
        self._tts_finished_cleanly = False
        if phase == 'recognising':
            # what was just said is dropped (the hub drops it too): stop sending the rest of it
            self.uploading = False
        self.vad_ended = self.recognising = self.awaiting_text = self.hub_pending = False
        self.aborted_at = self.abort_pending = now
        log.info('abort while %s (%s)', phase, reason or 'button')
        await self.hub.send(msg)
        self._touch_hub()
        self._mark_aborted_message()
        if publish_state:
            self.set_state('listening' if self.uploading else 'idle')

    async def end(self):
        """End the conversation: stop everything and close the channel, which clears the hub's context."""
        self._cancel_session()
        if self._dictation().active:
            self._dictation().cancel()
            self._dictation_event().set()
            self.publish_dictation()
        self._client_ended = True
        self._tts_finished_cleanly = False
        if self.in_turn():
            await self.abort(publish_state=False)
        await self.hub.close()
        self.set_state('idle')

    async def _send_detect(self, text, epoch):
        if await self.hub.send({'type': 'listen', 'state': 'detect', 'text': text}):
            return not self._session_stale(epoch)
        if self._session_stale(epoch):
            return False
        await self._drop_hub()
        return (await self.ensure_connected(epoch)
                and await self.hub.send({'type': 'listen', 'state': 'detect', 'text': text})
                and not self._session_stale(epoch))

    async def _prepare_say_channel(self, text, epoch):
        self.speaker.mark_activity()
        if self.speaker.apply_command(text):
            await self._notify_speaker()
        if self.in_turn():
            await self.abort(publish_state=False)
        if not await self.ensure_connected(epoch):
            return False
        try:
            # a question sent right after connecting reaches the model before our tool list does,
            # and then "关掉睡眠模式" can't call anything; speech takes longer than this anyway
            await asyncio.wait_for(self.tools_listed.wait(), 2)
        except TimeoutError:
            pass
        return True

    async def say(self, text):
        """Ask in text instead of voice (the hub answers it like recognised speech)."""
        text = (text or '').strip()
        if not text:
            return
        epoch = self._session_epoch()
        if (not await self._prepare_say_channel(text, epoch) or self._session_stale(epoch)
                or not self.hub.connected or not await self._send_detect(text, epoch)):
            self._idle_if_active(epoch)
            return   # ended (or dropped) while we waited: nothing will answer, stay idle
        self._touch_hub()
        self.set_state('thinking')

    async def _connect_manual_session(self, epoch):
        self._wake_recovered = False
        self.speaker.mark_activity()
        self._turn_audio.clear()
        self._turn_audio_samples = 0
        if self.in_turn():
            await self.abort(publish_state=False)
        await self._drop_stale_hub()
        if not await self.ensure_connected(epoch):
            self._idle_if_active(epoch)
            return False
        return not self._session_stale(epoch)

    async def ptt_start(self):
        if self.mic_off_toast():
            return
        if self._dictation().active:
            await self.cancel_dictation(reason='ptt_override')
        epoch = self._session_epoch()
        self.ptt_held = True
        if not await self._connect_manual_session(epoch):
            return
        if not self.ptt_held:
            # let go while we were connecting: nothing would ever end a manual listen, so take it
            # as a tap (listen with the hub's VAD)
            await self.wake('button')
            return
        if await self._begin_listening('manual', epoch):
            self.heard = False
            self.deadline = None

    async def set_dictation_mode(self, enabled: bool):
        """Enable or disable Dad-mode long dictation; automatically forbidden in Crab mode."""
        if not enabled and self._dictation().active:
            res = await self.cancel_dictation(disable=True, reason='mode_disabled')
            return res['dictation']
        view = self._dictation().set_enabled(bool(enabled), self.speaker.role)
        self.publish_dictation()
        self.events.publish('state', self.status())
        return view

    async def start_dictation(self):
        """Start Dad-mode long dictation with manual VAD bypass and incremental transcript draft."""
        if not LongDictationManager.is_allowed(self.speaker.role):
            self._dictation().on_role_changed(self.speaker.role)
            self.publish_dictation()
            raise PermissionError('小螃蟹模式下已禁用长口述模式，请切换到爸爸模式')
        if self.mic_off_toast():
            return {'ok': False, 'error': '麦克风已关', 'dictation': self.dictation_view()}
        if self._dictation().active:
            return {'ok': True, 'dictation': self.dictation_view()}
        epoch = self._session_epoch()
        self._wake_recovered = False
        self.speaker.mark_activity()
        self._turn_audio.clear()
        self._turn_audio_samples = 0
        self.ptt_held = False
        if self.in_turn():
            await self.abort(publish_state=False)
        await self._drop_stale_hub()
        if not await self.ensure_connected(epoch):
            self._idle_if_active(epoch)
            return {'ok': False, 'error': '连不上小智网关，请检查网关是否在运行', 'dictation': self.dictation_view()}
        if self._session_stale(epoch):
            return {'ok': False, 'error': '会话已取消', 'dictation': self.dictation_view()}
        if not await self.start_listening('manual', epoch, extra={'dictation': True}):
            self._idle_if_active(epoch)
            return {'ok': False, 'error': '无法启动长口述录音', 'dictation': self.dictation_view()}
        view = self._dictation().start(self.speaker.role)
        self.heard = False
        self.deadline = None
        self.publish_dictation()
        self.events.publish('state', self.status())
        return {'ok': True, 'dictation': view}

    async def send_dictation(self):
        """Flush trailing dictation segment, assemble full draft, and submit once to LLM."""
        mgr = self._dictation()
        if not mgr.active:
            return {'ok': False, 'error': '当前未进行长口述', 'dictation': self.dictation_view()}
        epoch = self._session_epoch()
        mgr.begin_commit()
        self.uploading = False
        self.deadline = None
        self.listen_mode = None
        self.recognising = self.vad_ended = self.awaiting_text = self.hub_pending = False
        ev = self._dictation_event()
        ev.clear()
        if self.hub.connected:
            await self.hub.send({'type': 'listen', 'state': 'stop', 'dictation': 'flush'})
            if (getattr(self.hub, 'features', None) or {}).get('long_dictation'):
                try:
                    await asyncio.wait_for(ev.wait(), timeout=5.0)
                except TimeoutError:
                    pass
        full_text = mgr.commit()
        self.publish_dictation()
        if not full_text:
            self.set_state('idle')
            return {'ok': False, 'error': '还没有识别到口述内容', 'text': '', 'dictation': self.dictation_view()}
        if (not await self._prepare_say_channel(full_text, epoch) or self._session_stale(epoch)
                or not self.hub.connected or not await self._send_detect(full_text, epoch)):
            self._idle_if_active(epoch)
            return {'ok': False, 'error': '提交长口述失败，请检查网关连接', 'text': full_text, 'dictation': self.dictation_view()}
        self._touch_hub()
        self.heard = True
        self.set_state('thinking')
        return {'ok': True, 'text': full_text, 'dictation': self.dictation_view()}

    async def cancel_dictation(self, *, disable: bool = False, reason: str | None = None):
        """Cancel active long dictation cleanly without leaving recording locks or triggering LLM."""
        mgr = self._dictation()
        was_active = mgr.active
        self.uploading = False
        self.deadline = None
        self.listen_mode = None
        self.ptt_held = False
        self.recognising = self.vad_ended = self.awaiting_text = self.hub_pending = False
        self._dictation_event().set()
        mgr.cancel()
        if disable:
            mgr.on_role_changed(self.speaker.role if not LongDictationManager.is_allowed(self.speaker.role) else '')
        if was_active and getattr(self.hub, 'connected', False):
            await self.hub.send({'type': 'listen', 'state': 'stop', 'dictation': 'cancel'})
        if self.state != 'idle' and not self.in_turn():
            self.set_state('idle')
        else:
            self.events.publish('state', self.status())
        self.publish_dictation()
        return {'ok': True, 'reason': reason, 'dictation': self.dictation_view()}

    async def ptt_stop(self):
        self.ptt_held = False
        if self.uploading:
            await self.hub.send({'type': 'listen', 'state': 'stop'})
            self.uploading = False
            self.awaiting_text = True   # the hub's "nothing recognised" ends it at once
            self.set_state('thinking')
            self.deadline = time.monotonic() + 8   # back to idle if nothing comes back

    # ---- from the hub ----

    @staticmethod
    def _is_abort_confirmed(msg):
        return msg.get('type') == 'tts' and msg.get('state') == 'stop' and bool(msg.get('interrupted'))

    @staticmethod
    def _is_stale_turn_payload(msg):
        kind, state = msg.get('type'), msg.get('state')
        return kind == 'stt' or (kind == 'tts' and state in ('start', 'sentence_start'))

    def _stale(self, msg):
        """Sent by the hub before it handled our abort (it confirms with "tts stop"): the old turn's
        question or the start of its reply, arriving late. 3 s in case the confirmation got lost."""
        if self.abort_pending is None:
            return False
        if time.monotonic() - self.abort_pending > 3:
            self.abort_pending = None
            return False
        if self._is_abort_confirmed(msg):
            log.info('the hub confirmed the abort after %.0f ms', (time.monotonic() - self.abort_pending) * 1000)
            self.abort_pending = None
            return True   # our own abort: what comes next was already decided
        if self._is_stale_turn_payload(msg):
            log.info('dropped from the interrupted turn: %s %s', msg.get('type'), msg.get('state') or msg.get('text'))
            return True
        return False

    @staticmethod
    def _is_mode_switch_text(text):
        import re as _re
        return bool(_re.search(
            r'(?:切[换到回]|回[到去]?|打开|进入|去).*(?:日常|首页|小麦|网页|gemini|反重力|工作台|pi-?shell)',
            str(text or ''),
            _re.IGNORECASE,
        ))

    def _record_stt_text(self, text):
        if self.speech_end > self.listen_since:
            log.info('recognised %.1f s after the user stopped talking: %s',
                     time.monotonic() - self.speech_end, text)
        else:
            # said before this listening began (right after the wake word, in its backlog):
            # the last time we heard talking belongs to an earlier turn
            log.info('recognised: %s', text)
        # a long sentence the client's deadline closed the mic on is still a spoken question:
        # listen again after its reply too (not after push-to-talk, which never does)
        late = self.awaiting_text and self.listen_mode == 'realtime'
        self.heard = True
        self.awaiting_text = False
        self.recognising = self.vad_ended = False
        self.hub_pending = False
        self.deadline = None
        self.recognised += 1
        self.reply_samples = 0    # an abort before this turn's audio has heard nothing of it
        ui_mode = getattr(self, 'ui_mode', 'daily')
        if ui_mode in ('gemini', 'agy') and not self._is_mode_switch_text(text):
            self.uploading = False
            self.listen_after_reply = False
            self.set_state('idle')
            event_name = 'gemini_voice' if ui_mode == 'gemini' else 'agy_voice'
            self.events.publish(event_name, {'text': text})
            asyncio.create_task(self.abort())
            return
        if late or self.uploading:
            self.uploading = False
            self.listen_after_reply = True
        # on the page right away: asking the hub for its models first took 0.7-2 s
        self.speaker.mark_activity()
        self._apply_turn_speaker(text)
        m = self.question = self.add_message('user', text)
        self.set_state('thinking')
        asyncio.create_task(self._refresh_after_question(m))

    async def _on_stt(self, msg):
        text = (msg.get('text') or '').strip()
        if text.startswith('% '):
            # not speech: the hub's note that the model calls a tool (for the screens of ESP32 boards)
            log.info('the model calls %s', text[2:])
            return
        if self._dictation().active:
            if text:
                self._dictation().append_segment(text, is_final=bool(msg.get('final')))
                self.publish_dictation()
            if msg.get('final'):
                self._dictation_event().set()
            return
        if msg.get('partial'):
            return
        if text:
            self._record_stt_text(text)

    async def _on_vad_empty(self):
        if self._dictation().active:
            self.hub_pending = self.vad_ended = False
            if self._dictation().status == 'committing':
                self._dictation_event().set()
            return
        self.hub_pending = self.vad_ended = False
        log.info('the hub recognised nothing')
        if self.awaiting_text:
            # the mic is closed and this was all we were waiting for ("didn't catch that"
            # after a wake; a follow-up window ends quietly, as when nobody talks in it)
            self.awaiting_text = False
            await self.stop_uploading(missed=not self.heard)
        elif self.recognising:
            # the mic is still open: back to listening
            self.recognising = False
            self.set_state(self.state)

    async def _on_vad(self, msg):
        # VAD events, a feature asked for in our hello. end: the hub decided the user finished and
        # is recognising; empty: it recognised nothing (a cough, too short, only echo)
        state = msg.get('state')
        if state == 'end':
            self.hub_pending = True
            if self.uploading and not self.recognising:
                self.recognising = self.vad_ended = True
                self.set_state(self.state)
        elif state == 'empty':
            await self._on_vad_empty()

    def _on_tts_start(self):
        # The hub says "start" as soon as it has the question; the model is still
        # thinking until the first sentence arrives
        self._wake_listen_pending = False
        self._tts_finished_cleanly = False
        self.mute_audio = False
        self.decoder = None
        self.bot_msg = None
        self.reply_samples = self.reply_packets = self.muted_packets = 0
        self.audio.player.ran_out.clear()
        self.audio.player.late.clear()
        self.deadline = None
        self.set_state('thinking')

    def _take_mic_for_report(self):
        if self.uploading and self.listen_mode == 'realtime' and not self.mute_audio:
            # the hub speaks on its own while we listen (a pending report: no stt, no
            # "tts start" before it). Like any reply, only the wake word interrupts it,
            # and the follow-up window opens after it
            self.uploading = False
            self.listen_after_reply = True
            self.recognising = self.vad_ended = self.hub_pending = False
            self.deadline = None

    def _append_bot_text(self, text):
        if not text or self.mute_audio:
            return
        if self.bot_msg is None:
            self.bot_msg = self.add_message('bot', text)
            self.question = None
        else:
            # the hub sends sentences with their trailing punctuation stripped
            prev = self.bot_msg['text']
            self.bot_msg['text'] = prev + ('' if prev[-1:] in PUNCT else '，') + text
            self.publish_message(self.bot_msg)

    def _on_tts_sentence_start(self, msg):
        self._wake_listen_pending = False
        text = (msg.get('text') or '').strip()
        if self.mute_audio and self.abort_pending is None:
            # the hub confirmed our abort, so this is something new it says on its own: a
            # report (e.g. the interrupted Grok Bot turn finished) sends no "tts start" to unmute
            self.mute_audio = False
        self._take_mic_for_report()
        if not self.mute_audio and self.state != 'speaking':
            self.set_state('speaking')
        self._append_bot_text(text)

    def _log_tts_stop_stats(self):
        player = self.audio.player
        log.info('reply audio: %d packets (%d dropped muted), %.2f s; buffer ran dry %d times (last sample %s); '
                 'speaker callback flags %s', self.reply_packets, self.muted_packets, self.reply_samples / OUT_RATE,
                 len(player.ran_out), ' '.join(f'{v:.3f}' for v in player.ran_out[-8:]),
                 player.late[-8:])
        levels = self.audio.take_echo_levels()
        if levels:
            log.info('echo while it played: mic %s dBFS, cancelled %s, for the wake word %s', *levels)

    def _finalize_tts_stop_state(self, msg):
        # the hub cut the reply off (a newer question); an older hub doesn't say so, but then
        # more than the usual tail is still queued
        if msg.get('interrupted', self.audio.player.buffered() > NORMAL_STOP_TAIL):
            self._tts_finished_cleanly = False
            self.audio.player.trim(0)
            if self.bot_msg:
                self.bot_msg['interrupted'] = True
                self.publish_message(self.bot_msg)
        elif self.question is not None and self.bot_msg is None and not self.mute_audio:
            # over without a word: the model and the hub's spoken apology both failed to reach
            # their servers (no network yet after a boot, an outage); say so on the page
            self._tts_finished_cleanly = False
            log.warning('the turn ended without a reply')
            self.events.publish('toast', {'kind': 'error', 'text': '网络还没连上，稍后再试' if not has_default_route()
                                          else '没收到回答，可能是网络或模型服务连不上，稍后再试'})
        else:
            self._tts_finished_cleanly = True
        self.bot_msg = self.question = None

    def _resume_after_tts_stop(self, music_active=False):
        if music_active:
            self.listen_after_reply = False
            if self.audio.player.buffered() > 0.02:
                asyncio.create_task(self._idle_after_reply())
            else:
                self.set_state('idle')
            return
        if self.listen_after_reply:
            asyncio.create_task(self._listen_after_reply())
        elif self._tts_finished_cleanly and self.audio.player.buffered() > 0.02:
            asyncio.create_task(self._idle_after_reply())
        elif self.uploading:
            self.heard = True
            self.deadline = time.monotonic() + self.cfg['follow_up_seconds']
            self.set_state('listening')
        else:
            self.set_state('idle')

    def _on_tts_stop(self, msg):
        self._log_tts_stop_stats()
        self._wake_listen_pending = False
        self._finalize_tts_stop_state(msg)
        music_active = bool(msg.get('music_active')) or self.music.get('state') == 'playing'
        self._resume_after_tts_stop(music_active=music_active)

    async def _on_tts(self, msg):
        state = msg.get('state')
        if state != 'sentence_start':
            log.info('reply %s (%.1f s queued)', state, self.audio.player.buffered())
        if state == 'start':
            self._on_tts_start()
        elif state == 'sentence_start':
            self._on_tts_sentence_start(msg)
        elif state == 'stop':
            self._on_tts_stop(msg)

    async def _on_mcp(self, msg):
        payload = msg.get('payload') or {}
        reply = await mcp.handle(payload, client=self)
        if reply:
            await self.hub.send({'type': 'mcp', 'payload': reply})
        if payload.get('method') == 'tools/list':
            self.tools_listed.set()

    def _clear_local_threads(self):
        self.threads = {}
        self.bot_msg = self.question = None
        self.events.publish('thread', {'entry': self.view_entry(), 'messages': [], 'reset': True})

    async def _on_json(self, msg):
        self._touch_hub()
        if self._stale(msg):
            return
        kind = msg.get('type')
        handlers = {'stt': self._on_stt, 'vad': self._on_vad, 'tts': self._on_tts, 'mcp': self._on_mcp}
        handler = handlers.get(kind)
        if handler is not None:
            await handler(msg)
        elif kind == 'music':
            self._on_music(msg)
        elif kind == 'chat_history' and msg.get('state') == 'cleared':
            # said "清除聊天记录" and confirmed: the hub has forgotten everything
            self._clear_local_threads()
        elif kind == 'server':
            log.info('server message: %s', msg)

    @staticmethod
    def _default_music_state():
        return {
            'state': 'stopped',
            'title': '',
            'artist': '',
            'album': '',
            'position': 0.0,
            'index': -1,
            'total': 0,
            'can_prev': False,
            'can_next': False,
        }

    def _normalize_music_state(self, msg):
        base = self._default_music_state()
        if isinstance(msg, dict):
            state = str(msg.get('state') or 'stopped').lower()
            base['state'] = state if state in ('idle', 'playing', 'paused', 'stopped') else 'stopped'
            base['title'] = str(msg.get('title') or '')
            base['artist'] = str(msg.get('artist') or '')
            base['album'] = str(msg.get('album') or '')
            try:
                base['position'] = max(0.0, float(msg.get('position') or 0.0))
            except (TypeError, ValueError):
                base['position'] = 0.0
            try:
                base['index'] = int(msg.get('index', -1))
            except (TypeError, ValueError):
                base['index'] = -1
            try:
                base['total'] = max(0, int(msg.get('total') or 0))
            except (TypeError, ValueError):
                base['total'] = 0
            base['can_prev'] = bool(msg.get('can_prev'))
            base['can_next'] = bool(msg.get('can_next'))
        return base

    def _on_music(self, msg):
        nxt = self._normalize_music_state(msg)
        self.music = nxt
        if nxt['state'] in ('stopped', 'paused'):
            self.audio.player.trim(0)
            if self.state == 'speaking' and self.bot_msg is None:
                self.set_state('idle')
        self.events.publish('music', dict(nxt))

    async def music_control(self, action):
        act = str(action or '').strip().lower()
        if act == 'previous':
            act = 'prev'
        if act not in ('pause', 'resume', 'toggle', 'stop', 'next', 'prev'):
            raise ValueError(f'unsupported music action: {action}')
        if act in ('stop', 'pause'):
            self.audio.player.trim(0)
            optimistic = dict(self.music)
            optimistic['state'] = 'stopped' if act == 'stop' else 'paused'
            self.music = optimistic
            self.events.publish('music', dict(optimistic))
        sent = await self.hub.send({'type': 'music', 'action': act})
        if not sent and act == 'stop':
            self.music = self._default_music_state()
            self.events.publish('music', dict(self.music))
        return {'ok': bool(sent) or act == 'stop', 'music': dict(self.music)}

    async def _refresh_after_question(self, m):
        """The hub may have switched models for this question (called one by name, or changed in its
        admin page): move the question, and anything said after it, to that model's thread."""
        old = m['entry']
        await self.refresh_models()
        thread = self.threads.get(old, [])
        if self.entry == old or m not in thread:
            return
        moved = thread[thread.index(m):]
        del thread[thread.index(m):]
        for x in moved:
            x['entry'] = self.entry
        self.threads.setdefault(self.entry, []).extend(moved)
        self.events.publish('thread', {'entry': self.entry, 'messages': self.threads[self.entry]})

    def _reply_drain_deadline(self, give_up):
        buffered = max(0.0, float(self.audio.player.buffered()))
        return max(give_up, time.monotonic() + buffered + AFTER_REPLY_DRAIN + 1.0)

    def _still_draining_reply(self, deadline):
        if self.abort_pending is not None or self.state != 'speaking':
            return False
        return self.audio.player.buffered() > 0.02 and time.monotonic() < deadline

    async def _drain_player_buffer(self, give_up):
        deadline = self._reply_drain_deadline(give_up)
        while self._still_draining_reply(deadline):
            await asyncio.sleep(0.02)

    async def _drain_speaker_tail(self, give_up):
        while (self.listen_after_reply and self.hub.connected
               and self.audio.player.last_sound > 0
               and time.monotonic() - self.audio.player.last_sound < AFTER_REPLY_DRAIN
               and time.monotonic() < give_up):
            await asyncio.sleep(0.02)

    def _finish_reply_state(self):
        if self.uploading:
            self.heard = True
            self.deadline = time.monotonic() + self.cfg['follow_up_seconds']
            self.set_state('listening')
        else:
            self.set_state('idle')

    async def _idle_after_reply(self):
        epoch = self._session_epoch()
        await self._drain_player_buffer(time.monotonic() + 3)
        if self._session_stale(epoch) or self.state != 'speaking':
            return
        self._finish_reply_state()

    async def _listen_after_reply(self):
        """Reopen the mic for a follow-up once the last of the reply has been played (uploading
        earlier would send the hub its tail)."""
        epoch = self._session_epoch()
        give_up = time.monotonic() + 3
        await self._drain_player_buffer(give_up)
        await self._drain_speaker_tail(give_up)
        if not self.listen_after_reply or not self.hub.connected or self._session_stale(epoch):
            return   # woken, aborted or ended meanwhile: that already decided what comes next
        self.listen_after_reply = False
        if not self.keys.mic_on:
            # switched off during the reply: nothing would be heard, don't show "listening"
            self._after_wake_greeting = False
            self.set_state('idle')
            return
        was_wake_greeting = getattr(self, '_after_wake_greeting', False)
        recognised = self.recognised
        if not await self.start_listening('realtime', epoch):
            self._after_wake_greeting = False
            return
        if self.recognised != recognised:
            # the hub cut this reply off for a newer question that arrived while we reopened
            self._after_wake_greeting = False
            self.uploading, self.listen_after_reply = False, True
            self.set_state('thinking')
            return
        self._after_wake_greeting = False
        self.heard = not was_wake_greeting
        self.deadline = time.monotonic() + self.cfg['follow_up_seconds']

    def _sync_speaking_on_audio(self, mono):
        if (not len(mono) or self.state == 'speaking' or not self.hub.connected
                or self.abort_pending is not None or float(np.max(np.abs(mono))) <= 1e-5):
            return
        if self.music.get('state') == 'playing' and self.bot_msg is None and self.question is None:
            return
        self._wake_listen_pending = False
        if self.uploading and self.listen_mode == 'realtime':
            self.uploading = False
            self.listen_after_reply = True
            self.recognising = self.vad_ended = self.hub_pending = False
            self.deadline = None
        self.set_state('speaking')
        out_rms = float(np.sqrt(np.mean(mono * mono)))
        self.events.publish('level', {'mic': round(self.audio.mic_level, 4),
                                      'out': round(out_rms, 4)})

    def _on_audio(self, packet):
        self._touch_hub()
        if self.mute_audio:
            self.muted_packets += 1
            return
        if self.decoder is None:
            # Opus decodes to any rate whatever it was encoded at: straight to the output rate
            self.decoder = Decoder(OUT_RATE, 1)
        try:
            mono = self.decoder.decode(packet)
            self.reply_samples += len(mono)
            self.reply_packets += 1
            self._sync_speaking_on_audio(mono)
            self.audio.player.push(np.repeat(mono[:, None], 2, axis=1))
        except Exception:
            log.exception('cannot decode reply audio')

    async def _recover_wake_listen(self, epoch=None):
        if not await self.ensure_connected(epoch):
            self._idle_if_active(epoch)
            return
        if not getattr(self, '_wake_recovered', False):
            return
        if await self.start_listening('realtime', epoch):
            self.heard = False
            self.deadline = time.monotonic() + self.cfg['follow_up_seconds']
            return
        self._idle_if_active(epoch)

    def _should_play_bye(self, recover):
        if recover or getattr(self, 'powering_off', False):
            return False
        if getattr(self, '_client_ended', False):
            return True
        close_reason = getattr(self.hub, 'close_reason', None)
        return not (getattr(self, '_tts_finished_cleanly', False) and close_reason != 'error')

    def _just_woke(self):
        return (self.uploading and getattr(self, 'listen_mode', None) == 'realtime') or bool(
            getattr(self, '_wake_listen_pending', False)
        )

    def _should_recover_wake(self):
        if getattr(self, '_wake_recovered', False) or getattr(self, 'powering_off', False):
            return False
        keys = getattr(self, 'keys', None)
        if keys is not None and not keys.mic_on:
            return False
        if not self._just_woke() or self.heard or self.recognising or self.awaiting_text:
            return False
        return (time.monotonic() - self.listen_since) < WAKE_RECOVER_WINDOW

    def _reset_on_closed(self):
        self.uploading = False
        self.vad_ended = False
        self.abort_pending = self.question = None
        self.listen_after_reply = False
        self._clear_wake_flags()
        self._reset_reply_flags()
        self.deadline = None
        self.awaiting_text = False
        self.mute_audio = False
        self.bot_msg = None
        self.entry = None
        self._speaker_locked_in_session = False
        self._speaker_manual_idle_until = 0.0
        if self._dictation().active:
            self._dictation().cancel()
            self._dictation_event().set()
            self.publish_dictation()
        if self.music.get('state') in ('playing', 'paused'):
            self.music = self._default_music_state()
            self.events.publish('music', dict(self.music))

    async def _on_closed(self):
        # the conversation is over (the hub's idle timeout, an exit word, the end button)
        recover = self._should_recover_wake()
        if self._should_play_bye(recover):
            self.play('bye')
        self._reset_on_closed()
        if recover:
            log.info('hub closed right after wake: reconnecting cleanly')
            self._wake_recovered = True
            self.set_state('connecting')
            asyncio.create_task(self._recover_wake_listen(self._session_epoch()))
            return
        self.set_state('idle')
        self.events.publish('thread', {'entry': self.view_entry(), 'messages': self.threads.get(self.view_entry(), [])})
        # the hub's copy has interrupted replies cut to what was heard: show that one
        asyncio.create_task(self.load_history())

    # ---- conversation threads (one per model, like the hub keeps them) ----

    def add_message(self, role, text):
        entry = self.view_entry()
        if entry != self.entry:
            self.entry = entry
            self.events.publish('thread', {'entry': entry, 'messages': self.threads.get(entry, [])})
        self._seq += 1
        m = {'id': self._seq, 'role': role, 'text': text, 'time': time.time(), 'entry': entry}
        self.threads.setdefault(entry, []).append(m)
        del self.threads[entry][:-200]
        self.publish_message(m)
        return m

    def publish_message(self, m):
        self.events.publish('message', m)

    def _apply_loaded_history(self, data):
        if not data.get('ok') or self.hub.connected:
            return
        self.threads = {entry: [{'id': f"h{m['id']}", 'role': m['role'], 'text': m['text'], 'time': m['time'],
                                 'entry': entry, **({'interrupted': True} if m.get('interrupted') else {})}
                                for m in items]
                        for entry, items in (data.get('models') or {}).items()}
        self.history_loaded = True
        self.events.publish('thread', {'entry': self.view_entry(), 'messages': self.threads.get(self.view_entry(), []),
                                       'reset': True})

    async def load_history(self):
        """Show the recent part of the conversations the hub saved. Not while connected: this
        connection's messages are being added then (it reloads once the connection closes)."""
        if self.hub.connected:
            return
        try:
            data = await self._hub_http('/kiosk/chat/history?' + urllib.parse.urlencode(
                {'device': self.cfg['device_id'], 'limit': HISTORY_LIMIT}))
        except (aiohttp.ClientError, OSError, TimeoutError, ValueError, RuntimeError):
            return   # the hub is down or too old to keep conversations
        self._apply_loaded_history(data)

    async def _is_update_busy(self):
        job = update.read().get('job') or {}
        return isinstance(job, dict) and job.get('state') in UPDATE_BUSY and await self._update_running()

    async def power_off(self):
        """The settings' 关机: end any conversation and halt, so the power can be unplugged without
        leaving /boot (ext2, mounted read-write) to be repaired on the next boot."""
        if self.powering_off:
            return {'ok': True}   # a second tap while the first one is still on its way
        if await self._is_update_busy():
            return {'ok': False, 'error': '正在更新，更新完再关机'}
        self.powering_off = True
        self._cancel_session()
        self.events.publish('power', {'state': 'off'})   # cover the page before ending a conversation (up to 3 s)
        await (self.end() if self.hub.connected else asyncio.sleep(0))
        if not self.hub.connected:
            self.set_state('idle')
        asyncio.create_task(self._halt())
        return {'ok': True}

    async def _update_running(self):
        """The status file can be left saying "downloading" when the updater was killed (its 3 h limit).
        Both units are oneshot: while they run they are "activating", which is-active's exit code
        doesn't count as running, so read the states it prints."""
        try:
            p = await asyncio.create_subprocess_exec('systemctl', 'is-active', *UPDATE_UNITS,
                                                     stdout=asyncio.subprocess.PIPE)
            out, _ = await p.communicate()
        except OSError:
            return True
        return any(s in ('active', 'activating', 'reloading', 'deactivating') for s in out.decode().split())

    async def _halt(self):
        await asyncio.sleep(HALT_AFTER)
        log.info('halting the system (关机 in the settings)')
        try:
            p = await asyncio.create_subprocess_exec(*HALT, stdout=asyncio.subprocess.DEVNULL,
                                                     stderr=asyncio.subprocess.PIPE)
            _, err = await p.communicate()
            failed = p.returncode != 0 and (err.decode(errors='replace').strip() or f'exit {p.returncode}')
        except OSError as e:
            failed = str(e)
        if failed:
            log.error('cannot halt: %s', failed)
            self.powering_off = False
            self.events.publish('power', {'state': 'failed'})
            self.events.publish('toast', {'kind': 'error', 'text': '没能关机，请稍后再试'})

    async def clear_history(self, memory_only=False):
        """Clear every model's conversation on the hub (and the page). memory_only: just the summary
        the hub made of the older part, the messages stay."""
        try:
            result = await self._hub_http('/kiosk/chat/clear', {'device': self.cfg['device_id'],
                                                                'memory_only': bool(memory_only)})
        except (aiohttp.ClientError, OSError, TimeoutError, ValueError, RuntimeError) as e:
            log.warning('cannot clear the chat history: %s', e)
            return {'ok': False, 'error': '连不上小智网关'}
        if result.get('ok') and not memory_only:
            self._clear_local_threads()
        return result

    # ---- sleep hours ----

    def _apply_sleep(self):
        self.sleeping = sleep.active(self.sleep)
        if not self.sleeping:
            self.bright_in_sleep = False
        self.screen.dim(self.sleeping and not self.bright_in_sleep)

    # ---- speaker recognition & role personalization ----

    async def _notify_speaker(self):
        self.events.publish('state', self.status())
        if self.hub.connected:
            await self.hub.send({'type': 'speaker', 'speaker': self.speaker.role, 'label': self.speaker.label()})

    def _is_speaker_locked(self):
        if (
            self._speaker_locked_in_session
            and self._speaker_manual_idle_until
            and time.monotonic() > self._speaker_manual_idle_until
        ):
            self._speaker_locked_in_session = False
            self._speaker_manual_idle_until = 0.0
        return self._speaker_locked_in_session

    def _sync_dictation_role_guard(self):
        if LongDictationManager.is_allowed(self.speaker.role):
            return
        mgr = self._dictation()
        if mgr.active:
            asyncio.create_task(self.cancel_dictation(disable=True, reason='role_changed'))
        elif mgr.on_role_changed(self.speaker.role):
            self.publish_dictation()

    def _apply_turn_speaker(self, text):
        cmd_role = self.speaker.apply_command(text)
        if cmd_role:
            self._speaker_locked_in_session = True
            self._speaker_manual_idle_until = 0.0
            self._turn_audio.clear()
            self._turn_audio_samples = 0
            self._sync_dictation_role_guard()
            asyncio.create_task(self._notify_speaker())
            return
        if self._is_speaker_locked():
            self._turn_audio.clear()
            self._turn_audio_samples = 0
            return
        if self._turn_audio:
            clip = np.concatenate(self._turn_audio)
            self._turn_audio.clear()
            self._turn_audio_samples = 0
            asyncio.create_task(self._identify_speaker_audio(clip))

    async def _apply_identified_role(self, prev, role, score):
        if not role or self._is_speaker_locked():
            return
        log.info('speaker identified: %s (score=%.3f)', role, score)
        changed = self.speaker.select(role, source='voiceprint')
        if role != prev or changed:
            self._sync_dictation_role_guard()
            await self._notify_speaker()

    async def _identify_speaker_audio(self, samples):
        if self._is_speaker_locked():
            return
        loop = asyncio.get_running_loop()
        prev = self.speaker.role
        role, score = await loop.run_in_executor(
            None, lambda: self.speaker.identify_audio(samples, allow_single=True, apply=False),
        )
        await self._apply_identified_role(prev, role, score)

    async def _finish_enroll(self):
        loop = asyncio.get_running_loop()
        res = await loop.run_in_executor(None, self.speaker.finalize_enroll)
        if res.get('ok'):
            self.events.publish('toast', {'kind': 'info', 'text': f"已记住{res['label']}的声音啦"})
            await self._notify_speaker()
        else:
            self.events.publish('toast', {'kind': 'error', 'text': res.get('error', '录制失败')})
            self.events.publish('state', self.status())

    async def select_speaker(self, role, source='manual'):
        self.speaker.mark_activity()
        self._speaker_locked_in_session = True
        self._speaker_manual_idle_until = 0.0 if self.hub.connected or source == 'mcp' else (time.monotonic() + 120.0)
        self.speaker.select(role, source=source)
        if not LongDictationManager.is_allowed(self.speaker.role):
            if self._dictation().active:
                await self.cancel_dictation(disable=True, reason='role_changed')
            elif self._dictation().on_role_changed(self.speaker.role):
                self.publish_dictation()
        else:
            self.publish_dictation()
        await self._notify_speaker()
        return self.speaker.view()

    def start_speaker_enroll(self, role):
        view = self.speaker.start_enroll(role)
        self.events.publish('state', self.status())
        return view

    def cancel_speaker_enroll(self):
        had = self.speaker.cancel_enroll()
        if had:
            self.events.publish('state', self.status())
        return had

    def delete_speaker_voiceprint(self, role):
        existed = self.speaker.delete_voiceprint(role)
        self.events.publish('state', self.status())
        return existed

    def set_speaker_auto_greet(self, enabled):
        val = self.speaker.set_auto_greet(enabled)
        self.events.publish('state', self.status())
        return val

    async def _play_idle_wav(self, wav, gain, max_seconds):
        x = load_wav(io.BytesIO(wav)) * gain
        self.audio.player.push(x)
        wait_until = time.monotonic() + min(max_seconds, len(x) / OUT_RATE + 0.4)
        while time.monotonic() < wait_until and self.state == 'idle' and not self.ring:
            await asyncio.sleep(0.1)

    def _can_play_ambient_greeting(self, wav):
        return self._ensure_peripheral_coordinator().can_play_ambient_greeting(wav)

    async def _greet_ambient_crab(self, score):
        if not self._is_ambient_ready() or score < speaker_id.AMBIENT_THRESHOLD:
            return
        log.info('ambient crab detected (score=%.3f): greeting', score)
        greet_text = '小螃蟹来啦，有什么想跟小麦聊的吗？'
        self.speaker.select('crab', source='ambient')
        self._sync_dictation_role_guard()
        self.speaker.mark_greeted(greet_text)
        self.screen.poke()
        await self._notify_speaker()
        wav = await self._speech(greet_text, speaker='crab')
        if self._can_play_ambient_greeting(wav):
            await self._play_idle_wav(wav, 0.78, 6.0)

    async def _handle_ambient_segment(self, seg):
        try:
            loop = asyncio.get_running_loop()
            ok, score = await loop.run_in_executor(None, self.speaker.check_ambient_crab, seg)
            if ok and score >= speaker_id.AMBIENT_THRESHOLD:
                await self._greet_ambient_crab(score)
            else:
                self._ensure_peripheral_coordinator().suppress_ambient(speaker_id.AMBIENT_TV_SUPPRESS_SECONDS)
        except Exception:
            log.exception('ambient crab greeting failed')
        finally:
            self.speaker.clear_greeting()
            self._ambient_busy = False
            self.events.publish('state', self.status())

    async def set_sleep(self, **changes):
        """Change the sleep setting (page or voice); raises ValueError for a bad time."""
        self.sleep = sleep.normalize(self.sleep, changes)
        config.save(sleep=self.sleep)
        log.info('sleep setting: %s', self.sleep)
        self._apply_sleep()
        self.set_state(self.state)
        await self.poll_reports()     # tell the hub now, not at the next poll
        return {**self.sleep, 'active': self.sleeping}

    # ---- screen brightness (the blanker sets the backlight: device.Screen, idle-blanker.py) ----

    def brightness(self):
        """level: the screen's 0-100 now (the dim level while the sleep hours dim it, unless the
        user's is darker); dimmed: held dim for the sleep hours."""
        level, dimmed = self.screen.level, self.screen.dimmed
        return {'level': min(level, DIM_LEVEL) if dimmed else level, 'dimmed': dimmed}

    async def set_brightness(self, level=None, change=None):
        """Page or voice: level (0-100) or change (relative, from the level now). A level set in
        the sleep hours is kept until they end."""
        if level is None:
            if change is None:
                raise ValueError('level or change is needed')
            level = self.brightness()['level'] + int(change)
        self.screen.brightness(max(0, min(100, int(level))))
        self.bright_in_sleep = self.sleeping
        config.save(brightness=self.screen.level)
        self._apply_sleep()
        log.info('brightness: %s', self.screen.level)
        self.set_state(self.state)
        return self.brightness()

    # ---- auto screen-off (the blanker blanks: device.Screen, idle-blanker.py) ----

    def _screen_off_seconds(self):
        return self.screen_off['minutes'] * 60 if self.screen_off['enabled'] else 0

    async def set_screen_off(self, **changes):
        """Page: enabled and/or minutes (one of device.SCREEN_OFF_MINUTES); raises ValueError."""
        self.screen_off = normalize_screen_off(self.screen_off, changes)
        config.save(screen_off=self.screen_off)
        self.screen.blank_after(self._screen_off_seconds())
        log.info('screen-off: %s', self.screen_off)
        self.set_state(self.state)
        return self.screen_off

    # ---- reports (the hub's local-only /kiosk/reports endpoint) ----

    def _seen_antigravity_store_path(self):
        explicit = getattr(self, '_seen_antigravity_path', None)
        if explicit is not None:
            return Path(explicit)
        return DEFAULT_SEEN_STORE_PATH

    def _ensure_antigravity_notify(self) -> AntigravityNotifyCoordinator:
        coord = self.__dict__.get('_antigravity_notify')
        if coord is None:
            coord = AntigravityNotifyCoordinator(
                store_path=self._seen_antigravity_store_path,
                publish_event=lambda event, payload: self.events.publish(event, payload),
                wake_screen_fn=lambda: self.screen.poke(),
                ack_fn=self._ack_antigravity_notify,
                play_sound_fn=lambda name: self.play(name),
                play_wav_fn=lambda wav, gain, max_seconds: self._play_idle_wav(wav, gain, max_seconds),
                synth_fn=lambda text: self._speech(text, speaker=self.speaker.role),
                is_idle_fn=self._air_speech_idle,
            )
            self.__dict__['_antigravity_notify'] = coord
        return coord

    @property
    def _seen_antigravity_ids(self):
        return self._ensure_antigravity_notify().seen_ids

    @_seen_antigravity_ids.setter
    def _seen_antigravity_ids(self, value):
        self._ensure_antigravity_notify().seen_ids = value

    async def _ack_antigravity_notify(self, event_id):
        try:
            await self._hub_http('/kiosk/reports', {
                'device': self.cfg['device_id'],
                'quiet': self.sleeping,
                'play': False,
                'ack_event_id': event_id,
            })
            log.info('antigravity notify ack_event_id=%s ok', event_id)
            return True
        except (aiohttp.ClientError, OSError, TimeoutError, ValueError, RuntimeError) as e:
            log.warning('antigravity notify ack failed (%s): %s', event_id, e)
            return False

    async def _apply_report_response(self, data):
        self.hub_seen = time.monotonic()
        coord = self._ensure_antigravity_notify()
        count, notify = coord.extract_notify_info(data)
        new = count > self.reports
        if count != self.reports:
            self.reports = count
            self.set_state(self.state)
        if new:
            self._on_new_report()
        await coord.handle_report_data(data, notify)

    async def poll_reports(self, play=False):
        try:
            data = await self._hub_http('/kiosk/reports', {'device': self.cfg['device_id'],
                                                           'quiet': self.sleeping, 'play': play})
        except (aiohttp.ClientError, OSError, TimeoutError, ValueError, RuntimeError):
            return None
        await self._apply_report_response(data)
        return data

    def _on_new_report(self):
        if self.sleeping:
            # just light the screen with the notice; it blanks again after the user's screen-off
            self.screen.poke()
        elif self.state == 'idle' and not self.hub.connected and not self.ring:
            # connected and idle, the hub reads it by itself
            self.play('report')
            asyncio.create_task(self.play_reports())

    async def play_reports(self):
        """Have the hub read the pending reports now (also in the sleep hours: the user asked)."""
        epoch = self._session_epoch()
        self.screen.poke()
        if not await self.ensure_connected(epoch):
            return
        if self.state == 'connecting':
            self.set_state('idle')
        # a fresh connection gets them from the hub itself after its greeting delay (~6 s)
        await self.poll_reports(play=True)

    async def _report_step(self):
        if sleep.active(self.sleep) != self.sleeping:
            self._apply_sleep()
            log.info('sleep hours %s', 'begin' if self.sleeping else 'end')
            self.set_state(self.state)
        await self.poll_reports()

    async def _report_poller(self):
        while True:
            await self._report_step()
            await asyncio.sleep(REPORT_POLL)

    # ---- Daikin air quality monitor (air.py / peripheral_coordinator.py) ----

    @staticmethod
    def _air_core_view(view):
        return PeripheralCoordinator.air_core_view(view)

    def _air_speech_idle(self):
        return self._ensure_peripheral_coordinator().is_speech_idle()

    async def _play_air_speech(self, text, proactive=True):
        return await self._ensure_peripheral_coordinator().play_air_speech(text, proactive=proactive)

    async def _deliver_air_alert(self, alert):
        return await self._ensure_peripheral_coordinator().deliver_air_alert(alert)

    async def _air_step(self, prev_core):
        return await self._ensure_peripheral_coordinator().air_step(prev_core)

    async def _air_loop(self):
        await self._ensure_peripheral_coordinator().run_air_loop()

    def set_air_settings(self, proactive_voice=None, host=None):
        return self._ensure_peripheral_coordinator().set_air_settings(proactive_voice=proactive_voice, host=host)

    async def speak_air_now(self):
        return await self._ensure_peripheral_coordinator().speak_air_now()

    # ---- volume: the device's (keys, voice, the page) and the alarms' own ----

    async def device_volume(self):
        """The device volume, also while a ring has the speaker at the alarm volume."""
        if self.held_volume is not None:
            return self.held_volume
        volume = await mcp.get_volume()
        if volume is not None:
            self.volume = volume
        return volume

    async def set_volume(self, volume, source='page'):
        """The device volume (page, voice, keys). While a ring or a preview has the speaker, it is what
        comes back afterwards."""
        async with self.volume_lock:
            volume = await self._apply_volume(volume)
        self.events.publish('volume', {'volume': volume, 'source': source})
        return volume

    async def _apply_volume(self, volume):
        """set_volume under volume_lock."""
        volume = max(0, min(100, int(volume)))
        if self.held_volume is not None:
            self.held_volume = volume
            self._write_ring_state()
        else:
            await mcp.set_volume(volume)
        self.volume = volume
        return volume

    async def volume_step(self, delta):
        """A volume key. Key repeat fires every ~100 ms: one change at a time, each from the current
        volume. While an alarm rings only that ring is louder or quieter: the alarm volume setting and
        the device volume (put back when it stops) stay."""
        if self.ring:
            async with self.volume_lock:
                if not self.ring:
                    return
                self.ring['volume'] = max(0, min(100, self.ring['volume'] + delta))
                if self.held_volume is not None:
                    await mcp.set_volume(self.ring['volume'])
                # else the ring hasn't switched the speaker yet: it will, to this volume (_hold_speaker)
            self.events.publish('volume', {'volume': self.ring['volume'], 'source': 'key', 'ring': True})
            return
        async with self.volume_lock:   # read and write as one step, or two quick presses make one
            current = self.held_volume if self.held_volume is not None else await mcp.get_volume()
            if current is None:
                return
            volume = await self._apply_volume(current + delta)
        self.events.publish('volume', {'volume': volume, 'source': 'key'})

    def _ring_state_path(self):
        return self.alarms.dir / 'ring.json'

    def _write_ring_state(self):
        try:
            alarms.write_atomic(self._ring_state_path(), json.dumps({'volume': self.held_volume}).encode())
        except OSError as e:
            log.warning('cannot save the volume to put back: %s', e)

    async def _hold_speaker(self, level):
        """Switch the speaker to `level` (or level() read under the lock: a ring's volume the keys may
        have changed meanwhile) for a ring or a preview; the device volume is saved first, so that a
        crash or a power cut in between still gets it back (_restore_volume)."""
        async with self.volume_lock:
            level = level() if callable(level) else level
            if self.held_volume is None:
                before = await mcp.get_volume()
                self.held_volume = before if before is not None else self.volume
                if self.held_volume is not None:
                    self._write_ring_state()
            await mcp.set_volume(level)

    async def _release_speaker(self):
        async with self.volume_lock:
            if self.held_volume is None:
                return
            volume, self.held_volume = self.held_volume, None
            await mcp.set_volume(volume)
            self.volume = volume
            try:
                self._ring_state_path().unlink()
            except FileNotFoundError:
                pass

    async def _restore_volume(self):
        """At start: a ring that never ended (the client crashed, the power was cut) left the speaker at
        the alarm volume. Put the device volume back."""
        path = self._ring_state_path()
        try:
            before = json.loads(path.read_text())['volume']
        except FileNotFoundError:
            before = None
        except (ValueError, KeyError, TypeError):
            log.warning('%s is unreadable', path)
            before = None
        if isinstance(before, (int, float)) and not isinstance(before, bool):
            log.info('the last ring did not end: volume back to %d', before)
            await mcp.set_volume(before)
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        await self.device_volume()

    async def set_alarm_volume(self, volume=None, change=None):
        """Page or voice: volume (0-100) or change (from the alarm volume now)."""
        if volume is None:
            if change is None:
                raise ValueError('volume or change is needed')
            volume = self.alarm_volume + int(change)
        self.alarm_volume = max(0, min(100, int(volume)))
        config.save(alarm_volume=self.alarm_volume)
        log.info('alarm volume: %d', self.alarm_volume)
        self.publish_alarms()
        return self.alarm_volume

    def set_alarm_tone(self, name):
        if name not in alarms.TONES:
            raise ValueError(f'tone must be one of {list(alarms.TONES)}')
        self.alarm_tone = name
        config.save(alarm_tone=name)
        self.publish_alarms()
        return name

    async def preview_tone(self, name):
        """The settings' 试听: one phrase of the tone at the alarm volume."""
        if name not in alarms.TONES:
            raise ValueError(f'tone must be one of {list(alarms.TONES)}')
        if self.ring:
            return
        # cancel the old one now (a task cancelled before it first runs never would) and let the new
        # one wait for it to put the volume back
        previous = self.preview
        if previous:
            previous.cancel()
        self.preview = asyncio.create_task(self._play_preview(name, previous))

    async def _play_preview(self, name, previous=None):
        if previous and not previous.done():
            await asyncio.wait([previous])   # not `await previous`: a cancel of this one must still stop it
        sound = alarms.tone(name)
        n = min(len(sound) - int(OUT_RATE * alarms.TONE_GAP), int(OUT_RATE * PREVIEW_SECONDS))
        sound = sound[:n].copy()                       # a piece: only its first seconds, faded out
        fade = min(n, int(OUT_RATE * 0.6))
        sound[n - fade:] *= np.linspace(1, 0, fade, dtype=np.float32)[:, None]
        try:
            await self._hold_speaker(self.alarm_volume)
            self.audio.player.push(sound)
            await asyncio.sleep(n / OUT_RATE + 0.1)
        finally:
            self.audio.player.trim(0)
            # cancelled (another tap, the settings closed, a ring) halfway through putting the volume
            # back would leave the speaker at the alarm volume: let it finish
            await asyncio.shield(self._release_speaker())

    async def _stop_preview(self):
        task, self.preview = self.preview, None
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            async with self.volume_lock:
                pass   # its shielded _release_speaker has put the volume back

    # ---- countdowns, alarms and reminders (alarms.py) ----

    # ---- Bluetooth speaker (bt.py / peripheral_coordinator.py) ----

    def background_target(self):
        return self._ensure_peripheral_coordinator().background_target()

    async def _bluetooth_step(self, paused_for):
        return await self._ensure_peripheral_coordinator().bluetooth_step(paused_for)

    async def _bluetooth_loop(self):
        await self._ensure_peripheral_coordinator().run_bluetooth_loop()

    async def bluetooth(self, enabled=None, window=None, remove=None, disconnect=None):
        return await self._ensure_peripheral_coordinator().bluetooth_control(
            enabled=enabled, window=window, remove=remove, disconnect=disconnect,
        )

    # ---- countdowns, alarms and reminders (alarms.py / alarm_coordinator.py) ----

    def alarm_view(self):
        return self._ensure_alarm_coordinator().alarm_view()

    def publish_alarms(self):
        self._ensure_alarm_coordinator().publish_alarms()

    async def create_alarm(self, kind, label='', say='', repeat=None, **when):
        return await self._ensure_alarm_coordinator().create_alarm(kind, label, say, repeat, **when)

    async def delete_alarm(self, item_id):
        return await self._ensure_alarm_coordinator().delete_alarm(item_id)

    async def snooze_alarm(self, minutes=alarms.SNOOZE_MINUTES):
        return await self._ensure_alarm_coordinator().snooze_alarm(minutes)

    def clear_missed(self):
        self._ensure_alarm_coordinator().clear_missed()

    async def _speech(self, text, speaker=None):
        try:
            body = {'text': text}
            if speaker:
                body['speaker'] = speaker
            async with (
                aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=TTS_TIMEOUT)) as s,
                s.post(self.cfg['hub_http'] + '/kiosk/tts', json=body) as r,
            ):
                if r.status == 200:
                    return await r.read()
                log.warning('the hub did not synthesise %r: %s %s', text, r.status, await r.text())
        except (aiohttp.ClientError, OSError, TimeoutError, ValueError, RuntimeError) as e:
            log.warning('the hub did not synthesise %r: %s', text, e)
        return None

    async def _alarm_step(self, now, last_tidy):
        return await self._ensure_alarm_coordinator().step(now, last_tidy, tick_fn=self._alarm_tick)

    async def _alarm_loop(self):
        await self._ensure_alarm_coordinator().run_loop()

    async def _alarm_tick(self, now):
        await self._ensure_alarm_coordinator().tick(now)

    async def stop_alarm(self):
        return await self._ensure_alarm_coordinator().stop_alarm()

    # ---- models (the hub's local-only /kiosk/llm endpoints) ----

    async def _hub_http(self, path, body=None, timeout=15):
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as s:
            if body is None:
                async with s.get(self.cfg['hub_http'] + path) as r:
                    return await r.json(content_type=None)
            async with s.post(self.cfg['hub_http'] + path, json=body) as r:
                return await r.json(content_type=None)

    async def switch_mode(self, mode):
        target = str(mode or '').strip().lower()
        if target not in ('daily', 'gemini', 'agy'):
            raise ValueError(f'unsupported mode: {mode}')
        self.ui_mode = target
        self.events.publish('mode_switch', {'mode': target})
        return {'mode': target}

    def _ensure_gemini_tts(self) -> GeminiSpeechCoordinator:
        coord = self.__dict__.get('_gemini_tts')
        if coord is None:
            coord = GeminiSpeechCoordinator(
                synth_fn=lambda text, speaker=None: self._speech(text, speaker=speaker),
                play_chunk_fn=self._play_gemini_chunk,
                stop_audio_fn=lambda: self.audio.player.trim(0),
                publish_event=lambda name, payload: self.events.publish(name, payload),
                get_speaker_role=lambda: getattr(self.speaker, 'role', None),
                wake_screen_fn=lambda: self.screen.poke(),
                is_blocked_fn=lambda: bool(self.ring or self.state != 'idle'),
            )
            self.__dict__['_gemini_tts'] = coord
        return coord

    async def _play_gemini_chunk(self, wav: bytes, stop_event: asyncio.Event) -> None:
        x = load_wav(io.BytesIO(wav)) * DEFAULT_GEMINI_SPEECH_GAIN
        self.audio.player.push(x)
        wait_until = time.monotonic() + min(DEFAULT_GEMINI_CHUNK_MAX_SECONDS, len(x) / OUT_RATE + 0.4)
        while (time.monotonic() < wait_until
               and not stop_event.is_set()
               and self.state == 'idle'
               and not self.ring):
            await asyncio.sleep(0.05)

    async def gemini_speak(self, text: str) -> dict:
        return await self._ensure_gemini_tts().speak(text)

    async def gemini_speak_stop(self, reason: str = 'user') -> dict:
        coord = self.__dict__.get('_gemini_tts')
        if coord is None:
            return {'ok': True, 'state': 'idle', 'reason': reason}
        return await coord.stop(reason=reason)

    def gemini_speak_status(self) -> dict:
        coord = self.__dict__.get('_gemini_tts')
        if coord is None:
            return {'state': 'idle', 'chunk': 0, 'total': 0, 'session_id': 0}
        return coord.status()

    async def gemini_chat(self, messages, model=None):
        payload = {'messages': messages, 'device': self.cfg.get('device_id', '')}
        if model:
            payload['model'] = str(model)
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=70)) as s:
            async with s.post(self.cfg['hub_http'] + '/kiosk/gemini/chat', json=payload) as r:
                data = await r.json(content_type=None)
                return r.status, data if isinstance(data, dict) else {'ok': False, 'error': '网关返回格式异常'}

    async def refresh_models(self):
        """Ask the hub for its models; False when it didn't answer (down, or still starting)."""
        try:
            data = await self._hub_http('/kiosk/llm?' + urllib.parse.urlencode({'device': self.cfg['device_id']}))
        except (aiohttp.ClientError, OSError, TimeoutError, ValueError, RuntimeError):
            return False
        self._apply_models(data)
        return True

    def _apply_models(self, data):
        options = [describe(o) for o in data.get('options', [])]
        models = {'current': next((o for o in options if o['entry'] == data.get('selected')), None),
                  'options': options}
        if models != self.models:
            self.models = models
            self.events.publish('model', models)
            if self.hub.connected and self.entry and models['current'] and models['current']['entry'] != self.entry:
                self.entry = models['current']['entry']
                self.events.publish('thread', {'entry': self.entry, 'messages': self.threads.get(self.entry, [])})
            elif not self.entry:
                # also while connected with nothing said yet (e.g. just after an interrupt reconnected)
                self.events.publish('thread', {'entry': self.view_entry(), 'messages': self.threads.get(self.view_entry(), [])})

    async def _sync_model_result(self, result):
        if result.get('ok') and 'options' in result:
            self._apply_models(result)   # the hub answers with the new list (an older hub doesn't)
        else:
            await self.refresh_models()

    async def set_model(self, kind, vendor, entry=None):
        # entry names the model on the hub; a Grok Bot is only identified by it (its vendor is shared)
        if self.in_turn():
            # the answer in flight belongs to the old model: stop it rather than file it under the new one
            await self.abort()
        try:
            result = await self._hub_http('/kiosk/llm/use', {'kind': kind, 'vendor': vendor, 'entry': entry,
                                                             'device': self.cfg['device_id']})
        except (aiohttp.ClientError, OSError, TimeoutError, ValueError, RuntimeError) as e:
            result = {'ok': False, 'error': str(e)}
        await self._sync_model_result(result)
        return {k: v for k, v in result.items() if k not in ('options', 'selected', 'default', 'kind', 'vendor')}

    async def _model_poller(self):
        # often while the hub is down (after a boot the page would show no models for over a minute),
        # then only to notice changes made in the hub's admin page
        while True:
            up = await self.refresh_models()
            if up and not self.history_loaded:
                await self.load_history()   # at start, or once the hub is up
            await asyncio.sleep(MODEL_POLL if up else MODEL_RETRY)

    # ---- timers ----

    def _exit_if_audio_stalled(self):
        stalled = self.audio.stalled()
        if stalled:
            # PipeWire restarted (or died): the streams won't come back by themselves. systemd
            # restarts the service, which waits for PipeWire's socket and opens them again.
            log.error('audio is dead (%s): exiting to be restarted', stalled)
            os._exit(1)

    async def _tick_active_upload(self, now):
        if self.uploading and self.audio.mic_level > SPEECH_RMS:
            self.speech_end = now
            if self.recognising:   # talking again: the hub listens on
                self.recognising = False
                self.set_state(self.state)
            if self.deadline:   # still talking: no 60 s fixed hard cap
                self.deadline = max(self.deadline, now + 2.5)
        if self.uploading and self.listen_mode == 'manual':
            last_active = max(self.listen_since, self.speech_end)
            if now - last_active > EXTREME_MANUAL_SILENCE_SECONDS:
                # extreme abnormal hang guard only (e.g. forgotten button with 30 min silence)
                log.info('manual listen silent for %d s: stopping extreme hang', EXTREME_MANUAL_SILENCE_SECONDS)
                if self._dictation().active:
                    await self.cancel_dictation(reason='extreme_silence_hang')
                else:
                    await self.ptt_stop()

    async def _handle_listening_timeout(self, now):
        # a hub that sends VAD events has answered everything it heard unless one is pending.
        # In a follow-up window (heard) only that counts: an older hub would make any noise
        # after a reply wait 15 s
        waiting = self.hub_pending or (not self.heard and not self.hub.features.get('vad_end'))
        if self.speech_end > self.listen_since and waiting:
            # they did talk; a long sentence takes the hub a while to recognise, so
            # close the mic but wait for its text before saying "didn't catch that"
            # (or, in a follow-up window, before going idle: its answer would be lost)
            self.uploading = False
            self.awaiting_text = True
            self.deadline = now + RECOGNITION_WAIT
            self.set_state('thinking')
        else:
            await self.stop_uploading(missed=not self.heard)

    async def _tick_deadline(self, now):
        if not self.deadline or now <= self.deadline:
            return
        if self.state == 'listening' and self.uploading:
            await self._handle_listening_timeout(now)
        elif self.state == 'thinking' and not self.uploading:
            missed, self.awaiting_text = self.awaiting_text and not self.heard, False
            await self.stop_uploading(missed=missed)

    async def _tick_once(self, now, last_level):
        self._exit_if_audio_stalled()
        await self._tick_active_upload(now)
        await self._tick_deadline(now)
        if self.state in ('listening', 'speaking') and now - last_level >= 0.1:
            last_level = now
            self.events.publish('level', {'mic': round(self.audio.mic_level, 4),
                                          'out': round(self.audio.player.level, 4)})
        return last_level

    async def _ticker(self):
        last_level = 0.0
        while True:
            await asyncio.sleep(0.1)
            last_level = await self._tick_once(time.monotonic(), last_level)


def dumps(data):
    return json.dumps(data, ensure_ascii=False)
