"""Coordinator for alarms, countdowns, reminders, and ringing sessions.

Owns scheduling ticks, clock-sync gating, due-alarm joining, snooze/dismiss,
reminder clip loading, and error-safe ring-session teardown behind a small
constructor-injectable interface with zero audio-driver or numpy imports at
module load so host tests run directly on Windows.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_ALARM_VOLUME = 70
DEFAULT_ALARM_TONE = 'coffee'
DEFAULT_RING_SECONDS = 600.0
DEFAULT_REMINDER_SECONDS = 180.0
DEFAULT_SNOOZE_MINUTES = 10
TIDY_INTERVAL_SECONDS = 60.0
RING_POLL_SECONDS = 1.0
RING_STEP_SECONDS = 0.1
RING_BUFFER_LOW_SECONDS = 0.3
UNSYNCED_ERROR_MESSAGE = '设备时间还没和网络对上（刚开机或没联网），现在设不准，请过一会儿再试'


async def _noop_async(*_args: Any, **_kwargs: Any) -> Any:
    return None


class AlarmCoordinator:
    """Deep module managing alarm scheduling and ringing lifecycle end to end."""

    def __init__(
        self,
        *,
        get_alarms: Callable[[], Any],
        get_audio_buffered: Callable[[], float] | None = None,
        push_audio_fn: Callable[[Any], Any] | None = None,
        trim_audio_fn: Callable[[float], Any] | None = None,
        publish_event: Callable[[str, dict[str, Any]], Any] | None = None,
        set_screen_alarm_fn: Callable[[bool], Any] | None = None,
        stop_preview_fn: Callable[[], Awaitable[Any]] | None = None,
        hold_speaker_fn: Callable[[Callable[[], int] | int], Awaitable[Any]] | None = None,
        release_speaker_fn: Callable[[], Awaitable[Any]] | None = None,
        restore_volume_fn: Callable[[], Awaitable[Any]] | None = None,
        synth_fn: Callable[[str], Awaitable[bytes | None]] | None = None,
        abort_turn_fn: Callable[[], Awaitable[Any]] | None = None,
        in_turn_fn: Callable[[], bool] | None = None,
        on_ring_start_reset_fn: Callable[[], Any] | None = None,
        on_ring_end_state_fn: Callable[[], Any] | None = None,
        render_clip_fn: Callable[[Any], list[Any]] | None = None,
        mix_round_fn: Callable[[bool, list[Any], Any, Any, float, float, str], tuple[Any, Any, Any, float]] | None = None,
        alarms_module: Any = None,
        clock_synced_fn: Callable[[], bool] | None = None,
        wall_clock: Callable[[], float] = time.time,
        monotonic_clock: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        initial_volume: int = DEFAULT_ALARM_VOLUME,
        initial_tone: str = DEFAULT_ALARM_TONE,
        tones: Mapping[str, Any] | list[str] | tuple[str, ...] | None = None,
        ring_seconds: float = DEFAULT_RING_SECONDS,
        reminder_seconds: float = DEFAULT_REMINDER_SECONDS,
        snooze_minutes: int = DEFAULT_SNOOZE_MINUTES,
        tidy_interval_seconds: float = TIDY_INTERVAL_SECONDS,
    ) -> None:
        self._get_alarms = get_alarms
        self._get_audio_buffered = get_audio_buffered if get_audio_buffered is not None else (lambda: 0.0)
        self._push_audio = push_audio_fn
        self._trim_audio = trim_audio_fn
        self._publish_event = publish_event
        self._set_screen_alarm = set_screen_alarm_fn
        self._stop_preview = stop_preview_fn if stop_preview_fn is not None else _noop_async
        self._hold_speaker = hold_speaker_fn if hold_speaker_fn is not None else _noop_async
        self._release_speaker = release_speaker_fn if release_speaker_fn is not None else _noop_async
        self._restore_volume = restore_volume_fn
        self._synth = synth_fn
        self._abort_turn = abort_turn_fn if abort_turn_fn is not None else _noop_async
        self._in_turn = in_turn_fn if in_turn_fn is not None else (lambda: False)
        self._on_ring_start_reset = on_ring_start_reset_fn
        self._on_ring_end_state = on_ring_end_state_fn
        self._render_clip = render_clip_fn
        self._mix_round = mix_round_fn
        self._alarms_mod = alarms_module
        self._clock_synced_fn = clock_synced_fn if clock_synced_fn is not None else (lambda: True)
        self._wall_clock = wall_clock
        self._monotonic = monotonic_clock
        self._sleep = sleep_fn
        self._tones = tones if tones is not None else ()
        self._ring_seconds_default = float(ring_seconds)
        self._reminder_seconds_default = float(reminder_seconds)
        self._snooze_minutes_default = int(snooze_minutes)
        self._tidy_interval = float(tidy_interval_seconds)

        self.clock_ok: bool = False
        self.ring: dict[str, Any] | None = None
        self.alarm_volume: int = int(initial_volume)
        self.alarm_tone: str = str(initial_tone)

    def _clock_synced(self) -> bool:
        mod = self._alarms_mod
        if mod is not None and hasattr(mod, 'clock_synced'):
            return bool(mod.clock_synced())
        return bool(self._clock_synced_fn())

    def _ring_seconds(self) -> float:
        mod = self._alarms_mod
        return float(getattr(mod, 'RING_SECONDS', self._ring_seconds_default)) if mod is not None else self._ring_seconds_default

    def _reminder_seconds(self) -> float:
        mod = self._alarms_mod
        return float(getattr(mod, 'REMINDER_SECONDS', self._reminder_seconds_default)) if mod is not None else self._reminder_seconds_default

    def _default_snooze_minutes(self) -> int:
        mod = self._alarms_mod
        return int(getattr(mod, 'SNOOZE_MINUTES', self._snooze_minutes_default)) if mod is not None else self._snooze_minutes_default

    def _available_tones(self) -> Any:
        mod = self._alarms_mod
        return getattr(mod, 'TONES', self._tones) if mod is not None else self._tones

    def alarm_view(self) -> dict[str, Any]:
        store = self._get_alarms()
        now = self._wall_clock()
        ring = self.ring
        return {
            'synced': self.clock_ok,
            'items': [store.view(i, now) for i in store.active()],
            'missed': store.missed[::-1],
            'ringing': ring and {
                'items': [store.view(i, now) for i in ring['items']],
                'notes': ring['notes'],
                'started': ring['started'],
            },
            'volume': self.alarm_volume,
            'tone': self.alarm_tone,
            'tones': self._available_tones(),
        }

    def publish_alarms(self) -> None:
        if self._publish_event is not None:
            self._publish_event('alarms', self.alarm_view())

    async def create_alarm(self, kind: str, label: str = '', say: str = '', repeat: Any = None, **when: Any) -> dict[str, Any]:
        """Create an alarm/timer/reminder. Raises ValueError when the clock is unsynced."""
        if not self._clock_synced():
            raise ValueError(UNSYNCED_ERROR_MESSAGE)
        store = self._get_alarms()
        item = store.create(kind, label, say, repeat, **when)
        if kind == 'reminder' and self._synth is not None:
            asyncio.create_task(self.make_clip(item))
        self.publish_alarms()
        return store.view(item)

    async def delete_alarm(self, item_id: Any) -> dict[str, Any] | None:
        """Delete an entry, stopping the ring first if it is currently ringing."""
        if self.ring and any(i['id'] == item_id for i in self.ring['items']):
            if len(self.ring['items']) == 1:
                await self.stop_alarm()
            else:
                self.ring['items'] = [i for i in self.ring['items'] if i['id'] != item_id]
        store = self._get_alarms()
        item = store.remove(item_id)
        self.publish_alarms()
        return item and store.view(item)

    async def snooze_alarm(self, minutes: int | None = None) -> list[dict[str, Any]]:
        """Snooze the currently ringing entry or one rung within the snooze window."""
        snooze_mins = self._default_snooze_minutes() if minutes is None else minutes
        ringing = list(self.ring['items']) if self.ring else []
        await self.stop_alarm()
        store = self._get_alarms()
        found = store.snooze(snooze_mins, ringing=ringing)
        self.publish_alarms()
        return [store.view(i) for i in found]

    def clear_missed(self) -> None:
        self._get_alarms().clear_missed()
        self.publish_alarms()

    async def make_clip(self, item: Mapping[str, Any]) -> bool:
        """Synthesise and persist spoken reminder words ahead of time."""
        if self._synth is None:
            return False
        text = item['say'] or (f"提醒你，{item['label']}" if item['label'] else '提醒时间到了')
        wav = await self._synth(text)
        if self._get_alarms().set_clip(item['id'], wav):
            self.publish_alarms()
            return True
        return False

    async def step(
        self,
        now: float,
        last_tidy: float,
        tick_fn: Callable[[float], Awaitable[Any]] | None = None,
    ) -> float:
        """Run one scheduler step: periodic tidy plus due-alarm tick with error logging."""
        store = self._get_alarms()
        try:
            if self.clock_ok and now - last_tidy > self._tidy_interval:
                last_tidy = now
                before = (len(store.items), len(store.missed))
                store.tidy(now)
                if (len(store.items), len(store.missed)) != before:
                    self.publish_alarms()
            active_tick = tick_fn if tick_fn is not None else self.tick
            await active_tick(now)
        except Exception:
            log.exception('alarm scheduler')
        return last_tidy

    async def run_loop(self) -> None:
        if self._restore_volume is not None:
            await self._restore_volume()
        last_tidy = 0.0
        while True:
            last_tidy = await self.step(self._wall_clock(), last_tidy)
            await self._sleep(RING_POLL_SECONDS)

    def sync_clock(self) -> bool:
        synced = self._clock_synced()
        if synced != self.clock_ok:
            self.clock_ok = synced
            log.info('system clock %s', 'synchronised: alarms on' if synced else 'not synchronised: alarms paused')
            self.publish_alarms()
        return synced

    def enqueue_due(self, now: float, items: list[dict[str, Any]], notes: list[str], before_missed: int) -> None:
        if items and self.ring:
            # Due while another rings: merge so each joined entry rings its full time from now.
            self.ring['items'] += items
            self.ring['notes'] += notes
            self.ring['fired'].update((i['id'], now) for i in items)
            self.ring['joined'].append((self._monotonic(), all(i['kind'] == 'reminder' for i in items)))
            log.info('joined the ring: %s', [(i['id'], i['kind'], i['label']) for i in items])
            self.publish_alarms()
        elif items:
            self.ring = {
                'items': items,
                'notes': notes,
                'started': now,
                'volume': self.alarm_volume,
                'stop': asyncio.Event(),
                'joined': [],
                'fired': {},
                'closing': False,
            }
            self.ring['task'] = asyncio.create_task(self.ringing(self.ring))
        elif len(self._get_alarms().missed) != before_missed:
            self.publish_alarms()

    async def tick(self, now: float) -> None:
        if not self.sync_clock():
            return
        if self.ring and self.ring['closing']:
            return
        store = self._get_alarms()
        before = len(store.missed)
        items, notes = store.take_due(now, self.ring['items'] if self.ring else ())
        self.enqueue_due(now, items, notes, before)

    async def begin_ring_session(self, ring: dict[str, Any]) -> None:
        await self._stop_preview()
        if self._in_turn():
            await self._abort_turn()
        if self._on_ring_start_reset is not None:
            self._on_ring_start_reset()
        if self._set_screen_alarm is not None:
            self._set_screen_alarm(True)
        self.publish_alarms()
        await self._hold_speaker(lambda: ring['volume'])

    def update_ring_bounds(self, ring: Mapping[str, Any], end: float, reminder_end: float) -> tuple[float, float, bool]:
        ring_secs = self._ring_seconds()
        reminder_secs = self._reminder_seconds()
        for at, only_reminders in ring['joined']:
            end = max(end, at + (reminder_secs if only_reminders else ring_secs))
            if only_reminders:
                reminder_end = max(reminder_end, at + reminder_secs)
        reminders = all(i['kind'] == 'reminder' for i in ring['items'])
        return end, reminder_end, reminders

    def clip_sound(self, source: Any) -> list[Any]:
        """Decode a spoken reminder clip via the injected renderer, logging failures."""
        if not source:
            return []
        if self._render_clip is None:
            return []
        try:
            return list(self._render_clip(source))
        except Exception as exc:  # noqa: BLE001
            log.warning('cannot play a reminder clip: %s', exc)
            return []

    def collect_ring_words(
        self,
        ring: Mapping[str, Any],
        note: asyncio.Task[Any] | None,
        clips: dict[Any, list[Any]],
    ) -> tuple[list[Any], asyncio.Task[Any] | None]:
        words: list[Any] = []
        if note and note.done():
            words += self.clip_sound(note.result())
            note = None
        store = self._get_alarms()
        for item in ring['items']:
            if item['kind'] == 'reminder' and item.get('clip'):
                if item['id'] not in clips:
                    clips[item['id']] = self.clip_sound(store.clip_path(item))
                words += clips[item['id']]
        return words, note

    def push_ring_round(
        self,
        reminders: bool,
        words: list[Any],
        chime: Any,
        phrase: Any,
        now: float,
        round_over: float,
    ) -> tuple[Any, Any, float]:
        if self._mix_round is None:
            return chime, phrase, round_over
        sound, chime, phrase, round_over = self._mix_round(
            reminders, words, chime, phrase, now, round_over, self.alarm_tone,
        )
        if self._push_audio is not None and sound is not None:
            self._push_audio(sound)
        return chime, phrase, round_over

    @staticmethod
    async def wait_ring_step(ring: Mapping[str, Any]) -> bool:
        try:
            await asyncio.wait_for(ring['stop'].wait(), RING_STEP_SECONDS)
            return True
        except TimeoutError:
            return False

    @staticmethod
    def ring_done(reminders: bool, now: float, end: float, reminder_end: float, round_over: float) -> bool:
        if reminders:
            return now >= reminder_end and now >= round_over
        return now >= end

    async def end_ring_session(self, ring: dict[str, Any], answered: bool) -> None:
        ring['closing'] = True
        if self._trim_audio is not None:
            self._trim_audio(0)
        if self._set_screen_alarm is not None:
            self._set_screen_alarm(False)
        await self._release_speaker()
        self._get_alarms().finish(ring['items'], ring['started'], answered, fired=ring['fired'])
        self.ring = None
        self.publish_alarms()
        if self._on_ring_end_state is not None:
            self._on_ring_end_state()

    async def run_ring_loop(self, ring: dict[str, Any], note: asyncio.Task[Any] | None) -> bool:
        clips: dict[Any, list[Any]] = {}
        phrase: Any = None
        chime: Any = None
        start = self._monotonic()
        end = start + self._ring_seconds()
        reminder_end = start + self._reminder_seconds()
        round_over = 0.0
        while True:
            now = self._monotonic()
            end, reminder_end, reminders = self.update_ring_bounds(ring, end, reminder_end)
            if self.ring_done(reminders, now, end, reminder_end, round_over):
                return False
            if self._get_audio_buffered() < RING_BUFFER_LOW_SECONDS and not (reminders and now >= reminder_end):
                words, note = self.collect_ring_words(ring, note, clips)
                chime, phrase, round_over = self.push_ring_round(
                    reminders, words, chime, phrase, now, round_over,
                )
            if await self.wait_ring_step(ring):
                return True

    async def ringing(self, ring: dict[str, Any]) -> None:
        answered = False
        log.info(
            'ringing: %s%s',
            [(i['id'], i['kind'], i['label']) for i in ring['items']],
            f" ({'；'.join(ring['notes'])})" if ring['notes'] else '',
        )
        try:
            await self.begin_ring_session(ring)
            note = (
                asyncio.create_task(self._synth('，'.join(ring['notes'])))
                if ring['notes'] and self._synth is not None
                else None
            )
            start = self._monotonic()
            answered = await self.run_ring_loop(ring, note)
            if not answered:
                log.info('nobody stopped the ring in %.0f s: noted as missed', self._monotonic() - start)
        except Exception:
            # Callers awaiting stop_alarm() from the wake word must never fail with the ring task.
            log.exception('the ring failed')
        finally:
            await self.end_ring_session(ring, answered)

    async def stop_alarm(self) -> bool:
        """End the active ring cleanly, awaiting its shielded teardown."""
        ring = self.ring
        if not ring:
            return False
        ring['stop'].set()
        await asyncio.shield(ring['task'])
        return True
