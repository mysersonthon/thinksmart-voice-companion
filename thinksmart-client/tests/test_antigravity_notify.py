"""Pure-stdlib unit tests for AntigravityNotifyCoordinator (no soxr required)."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest

from thinksmart_client.antigravity_notify import (
    CARD_TTL_MS,
    DEFERRED_SPEECH_TTL_SECONDS,
    FIXED_SPEECH,
    FIXED_SUMMARY,
    FIXED_TITLE,
    AntigravityNotifyCoordinator,
)


class _Clock:
    def __init__(self, now: float = 100.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _make_coord(
    tmp_path: Path,
    *,
    idle: bool = True,
    ack_results: list[bool] | None = None,
    wav_bytes: bytes = b'RIFF-fake-wav',
) -> tuple[AntigravityNotifyCoordinator, dict[str, Any]]:
    clock = _Clock()
    state: dict[str, Any] = {
        'idle': idle,
        'clock': clock,
        'events': [],
        'wakes': 0,
        'acks': [],
        'sounds': [],
        'wavs': [],
        'synths': [],
        'ack_results': list(ack_results) if ack_results is not None else [],
    }

    async def fake_ack(event_id: str) -> bool:
        state['acks'].append(event_id)
        if state['ack_results']:
            return state['ack_results'].pop(0)
        return True

    async def fake_play_wav(wav: bytes, gain: float, max_seconds: float) -> None:
        state['wavs'].append((wav, gain, max_seconds))

    async def fake_synth(text: str) -> bytes | None:
        state['synths'].append(text)
        return wav_bytes

    coord = AntigravityNotifyCoordinator(
        store_path=tmp_path / 'seen_antigravity_ids.json',
        clock=clock,
        publish_event=lambda ev, payload: state['events'].append((ev, payload)),
        wake_screen_fn=lambda: state.__setitem__('wakes', state['wakes'] + 1),
        ack_fn=fake_ack,
        play_sound_fn=lambda name: state['sounds'].append(name),
        play_wav_fn=fake_play_wav,
        synth_fn=fake_synth,
        is_idle_fn=lambda: state['idle'],
    )
    return coord, state


@pytest.mark.asyncio
async def test_idle_notify_wakes_publishes_card_caches_wav_and_dedups(tmp_path: Path) -> None:
    coord, state = _make_coord(tmp_path, idle=True)
    notify = {'kind': 'antigravity', 'event_id': 'evt-1', 'title': 'ignored', 'summary': 'secret', 'created_at': 12.5}

    count, latest = coord.extract_notify_info({'count': 3, 'latest_notify': notify, 'notifications': [notify]})
    assert count == 2
    assert latest == notify

    assert await coord.handle_report_data({'notifications': [notify]}, notify) is True
    assert state['wakes'] == 1
    assert state['acks'] == ['evt-1']
    assert state['sounds'] == ['report']
    assert state['synths'] == [FIXED_SPEECH]
    assert len(state['wavs']) == 1 and state['wavs'][0][1] == 0.85
    assert state['events'] == [(
        'antigravity_notify',
        {
            'mode': 'card',
            'event_id': 'evt-1',
            'title': FIXED_TITLE,
            'summary': FIXED_SUMMARY,
            'speech_text': FIXED_SPEECH,
            'created_at': 12.5,
            'ttl_ms': CARD_TTL_MS,
        },
    )]

    # Duplicate event is skipped cleanly without waking or speaking again.
    assert await coord.handle_notify(notify) is False
    assert state['wakes'] == 1
    assert len(state['wavs']) == 1

    # Second unseen event reuses cached WAV without calling synth again.
    assert await coord.handle_notify({'kind': 'antigravity', 'event_id': 'evt-2'}) is True
    assert len(state['synths']) == 1
    assert len(state['wavs']) == 2


@pytest.mark.asyncio
async def test_batch_acks_and_persists_stale_ids_only_announces_latest(tmp_path: Path) -> None:
    coord, state = _make_coord(tmp_path, idle=True)
    notifies = [
        {'kind': 'antigravity', 'event_id': 'old-1'},
        {'kind': 'antigravity', 'event_id': 'old-2'},
        {'kind': 'other', 'event_id': 'skip-me'},
        {'kind': 'antigravity', 'event_id': 'latest-3'},
    ]
    await coord.handle_report_data({'notifications': notifies}, notifies[-1])

    assert [p['event_id'] for _, p in state['events']] == ['latest-3']
    assert set(state['acks']) == {'old-1', 'old-2', 'latest-3'}

    persisted = json.loads((tmp_path / 'seen_antigravity_ids.json').read_text(encoding='utf-8'))
    assert persisted == {'old-1': True, 'old-2': True, 'latest-3': True}


@pytest.mark.asyncio
async def test_stale_ack_failure_persists_false_and_retries_next_poll(tmp_path: Path) -> None:
    coord, state = _make_coord(tmp_path, idle=True, ack_results=[False, True, True])
    notifies = [
        {'kind': 'antigravity', 'event_id': 'old-1'},
        {'kind': 'antigravity', 'event_id': 'latest-2'},
    ]
    await coord.handle_report_data({'notifications': notifies}, notifies[-1])
    persisted = json.loads((tmp_path / 'seen_antigravity_ids.json').read_text(encoding='utf-8'))
    assert persisted['old-1'] is False
    assert persisted['latest-2'] is True

    await coord.handle_report_data({'notifications': notifies}, notifies[-1])
    assert state['acks'].count('old-1') == 2
    persisted = json.loads((tmp_path / 'seen_antigravity_ids.json').read_text(encoding='utf-8'))
    assert persisted['old-1'] is True


@pytest.mark.asyncio
async def test_deferred_speech_flushes_when_idle_and_expires_after_300s(tmp_path: Path) -> None:
    coord, state = _make_coord(tmp_path, idle=False)
    await coord.handle_notify({'kind': 'antigravity', 'event_id': 'busy-1'})
    assert state['events'][0][1]['mode'] == 'toast'
    assert state['synths'] == []
    assert state['wakes'] == 0

    # Still busy: deferred speech waits.
    assert await coord.flush_deferred_speech() is False
    assert state['synths'] == []

    # Becoming idle within TTL replays once.
    state['idle'] = True
    state['clock'].advance(DEFERRED_SPEECH_TTL_SECONDS - 1)
    assert await coord.handle_report_data({}, None) is True
    assert state['synths'] == [FIXED_SPEECH]
    assert len(state['wavs']) == 1

    # Expired deferred speech is discarded silently.
    state['idle'] = False
    await coord.handle_notify({'kind': 'antigravity', 'event_id': 'busy-2'})
    state['idle'] = True
    state['clock'].advance(DEFERRED_SPEECH_TTL_SECONDS + 1)
    assert await coord.flush_deferred_speech() is False
    assert len(state['wavs']) == 1


@pytest.mark.asyncio
async def test_seen_ids_trimmed_to_200_and_blank_event_ignored(tmp_path: Path) -> None:
    coord, state = _make_coord(tmp_path, idle=True)
    coord.seen_ids = {f'old-{i}': True for i in range(200)}

    assert await coord.handle_notify({'kind': 'antigravity', 'event_id': '   '}) is False
    assert state['events'] == []

    assert await coord.handle_notify({'kind': 'antigravity', 'event_id': 'evt-new'}) is True
    assert len(coord.seen_ids) == 200
    assert 'old-0' not in coord.seen_ids
    assert coord.seen_ids['evt-new'] is True


@pytest.mark.asyncio
async def test_restart_reloads_persisted_seen_ids_and_logs_warning_on_corrupt_json(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = tmp_path / 'seen_antigravity_ids.json'
    store.write_text('{not-valid-json', encoding='utf-8')
    coord, state = _make_coord(tmp_path, idle=True)
    with caplog.at_level(logging.WARNING):
        await coord.handle_notify({'kind': 'antigravity', 'event_id': 'evt-after-corrupt'})
    assert any('failed to read seen antigravity IDs' in r.message for r in caplog.records)
    assert state['acks'] == ['evt-after-corrupt']

    coord2, state2 = _make_coord(tmp_path, idle=True)
    assert await coord2.handle_notify({'kind': 'antigravity', 'event_id': 'evt-after-corrupt'}) is False
    assert state2['wavs'] == []
    assert state2['events'] == []


def test_persist_logs_warning_on_oserror(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    # Point store_path at an existing directory so replacing fails with OSError.
    bad_store = tmp_path / 'is_a_dir'
    bad_store.mkdir()
    coord = AntigravityNotifyCoordinator(store_path=bad_store)
    coord.seen_ids = {'evt-1': True}
    with caplog.at_level(logging.WARNING):
        coord.persist_seen()
    assert any('failed to persist seen antigravity IDs' in r.message for r in caplog.records)
