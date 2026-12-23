"""Unit tests for M2-7 local speaker recognition, enrollment, command fallback, and quiet crab greeting."""
import numpy as np
import pytest

from thinksmart_client import speaker_id


class _FakeEngine:
    def __init__(self, available=True, vec_map=None):
        self.available = available
        self.vec_map = vec_map or {}
        self.ambient_vad = object()
        self.pending_segment = None

    def extract_embedding(self, samples, filter_vad=True):
        if not self.available:
            return None
        arr = np.asarray(samples, dtype=np.float32)
        if len(arr) < 10:
            return None
        mean_val = float(np.mean(arr))
        if mean_val > 0.25:
            return self.vec_map.get('crab', [0.0, 1.0, 0.0, 0.0])
        if mean_val < -0.25:
            return self.vec_map.get('dad', [1.0, 0.0, 0.0, 0.0])
        return [0.5, 0.5, 0.5, 0.5]

    def push_ambient_samples(self, _samples):
        seg = self.pending_segment
        self.pending_segment = None
        return seg


def test_match_speaker_command():
    assert speaker_id.match_speaker_command('我是小螃蟹！') == 'crab'
    assert speaker_id.match_speaker_command('切到宝宝模式吧') == 'crab'
    assert speaker_id.match_speaker_command('切换为宝宝模式') == 'crab'
    assert speaker_id.match_speaker_command('我是爸爸') == 'dad'
    assert speaker_id.match_speaker_command('切到爸爸模式') == 'dad'
    assert speaker_id.match_speaker_command('宝宝模式是什么意思？') is None
    assert speaker_id.match_speaker_command('切换成宝宝模式了吗') is None
    assert speaker_id.match_speaker_command('今天天气怎么样') is None


def test_enroll_identify_and_delete(tmp_path):
    clock = [100.0]
    engine = _FakeEngine()
    mgr = speaker_id.SpeakerManager(
        model_dir=tmp_path,
        store_path=tmp_path / 'speakers.json',
        engine=engine,
        now_fn=lambda: clock[0],
    )
    assert mgr.view()['role'] == 'dad'
    assert mgr.view()['enrolled'] == {'dad': False, 'crab': False}

    # Enroll crab with voiced audio
    mgr.start_enroll('crab')
    voiced_crab = np.full(1600, 0.35, dtype=np.float32)
    for _ in range(32):
        clock[0] += 0.1
        done, _ = mgr.feed_enroll(voiced_crab)
        if done:
            break
    res = mgr.finalize_enroll()
    assert res['ok'] is True
    assert res['role'] == 'crab'
    assert mgr.view()['enrolled']['crab'] is True

    # Single-profile enrollment matches when allow_single=True and respects allow_single=False
    mgr.select('dad', source='manual')
    role_blocked, _ = mgr.identify_audio(np.full(16000, 0.35, dtype=np.float32), allow_single=False)
    assert role_blocked is None
    assert mgr.view()['role'] == 'dad'
    role_single, _ = mgr.identify_audio(np.full(16000, 0.35, dtype=np.float32), allow_single=True)
    assert role_single == 'crab'
    assert mgr.view()['role'] == 'crab'

    # Enroll dad with distinct audio (now both enrolled -> auto switch works)
    mgr.start_enroll('dad')
    voiced_dad = np.full(1600, -0.35, dtype=np.float32)
    for _ in range(32):
        clock[0] += 0.1
        done, _ = mgr.feed_enroll(voiced_dad)
        if done:
            break
    assert mgr.finalize_enroll()['role'] == 'dad'

    # Identify crab audio switches role
    role, score = mgr.identify_audio(np.full(16000, 0.35, dtype=np.float32))
    assert role == 'crab'
    assert score >= 0.99
    assert mgr.view()['role'] == 'crab'

    # Command fallback switches back to dad
    assert mgr.apply_command('我是爸爸') == 'dad'
    assert mgr.view()['role'] == 'dad'

    # Delete crab voiceprint persists
    assert mgr.delete_voiceprint('crab') is True
    reloaded = speaker_id.SpeakerManager(
        model_dir=tmp_path, store_path=tmp_path / 'speakers.json', engine=engine,
    )
    assert reloaded.view()['enrolled'] == {'dad': True, 'crab': False}


def test_quiet_ambient_greeting_gates_and_cooldown(tmp_path):
    clock = [1000.0]
    engine = _FakeEngine()
    mgr = speaker_id.SpeakerManager(
        model_dir=tmp_path,
        store_path=tmp_path / 'speakers.json',
        auto_greet=True,
        quiet_seconds=900,
        cooldown_seconds=5400,
        engine=engine,
        now_fn=lambda: clock[0],
    )
    mgr.profiles['crab'] = {'embedding': [0.0, 1.0, 0.0, 0.0], 'updated_at': 1.0}
    mgr.profiles['dad'] = {'embedding': [1.0, 0.0, 0.0, 0.0], 'updated_at': 1.0}

    # Not quiet long enough
    assert mgr.should_listen_ambient(is_idle=True, sleeping=False, mic_on=True, ringing=False) is False

    # Past 15 min quiet gate, but blocked during sleep hours / non-idle / mic off
    clock[0] += 950.0
    assert mgr.should_listen_ambient(is_idle=True, sleeping=True, mic_on=True, ringing=False) is False
    assert mgr.should_listen_ambient(is_idle=False, sleeping=False, mic_on=True, ringing=False) is False
    assert mgr.should_listen_ambient(is_idle=True, sleeping=False, mic_on=False, ringing=False) is False
    assert mgr.should_listen_ambient(is_idle=True, sleeping=False, mic_on=True, ringing=False) is True

    # Dad speaking ambiently does NOT trigger crab greeting
    ok_dad, _ = mgr.check_ambient_crab(np.full(16000, -0.35, dtype=np.float32))
    assert ok_dad is False

    # Crab speaking ambiently DOES trigger greeting, then enters 90 min cooldown
    ok_crab, _ = mgr.check_ambient_crab(np.full(16000, 0.35, dtype=np.float32))
    assert ok_crab is True
    mgr.mark_greeted('小螃蟹来啦')
    mgr.clear_greeting()
    assert mgr.should_listen_ambient(is_idle=True, sleeping=False, mic_on=True, ringing=False) is False

    # After 90 min cooldown + quiet gate, allowed again
    clock[0] += 5450.0
    assert mgr.should_listen_ambient(is_idle=True, sleeping=False, mic_on=True, ringing=False) is True

    # Toggle off disables immediately
    mgr.set_auto_greet(False)
    assert mgr.should_listen_ambient(is_idle=True, sleeping=False, mic_on=True, ringing=False) is False
