"""Pure-stdlib host unit tests for AlarmCoordinator and PeripheralCoordinator (no soxr)."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import pytest

from thinksmart_client.alarm_coordinator import AlarmCoordinator
from thinksmart_client.peripheral_coordinator import PeripheralCoordinator


class _Clock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _FakeAlarmsStore:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []
        self.missed: list[dict[str, Any]] = []
        self.finished: list[tuple[list[dict[str, Any]], float, bool, dict[Any, float]]] = []
        self.tidy_calls: int = 0
        self.snoozed_calls: list[tuple[int, list[dict[str, Any]]]] = []
        self.clips: dict[Any, bytes | None] = {}
        self._due: list[tuple[list[dict[str, Any]], list[str]]] = []
        self._next_id = 1

    def active(self) -> list[dict[str, Any]]:
        return list(self.items)

    def view(self, item: dict[str, Any], _now: float | None = None) -> dict[str, Any]:
        return {'id': item['id'], 'kind': item['kind'], 'label': item.get('label', ''), 'clip': item.get('clip', False)}

    def create(self, kind: str, label: str = '', say: str = '', repeat: Any = None, **when: Any) -> dict[str, Any]:
        item = {'id': self._next_id, 'kind': kind, 'label': label, 'say': say, 'repeat': repeat, 'when': when, 'clip': False}
        self._next_id += 1
        self.items.append(item)
        return item

    def remove(self, item_id: Any) -> dict[str, Any] | None:
        for idx, item in enumerate(self.items):
            if item['id'] == item_id:
                return self.items.pop(idx)
        return None

    def snooze(self, minutes: int, ringing: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        self.snoozed_calls.append((minutes, list(ringing or [])))
        return list(ringing or [])

    def clear_missed(self) -> None:
        self.missed.clear()

    def set_clip(self, item_id: Any, wav: bytes | None) -> bool:
        self.clips[item_id] = wav
        for item in self.items:
            if item['id'] == item_id:
                item['clip'] = bool(wav)
                return bool(wav)
        return False

    def clip_path(self, item: dict[str, Any]) -> str:
        return f"clip-{item['id']}.wav"

    def tidy(self, _now: float) -> None:
        self.tidy_calls += 1
        if self.items and self.items[0].get('_expired'):
            self.items.pop(0)

    def queue_due(self, items: list[dict[str, Any]], notes: list[str] | None = None) -> None:
        self._due.append((items, list(notes or [])))

    def take_due(self, _now: float, ringing: Any = ()) -> tuple[list[dict[str, Any]], list[str]]:
        if not self._due:
            return [], []
        ringing_ids = {i['id'] for i in ringing}
        items, notes = self._due.pop(0)
        return [i for i in items if i['id'] not in ringing_ids], notes

    def finish(self, items: list[dict[str, Any]], started: float, answered: bool, fired: dict[Any, float]) -> None:
        self.finished.append((list(items), started, answered, dict(fired)))


def _make_alarm_coord(
    *,
    synced: bool = True,
    ring_seconds: float = 0.25,
    reminder_seconds: float = 0.25,
) -> tuple[AlarmCoordinator, _FakeAlarmsStore, dict[str, Any]]:
    clock = _Clock(1000.0)
    mono = _Clock(50.0)
    store = _FakeAlarmsStore()
    state: dict[str, Any] = {
        'synced': synced,
        'clock': clock,
        'mono': mono,
        'events': [],
        'screen': [],
        'held': [],
        'released': 0,
        'pushed': [],
        'trimmed': 0,
        'aborts': 0,
        'in_turn': False,
        'preview_stopped': 0,
        'reset_calls': 0,
        'end_state_calls': 0,
        'synths': [],
        'buffered': 0.0,
    }

    async def stop_preview() -> None:
        state['preview_stopped'] += 1

    async def hold_speaker(level: Any) -> None:
        state['held'].append(level() if callable(level) else level)

    async def release_speaker() -> None:
        state['released'] += 1

    async def abort_turn() -> None:
        state['aborts'] += 1

    async def synth(text: str) -> bytes | None:
        state['synths'].append(text)
        return b'fake-wav'

    def mix_round(reminders: bool, words: list[Any], chime: Any, phrase: Any, now: float, round_over: float, tone: str):
        token = {'reminders': reminders, 'words': words, 'tone': tone}
        return token, ('chime' if reminders else chime), (phrase if reminders else 'phrase'), now + 0.05

    coord = AlarmCoordinator(
        get_alarms=lambda: store,
        get_audio_buffered=lambda: state['buffered'],
        push_audio_fn=lambda sound: state['pushed'].append(sound),
        trim_audio_fn=lambda _n: state.__setitem__('trimmed', state['trimmed'] + 1),
        publish_event=lambda ev, payload: state['events'].append((ev, payload)),
        set_screen_alarm_fn=lambda on: state['screen'].append(on),
        stop_preview_fn=stop_preview,
        hold_speaker_fn=hold_speaker,
        release_speaker_fn=release_speaker,
        synth_fn=synth,
        abort_turn_fn=abort_turn,
        in_turn_fn=lambda: state['in_turn'],
        on_ring_start_reset_fn=lambda: state.__setitem__('reset_calls', state['reset_calls'] + 1),
        on_ring_end_state_fn=lambda: state.__setitem__('end_state_calls', state['end_state_calls'] + 1),
        render_clip_fn=lambda src: [f'sound:{src}'],
        mix_round_fn=mix_round,
        clock_synced_fn=lambda: state['synced'],
        wall_clock=clock,
        monotonic_clock=mono,
        tones=['coffee', 'marimba'],
        ring_seconds=ring_seconds,
        reminder_seconds=reminder_seconds,
    )
    return coord, store, state


@pytest.mark.asyncio
async def test_alarm_coordinator_clock_sync_gate_and_create_reminder() -> None:
    coord, store, state = _make_alarm_coord(synced=False)
    with pytest.raises(ValueError, match='对上'):
        await coord.create_alarm('timer', label='tea')

    await coord.tick(state['clock']())
    assert coord.clock_ok is False
    assert store.active() == []

    state['synced'] = True
    view = await coord.create_alarm('reminder', label='晾衣服', say='该晾衣服了')
    await asyncio.sleep(0.02)
    assert view['kind'] == 'reminder'
    assert state['synths'] == ['该晾衣服了']
    assert store.clips[view['id']] == b'fake-wav'
    assert store.active()[0]['clip'] is True


@pytest.mark.asyncio
async def test_alarm_coordinator_ring_join_snooze_and_delete() -> None:
    coord, store, state = _make_alarm_coord(synced=True, ring_seconds=5.0, reminder_seconds=5.0)
    state['in_turn'] = True
    first = store.create('alarm', label='起床')
    second = store.create('timer', label='煮蛋')

    store.queue_due([first], ['早安'])
    await coord.tick(1000.0)
    await asyncio.sleep(0.05)

    assert coord.ring is not None
    assert state['preview_stopped'] == 1
    assert state['aborts'] == 1
    assert state['reset_calls'] == 1
    assert state['screen'] == [True]
    assert state['held'] == [70]
    assert len(state['pushed']) >= 1

    # Second alarm joins the active ring and records its own fired timestamp.
    store.queue_due([second], [])
    await coord.tick(1010.0)
    assert [i['id'] for i in coord.ring['items']] == [first['id'], second['id']]
    assert coord.ring['fired'][second['id']] == 1010.0

    # Deleting one of two ringing entries keeps the other ringing.
    removed = await coord.delete_alarm(first['id'])
    assert removed is not None and removed['id'] == first['id']
    assert [i['id'] for i in coord.ring['items']] == [second['id']]

    # Snooze stops the ring cleanly and forwards ringing entries to store.snooze().
    snoozed = await coord.snooze_alarm(15)
    assert [i['id'] for i in snoozed] == [second['id']]
    assert store.snoozed_calls == [(15, [second])]
    assert coord.ring is None
    assert state['screen'] == [True, False]
    assert state['released'] == 1
    assert state['trimmed'] == 1
    assert state['end_state_calls'] == 1
    assert store.finished[0][2] is True  # answered=True


@pytest.mark.asyncio
async def test_alarm_coordinator_ring_timeout_and_error_logging(caplog: pytest.LogCaptureFixture) -> None:
    coord, store, state = _make_alarm_coord(synced=True, ring_seconds=0.1, reminder_seconds=0.1)
    alarm = store.create('alarm', label='超时闹钟')
    store.queue_due([alarm], [])
    await coord.tick(1000.0)
    await asyncio.sleep(0.02)
    state['mono'].advance(0.2)
    await asyncio.sleep(0.15)
    assert coord.ring is None
    assert store.finished[0][2] is False  # unanswered timeout

    # Scheduler exception is logged, never silently swallowed.
    def boom(_now: float) -> None:
        raise RuntimeError('tidy boom')

    coord.clock_ok = True
    store.tidy = boom  # type: ignore[method-assign]
    with caplog.at_level(logging.ERROR):
        result = await coord.step(2000.0, 0.0)
    assert result == 2000.0
    assert 'alarm scheduler' in caplog.text


class _FakeAir:
    def __init__(self, alert: dict[str, Any] | None = None) -> None:
        self.enabled = True
        self.proactive_voice = True
        self.poll_seconds = 5
        self._reading = {'co2': 450, 'updated_at': 1.0}
        self._alert = alert
        self.host = '192.168.1.50'

    async def fetch_once(self) -> None:
        return None

    def view(self) -> dict[str, Any]:
        return {**self._reading, 'host': self.host, 'proactive_voice': self.proactive_voice}

    def evaluate_alert(self) -> dict[str, Any] | None:
        return self._alert

    def build_spoken_alert(self, alert: dict[str, Any], role: str = 'dad') -> str:
        return f"{role}:{alert['headline']}"

    def build_spoken_report(self, role: str = 'dad') -> str:
        return f"{role}:report"

    def configure(self, proactive_voice: bool | None = None, host: str | None = None) -> dict[str, Any]:
        if proactive_voice is not None:
            self.proactive_voice = proactive_voice
        if host is not None:
            self.host = host
        return {'enabled': self.enabled, 'host': self.host, 'proactive_voice': self.proactive_voice}


class _FakeBt:
    def __init__(self) -> None:
        self._streaming = True
        self.calls: list[Any] = []

    def streaming(self) -> bool:
        return self._streaming

    async def pause(self) -> None:
        self.calls.append('pause')

    async def set_enabled(self, v: bool) -> bool:
        self.calls.append(('enabled', v))
        return True

    async def open_window(self, v: bool) -> bool:
        self.calls.append(('window', v))
        return True

    async def remove(self, addr: str) -> bool:
        self.calls.append(('remove', addr))
        return True

    async def disconnect(self, addr: str) -> bool:
        self.calls.append(('disconnect', addr))
        return True


def _make_peripheral_coord(
    *,
    alert_cooldown_seconds: float = 0.0,
) -> tuple[PeripheralCoordinator, _FakeAir, _FakeBt, dict[str, Any]]:
    clock = _Clock(200.0)
    air = _FakeAir({'keys': ['co2_high'], 'level': 'warn', 'headline': 'CO2偏高', 'advice': '开窗通风'})
    bt = _FakeBt()
    state: dict[str, Any] = {
        'clock': clock,
        'state': 'idle',
        'connected': False,
        'ring': None,
        'powering_off': False,
        'sleeping': False,
        'mic_on': True,
        'preview': None,
        'buffered': 0.0,
        'bg_target': 1.0,
        'role': 'crab',
        'events': [],
        'wakes': 0,
        'sounds': [],
        'wavs': [],
        'synths': [],
        'saved': {},
        'vad_resets': 0,
        'activity_marks': 0,
    }
    speaker = type('FakeSpeaker', (), {
        'should_listen_ambient': lambda _self, **kw: kw['is_idle'] and not kw['sleeping'] and kw['mic_on'] and not kw['ringing'],
        'mark_activity': lambda _self: state.__setitem__('activity_marks', state['activity_marks'] + 1),
        'engine': type('FakeEngine', (), {
            'reset_ambient_vad': lambda _self: state.__setitem__('vad_resets', state['vad_resets'] + 1),
        })(),
    })()

    async def fake_synth(text: str, role: str | None) -> bytes | None:
        state['synths'].append((text, role))
        return b'wav'

    async def fake_play_wav(wav: bytes, gain: float, max_seconds: float) -> None:
        state['wavs'].append((wav, gain, max_seconds))

    coord = PeripheralCoordinator(
        get_state=lambda: state['state'],
        is_hub_connected=lambda: state['connected'],
        get_ring=lambda: state['ring'],
        is_powering_off=lambda: state['powering_off'],
        is_sleeping=lambda: state['sleeping'],
        is_mic_on=lambda: state['mic_on'],
        get_preview=lambda: state['preview'],
        get_player_buffered=lambda: state['buffered'],
        set_background_target=lambda v: state.__setitem__('bg_target', v),
        get_air=lambda: air,
        get_bt=lambda: bt,
        get_speaker=lambda: speaker,
        get_speaker_role=lambda: state['role'],
        publish_event=lambda ev, payload: state['events'].append((ev, payload)),
        wake_screen_fn=lambda: state.__setitem__('wakes', state['wakes'] + 1),
        play_sound_fn=lambda name: state['sounds'].append(name),
        play_wav_fn=fake_play_wav,
        synth_fn=fake_synth,
        save_config_fn=lambda **kw: state['saved'].update(kw),
        clock=clock,
        alert_cooldown_seconds=alert_cooldown_seconds,
    )
    return coord, air, bt, state


@pytest.mark.asyncio
async def test_peripheral_air_diff_idle_gating_and_cooldown() -> None:
    coord, air, _bt, state = _make_peripheral_coord(alert_cooldown_seconds=30.0)

    # Same reading modulo updated_at must NOT republish 'air' SSE event.
    prev = coord.air_core_view({**air.view(), 'updated_at': 0.5})
    assert await coord.air_step(prev) == {'co2': 450, 'host': '192.168.1.50', 'proactive_voice': True}
    assert [ev for ev, _ in state['events']] == ['air_alert']
    assert len(state['wavs']) == 1 and state['wakes'] == 1

    # Changed reading DOES republish 'air' SSE event.
    air._reading = {'co2': 900, 'updated_at': 2.0}
    prev = await coord.air_step(prev)
    assert prev['co2'] == 900
    assert ('air', air.view()) in state['events']

    # Inside cooldown: air_alert event still fires, speech stays suppressed.
    state['clock'].advance(10.0)
    assert await coord.deliver_air_alert(air._alert) is False
    assert len(state['wavs']) == 1

    # After cooldown expires: speech fires again.
    state['clock'].advance(25.0)
    assert await coord.deliver_air_alert(air._alert) is True
    assert len(state['wavs']) == 2

    # Busy / sleeping / mic-off suppress proactive & manual speech as expected.
    state['state'] = 'speaking'
    assert await coord.speak_air_now() is False
    state['state'] = 'idle'
    state['mic_on'] = False
    assert await coord.play_air_speech('hi', proactive=True) is False
    assert await coord.speak_air_now() is True


@pytest.mark.asyncio
async def test_peripheral_bluetooth_ducking_and_ambient_suppression() -> None:
    coord, air, bt, state = _make_peripheral_coord()
    assert coord.background_target() == 1.0
    state['buffered'] = 0.5
    assert coord.background_target() == 0.2
    state['buffered'] = 0.0

    ring = {'id': 1}
    state['ring'] = ring
    assert await coord.bluetooth_step(None) is ring
    assert state['bg_target'] == 0.0
    assert bt.calls == ['pause']
    # Same ring object does not send a duplicate pause command.
    assert await coord.bluetooth_step(ring) is ring
    assert bt.calls == ['pause']

    assert await coord.bluetooth_control(enabled=False, window=True, remove='AA', disconnect='BB') is True
    assert state['saved'] == {'bluetooth': False}
    assert coord.set_air_settings(proactive_voice=False, host='10.0.0.2')['host'] == '10.0.0.2'
    assert state['saved']['air_sensor']['proactive_voice'] is False

    # Ambient suppression gates readiness until cooldown expires.
    state['ring'] = None
    assert coord.is_ambient_ready() is True
    coord.suppress_ambient(15.0)
    assert state['activity_marks'] == 1 and state['vad_resets'] == 1
    assert coord.is_ambient_ready() is False
    state['clock'].advance(16.0)
    assert coord.is_ambient_ready() is True
