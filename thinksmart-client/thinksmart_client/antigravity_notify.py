"""Coordinator for Antigravity task-completion notifications on the ThinkSmart client.

Owns deduplication (bounded persistent seen-ID store with atomic JSON writes),
stale batch acknowledgment, cached TTS WAV playback, and deferred speech queuing
behind a small constructor-injectable interface with zero audio-driver dependencies.
"""
from __future__ import annotations

import json
import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_SEEN_STORE_PATH = Path.home() / '.local' / 'state' / 'thinksmart-client' / 'seen_antigravity_ids.json'
MAX_SEEN_IDS = 200
DEFERRED_SPEECH_TTL_SECONDS = 300.0
CARD_TTL_MS = 40000
SPEECH_GAIN = 0.85
SPEECH_MAX_SECONDS = 12.0

FIXED_TITLE = '桌面反重力任务完成'
FIXED_SUMMARY = '请查看桌面'
FIXED_SPEECH = '桌面反重力任务完成了'


async def _default_ack(_event_id: str) -> bool:
    return False


class AntigravityNotifyCoordinator:
    """Deep module managing Antigravity notification lifecycle end to end."""

    def __init__(
        self,
        *,
        store_path: Path | str | Callable[[], Path | str] | None = None,
        clock: Callable[[], float] = time.monotonic,
        publish_event: Callable[[str, dict[str, Any]], Any] | None = None,
        wake_screen_fn: Callable[[], Any] | None = None,
        ack_fn: Callable[[str], Awaitable[bool]] | None = None,
        play_sound_fn: Callable[[str], Any] | None = None,
        play_wav_fn: Callable[[bytes, float, float], Awaitable[Any]] | None = None,
        synth_fn: Callable[[str], Awaitable[bytes | None]] | None = None,
        is_idle_fn: Callable[[], bool] | None = None,
        max_seen: int = MAX_SEEN_IDS,
        deferred_ttl_seconds: float = DEFERRED_SPEECH_TTL_SECONDS,
    ) -> None:
        self._store_path = store_path if store_path is not None else DEFAULT_SEEN_STORE_PATH
        self._clock = clock
        self._publish_event = publish_event
        self._wake_screen = wake_screen_fn
        self._ack = ack_fn if ack_fn is not None else _default_ack
        self._play_sound = play_sound_fn
        self._play_wav = play_wav_fn
        self._synth = synth_fn
        self._is_idle = is_idle_fn if is_idle_fn is not None else (lambda: True)
        self._max_seen = max(1, int(max_seen))
        self._deferred_ttl_seconds = float(deferred_ttl_seconds)

        self.seen_ids: dict[str, bool] = {}
        self._loaded = False
        self.cached_wav: dict[str, bytes] = {}
        self.deferred_speech: tuple[str, str, float] | None = None

    @staticmethod
    def extract_notify_info(data: Mapping[str, Any]) -> tuple[int, dict[str, Any] | None]:
        """Split a /kiosk/reports payload into (regular_report_count, latest_notify)."""
        notifies = data.get('notifications')
        latest = data.get('latest_notify')
        if not isinstance(notifies, list):
            notifies = [latest] if isinstance(latest, dict) else []
        regular_count = max(0, int(data.get('count') or 0) - len(notifies))
        notify = latest if isinstance(latest, dict) else (notifies[-1] if notifies else None)
        return regular_count, notify

    @staticmethod
    def parse_payload(_notify: Mapping[str, Any] | None = None) -> tuple[str, str, str]:
        """Return the fixed user-facing (title, summary, speech) contract."""
        return FIXED_TITLE, FIXED_SUMMARY, FIXED_SPEECH

    def resolve_store_path(self) -> Path:
        raw = self._store_path() if callable(self._store_path) else self._store_path
        return Path(raw)

    def _trim_seen(self, seen: dict[str, bool]) -> dict[str, bool]:
        while len(seen) > self._max_seen:
            seen.pop(next(iter(seen)))
        return seen

    def load_seen(self) -> dict[str, bool]:
        """Load persisted seen event IDs once, preserving any pre-populated entries."""
        if self._loaded:
            return self._trim_seen(self.seen_ids)
        self._loaded = True
        store = self.resolve_store_path()
        try:
            if store.is_file():
                raw = json.loads(store.read_text(encoding='utf-8'))
                if isinstance(raw, dict):
                    for key, val in list(raw.items())[-self._max_seen:]:
                        self.seen_ids.setdefault(str(key), bool(val))
        except (OSError, ValueError, TypeError) as exc:
            log.warning('failed to read seen antigravity IDs from %s: %r', store, exc)
        return self._trim_seen(self.seen_ids)

    def persist_seen(self) -> None:
        """Atomically persist the bounded seen-ID map as UTF-8 JSON."""
        store = self.resolve_store_path()
        trimmed = dict(list(self.seen_ids.items())[-self._max_seen:])
        try:
            store.parent.mkdir(parents=True, exist_ok=True)
            tmp = store.with_suffix('.tmp')
            tmp.write_text(json.dumps(trimmed, ensure_ascii=False), encoding='utf-8')
            tmp.replace(store)
        except (OSError, ValueError, TypeError) as exc:
            log.warning('failed to persist seen antigravity IDs to %s: %r', store, exc)

    def remember_id(self, event_id: str) -> tuple[dict[str, bool], bool]:
        """Record an event ID if unseen; returns (seen_map, already_seen)."""
        seen = self.load_seen()
        if event_id in seen:
            return seen, True
        seen[event_id] = False
        self._trim_seen(seen)
        self.persist_seen()
        return seen, False

    def _publish(self, event_id: str, title: str, summary: str, speech: str, notify: Mapping[str, Any]) -> bool:
        idle = bool(self._is_idle())
        if idle:
            if self._wake_screen is not None:
                self._wake_screen()
            payload: dict[str, Any] = {
                'mode': 'card',
                'event_id': event_id,
                'title': title,
                'summary': summary,
                'speech_text': speech,
                'created_at': notify.get('created_at') or 0,
                'ttl_ms': CARD_TTL_MS,
            }
        else:
            payload = {
                'mode': 'toast',
                'event_id': event_id,
                'title': title,
                'summary': summary,
                'text': f'{title}，{summary}',
            }
        if self._publish_event is not None:
            self._publish_event('antigravity_notify', payload)
        log.info('antigravity notify (%s): mode=%s Screen.poke=%s title=%s', event_id, payload['mode'], idle, title)
        return idle

    async def play_speech(self, speech_text: str) -> bool:
        """Play report chime and cached (or freshly synthesised) WAV when still idle."""
        if self._play_sound is not None:
            self._play_sound('report')
        wav = self.cached_wav.get(speech_text)
        if not wav and self._synth is not None:
            wav = await self._synth(speech_text)
            if wav:
                self.cached_wav[speech_text] = wav
        if wav and self._is_idle() and self._play_wav is not None:
            log.info('antigravity notify media playback: sound=report wav=%d bytes', len(wav))
            await self._play_wav(wav, SPEECH_GAIN, SPEECH_MAX_SECONDS)
            return True
        return False

    async def flush_deferred_speech(self) -> bool:
        """Replay queued busy-time speech once idle, dropping entries older than TTL."""
        pending = self.deferred_speech
        if not pending or not self._is_idle():
            return False
        _eid, speech, queued_at = pending
        self.deferred_speech = None
        if (self._clock() - queued_at) <= self._deferred_ttl_seconds:
            return await self.play_speech(speech)
        return False

    async def ack_stale(self, data: Mapping[str, Any], keep_event_id: str) -> list[str]:
        """Acknowledge and persist every older antigravity notification in a batch."""
        notifies = data.get('notifications')
        if not isinstance(notifies, list):
            return []
        acked: list[str] = []
        for item in notifies:
            if not isinstance(item, dict) or item.get('kind') != 'antigravity':
                continue
            eid = str(item.get('event_id') or '').strip()
            if not eid or eid == keep_event_id:
                continue
            seen, already_seen = self.remember_id(eid)
            if (not already_seen or not seen.get(eid)) and await self._ack(eid):
                seen[eid] = True
                self.persist_seen()
                acked.append(eid)
        return acked

    async def handle_notify(self, notify: Mapping[str, Any]) -> bool:
        """Handle a single latest antigravity notification; returns True if newly announced."""
        event_id = str(notify.get('event_id') or '').strip()
        if not event_id:
            return False
        seen, already_seen = self.remember_id(event_id)
        if already_seen:
            if not seen.get(event_id) and await self._ack(event_id):
                seen[event_id] = True
                self.persist_seen()
            return False
        title, summary, speech = self.parse_payload(notify)
        idle = self._publish(event_id, title, summary, speech, notify)
        if await self._ack(event_id):
            seen[event_id] = True
            self.persist_seen()
        if idle:
            self.deferred_speech = None
            await self.play_speech(speech)
        else:
            self.deferred_speech = (event_id, speech, self._clock())
        return True

    async def handle_report_data(self, data: Mapping[str, Any], notify: Mapping[str, Any] | None) -> bool:
        """Process the antigravity portion of a /kiosk/reports response."""
        if isinstance(notify, dict) and notify.get('kind') == 'antigravity':
            latest_eid = str(notify.get('event_id') or '').strip()
            await self.ack_stale(data, latest_eid)
            return await self.handle_notify(notify)
        return await self.flush_deferred_speech()
