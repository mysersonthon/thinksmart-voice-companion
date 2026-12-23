"""Local speaker recognition, voiceprint enrollment, command fallback, and quiet crab greeting."""
from __future__ import annotations

import json
import logging
import pathlib
import re
import threading
import time
from typing import Any

import numpy as np

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
ROLES = {'dad': '爸爸', 'crab': '小螃蟹'}
DEFAULT_ROLE = 'dad'

ENROLL_MIN_SPEECH_S = 2.6
ENROLL_TARGET_SPEECH_S = 3.2
ENROLL_MAX_SECONDS = 5.0

VERIFY_THRESHOLD = 0.56
VERIFY_MARGIN = 0.06
SINGLE_VERIFY_THRESHOLD = 0.60
AMBIENT_THRESHOLD = 0.78
AMBIENT_SINGLE_THRESHOLD = 0.85
AMBIENT_MARGIN = 0.14
AMBIENT_MIN_SPEECH_S = 1.0
AMBIENT_MAX_SPEECH_S = 6.0
AMBIENT_MIN_RMS = 0.025
AMBIENT_TV_SUPPRESS_SECONDS = 300.0

DEFAULT_QUIET_SECONDS = 900
DEFAULT_COOLDOWN_SECONDS = 5400

SPEECH_RMS_GATE = 0.012
SILERO_WINDOW = 512

_CLEAN_RE = re.compile(r'[\s，。！？；：、,.!?;:~～"\'“”‘’（）()【】\[\]]+')
_CRAB_CMD_RE = re.compile(
    r'(?:我是|现在是|这是)(?:小螃蟹|宝宝)|'
    r'(?:切换|切|换|改|打开|开启|进入)(?:为|成|到)?(?:小螃蟹|宝宝)(?:模式)?|'
    r'^(?:小螃蟹|宝宝)模式$'
)
_DAD_CMD_RE = re.compile(
    r'(?:我是|现在是|这是)(?:爸爸|你爸)|'
    r'(?:切换|切|换|改|打开|开启|进入)(?:为|成|到)?爸爸(?:模式)?|'
    r'^爸爸模式$'
)
_QUESTION_RE = re.compile(r'(什么意思|是什么|啥意思|怎么用|了吗|吗$|呢$|？|\?)')


def match_speaker_command(text: str) -> str | None:
    """Match an explicit spoken/text role switch command ('dad' or 'crab')."""
    raw = str(text or '').strip()
    cleaned = _CLEAN_RE.sub('', raw).lower()
    if not cleaned or _QUESTION_RE.search(raw):
        return None
    if _CRAB_CMD_RE.search(cleaned):
        return 'crab'
    if _DAD_CMD_RE.search(cleaned):
        return 'dad'
    return None


def cosine_similarity(a: np.ndarray | list[float], b: np.ndarray | list[float]) -> float:
    """Cosine similarity between two 1D embedding vectors."""
    va = np.asarray(a, dtype=np.float32)
    vb = np.asarray(b, dtype=np.float32)
    na = float(np.linalg.norm(va))
    nb = float(np.linalg.norm(vb))
    if na <= 1e-8 or nb <= 1e-8 or va.shape != vb.shape:
        return 0.0
    return float(np.dot(va, vb) / (na * nb))


def _trim_silence_rms(samples: np.ndarray, gate: float = SPEECH_RMS_GATE) -> np.ndarray:
    """Fallback speech extractor using 20ms frame RMS gating."""
    if len(samples) < 320:
        return samples
    step = 320
    kept = []
    for i in range(0, len(samples) - step + 1, step):
        seg = samples[i:i + step]
        if float(np.sqrt(np.mean(seg ** 2))) >= gate:
            kept.append(seg)
    return np.concatenate(kept) if kept else np.zeros(0, dtype=np.float32)


class LocalSpeakerEngine:
    """Thin wrapper over sherpa-onnx speaker embedding extractor and Silero VAD."""

    def __init__(self, model_dir: pathlib.Path | str):
        self.model_dir = pathlib.Path(model_dir)
        self.extractor = None
        self.vad_cfg = None
        self.ambient_vad = None
        self.available = False
        self._load_error = ''
        self._init_models()

    def _init_vad(self, sherpa_onnx: Any, vad_model: pathlib.Path) -> None:
        if not vad_model.exists():
            return
        self.vad_cfg = sherpa_onnx.VadModelConfig(
            silero_vad=sherpa_onnx.SileroVadModelConfig(
                model=str(vad_model), threshold=0.5,
                min_silence_duration=0.45, min_speech_duration=0.25,
                window_size=SILERO_WINDOW,
            ),
            sample_rate=SAMPLE_RATE, num_threads=1, provider='cpu',
        )
        self.ambient_vad = sherpa_onnx.VoiceActivityDetector(self.vad_cfg, buffer_size_in_seconds=12)

    def _init_models(self) -> None:
        spk_model = self.model_dir / 'campplus.onnx'
        if not spk_model.exists():
            self._load_error = f'missing {spk_model}'
            return
        try:
            import sherpa_onnx  # type: ignore[import-not-found]
            cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                model=str(spk_model), num_threads=1, provider='cpu', debug=False,
            )
            self.extractor = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
            self._init_vad(sherpa_onnx, self.model_dir / 'silero_vad.onnx')
            self.available = True
        except Exception as e:  # noqa: BLE001
            log.warning('speaker models failed to load: %s', e)
            self._load_error = str(e)
            self.extractor = None
            self.available = False

    def _run_silero_vad(self, arr: np.ndarray) -> np.ndarray | None:
        import sherpa_onnx  # type: ignore[import-not-found]
        vad = sherpa_onnx.VoiceActivityDetector(self.vad_cfg, buffer_size_in_seconds=15)
        for i in range(0, len(arr) - SILERO_WINDOW + 1, SILERO_WINDOW):
            vad.accept_waveform(arr[i:i + SILERO_WINDOW])
        vad.flush()
        segs = []
        while not vad.empty():
            segs.append(np.asarray(vad.front.samples, dtype=np.float32))
            vad.pop()
        return np.concatenate(segs) if segs else None

    def filter_speech(self, samples: np.ndarray) -> np.ndarray:
        """Keep voiced segments via Silero VAD (or RMS gate fallback)."""
        arr = np.asarray(samples, dtype=np.float32).reshape(-1)
        if len(arr) == 0 or self.vad_cfg is None:
            return arr if len(arr) == 0 else _trim_silence_rms(arr)
        try:
            voiced = self._run_silero_vad(arr)
            return voiced if voiced is not None else _trim_silence_rms(arr)
        except Exception as e:  # noqa: BLE001
            log.warning('vad filter failed, using rms fallback: %s', e)
            return _trim_silence_rms(arr)

    def extract_embedding(self, samples: np.ndarray, filter_vad: bool = True) -> list[float] | None:
        """Compute L2-normalized embedding from 16 kHz mono float32 audio."""
        if not self.available or self.extractor is None:
            return None
        voiced = self.filter_speech(samples) if filter_vad else np.asarray(samples, dtype=np.float32)
        if len(voiced) < int(SAMPLE_RATE * 0.5):
            return None
        stream = self.extractor.create_stream()
        stream.accept_waveform(SAMPLE_RATE, voiced.tolist())
        stream.input_finished()
        if not self.extractor.is_ready(stream):
            return None
        emb = np.asarray(self.extractor.compute(stream), dtype=np.float32)
        norm = float(np.linalg.norm(emb))
        if norm <= 1e-8:
            return None
        return (emb / norm).tolist()

    def reset_ambient_vad(self) -> None:
        if self.ambient_vad is not None:
            self.ambient_vad.reset()

    def push_ambient_samples(self, samples: np.ndarray) -> np.ndarray | None:
        """Feed 16 kHz blocks into ambient VAD; returns completed speech segment if ready."""
        if self.ambient_vad is None:
            return None
        arr = np.asarray(samples, dtype=np.float32).reshape(-1)
        for i in range(0, len(arr) - SILERO_WINDOW + 1, SILERO_WINDOW):
            self.ambient_vad.accept_waveform(arr[i:i + SILERO_WINDOW])
        latest = None
        while not self.ambient_vad.empty():
            seg = np.asarray(self.ambient_vad.front.samples, dtype=np.float32)
            self.ambient_vad.pop()
            if len(seg) >= int(SAMPLE_RATE * AMBIENT_MIN_SPEECH_S):
                latest = seg
        return latest


def score_profiles(
    embedding: list[float] | np.ndarray | None,
    profiles: dict[str, dict[str, Any]],
    threshold: float,
    margin: float,
) -> tuple[str | None, float, dict[str, float]]:
    """Score an embedding against enrolled speaker profiles."""
    if embedding is None or not profiles:
        return None, 0.0, {}
    scores = {
        role: round(cosine_similarity(embedding, info['embedding']), 4)
        for role, info in profiles.items()
        if role in ROLES and info.get('embedding')
    }
    if not scores:
        return None, 0.0, {}
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    best_role, best_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else 0.0
    if best_score < threshold:
        return None, best_score, scores
    if len(ranked) > 1 and (best_score - second_score) < margin:
        return None, best_score, scores
    return best_role, best_score, scores


class SpeakerStore:
    """Atomic JSON persistence for speaker embeddings and preferences."""

    def __init__(self, path: pathlib.Path | str):
        self.path = pathlib.Path(path)

    def load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            return data if isinstance(data, dict) else {}
        except (FileNotFoundError, ValueError, OSError):
            return {}

    def save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        tmp.replace(self.path)


class SpeakerManager:
    """Coordinates speaker role state, local voiceprint enrollment, and quiet crab greetings."""

    def __init__(
        self,
        model_dir: pathlib.Path | str,
        store_path: pathlib.Path | str,
        auto_greet: bool = False,
        quiet_seconds: float = DEFAULT_QUIET_SECONDS,
        cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS,
        initial_role: str = DEFAULT_ROLE,
        engine: Any = None,
        now_fn=None,
    ):
        self.engine = engine if engine is not None else LocalSpeakerEngine(model_dir)
        self.store = SpeakerStore(store_path)
        self._now = now_fn or time.monotonic
        self._lock = threading.Lock()

        saved = self.store.load()
        saved_role = saved.get('current_role')
        self.role = saved_role if saved_role in ROLES else (initial_role if initial_role in ROLES else DEFAULT_ROLE)
        self.source = 'saved' if saved_role in ROLES else 'default'
        self.auto_greet = bool(saved['auto_greet']) if 'auto_greet' in saved else bool(auto_greet)
        self.quiet_seconds = max(5.0, float(quiet_seconds))
        self.cooldown_seconds = max(10.0, float(cooldown_seconds))
        self.profiles: dict[str, dict[str, Any]] = self._sanitize_profiles(saved.get('profiles'))

        now = self._now()
        self.last_activity = now
        self.last_greet = 0.0
        self.greeting = False
        self.greet_text = ''
        self._enroll: dict[str, Any] | None = None
        self._ambient_buf = np.zeros(0, dtype=np.float32)

    @staticmethod
    def _sanitize_profiles(raw: Any) -> dict[str, dict[str, Any]]:
        if not isinstance(raw, dict):
            return {}
        out = {}
        for role, info in raw.items():
            if role in ROLES and isinstance(info, dict) and isinstance(info.get('embedding'), list) and info['embedding']:
                out[role] = {
                    'embedding': [float(x) for x in info['embedding']],
                    'updated_at': float(info.get('updated_at') or 0.0),
                }
        return out

    def _persist(self) -> None:
        self.store.save({
            'current_role': self.role,
            'auto_greet': self.auto_greet,
            'profiles': self.profiles,
        })

    def label(self, role: str | None = None) -> str:
        return ROLES.get(role or self.role, ROLES[DEFAULT_ROLE])

    def view(self) -> dict[str, Any]:
        with self._lock:
            enr = None
            if self._enroll is not None:
                elapsed = max(0.0, self._now() - self._enroll['started'])
                speech_s = self._enroll['speech_samples'] / SAMPLE_RATE
                pct = min(100, int(max(speech_s / ENROLL_TARGET_SPEECH_S, elapsed / ENROLL_MAX_SECONDS) * 100))
                enr = {
                    'role': self._enroll['role'],
                    'label': ROLES[self._enroll['role']],
                    'progress': pct,
                    'speech_seconds': round(speech_s, 1),
                    'level': round(self._enroll['last_rms'], 4),
                }
            return {
                'role': self.role,
                'label': self.label(),
                'source': self.source,
                'enrolled': {r: (r in self.profiles) for r in ROLES},
                'enrolling': enr,
                'auto_greet': self.auto_greet,
                'greeting': self.greeting,
                'greet_text': self.greet_text,
                'model_ready': bool(self.engine.available),
            }

    def select(self, role: str, source: str = 'manual') -> bool:
        if role not in ROLES:
            raise ValueError(f'unknown role: {role!r}')
        with self._lock:
            changed = (role != self.role) or (source != self.source)
            self.role = role
            self.source = source
            self._persist()
            return changed

    def set_auto_greet(self, enabled: bool) -> bool:
        with self._lock:
            self.auto_greet = bool(enabled)
            self._persist()
            return self.auto_greet

    def apply_command(self, text: str) -> str | None:
        matched = match_speaker_command(text)
        if not matched:
            return None
        self.select(matched, source='command')
        self.mark_activity()
        return matched

    def mark_activity(self, now: float | None = None) -> None:
        with self._lock:
            self.last_activity = self._now() if now is None else float(now)

    def mark_greeted(self, text: str = '', now: float | None = None) -> None:
        with self._lock:
            self.last_greet = self._now() if now is None else float(now)
            self.greeting = True
            self.greet_text = text

    def clear_greeting(self) -> None:
        with self._lock:
            self.greeting = False
            self.greet_text = ''

    def is_enrolling(self) -> bool:
        with self._lock:
            return self._enroll is not None

    def start_enroll(self, role: str) -> dict[str, Any]:
        if role not in ROLES:
            raise ValueError(f'unknown role: {role!r}')
        if not self.engine.available:
            raise RuntimeError('本地声纹模型尚未就绪')
        with self._lock:
            self._enroll = {
                'role': role,
                'started': self._now(),
                'chunks': [],
                'speech_samples': 0,
                'last_rms': 0.0,
                'finishing': False,
            }
            self.last_activity = self._now()
        return self.view()

    def cancel_enroll(self) -> bool:
        with self._lock:
            had = self._enroll is not None
            self._enroll = None
            return had

    def feed_enroll(self, block: np.ndarray) -> tuple[bool, bool]:
        """Feed 16 kHz mono block during enrollment; returns (finished_now, progress_tick)."""
        arr = np.asarray(block, dtype=np.float32).reshape(-1)
        rms = float(np.sqrt(np.mean(arr ** 2))) if len(arr) else 0.0
        with self._lock:
            enr = self._enroll
            if enr is None or enr['finishing']:
                return False, False
            enr['chunks'].append(arr.copy())
            enr['last_rms'] = rms
            if rms >= SPEECH_RMS_GATE:
                enr['speech_samples'] += len(arr)
            elapsed = self._now() - enr['started']
            speech_s = enr['speech_samples'] / SAMPLE_RATE
            done = speech_s >= ENROLL_TARGET_SPEECH_S or elapsed >= ENROLL_MAX_SECONDS
            if done:
                enr['finishing'] = True
            return done, True

    def finalize_enroll(self) -> dict[str, Any]:
        """Extract embedding from collected enrollment audio and store it."""
        with self._lock:
            enr = self._enroll
            if enr is None:
                return {'ok': False, 'error': '没有正在进行的声纹录制'}
            role = enr['role']
            audio = np.concatenate(enr['chunks']) if enr['chunks'] else np.zeros(0, dtype=np.float32)
            speech_s = enr['speech_samples'] / SAMPLE_RATE
            self._enroll = None

        if speech_s < 1.2 or len(audio) < SAMPLE_RATE:
            return {'ok': False, 'role': role, 'error': '声音太小或太短了，请靠近一点说 3 秒以上'}
        emb = self.engine.extract_embedding(audio, filter_vad=True)
        if emb is None:
            return {'ok': False, 'role': role, 'error': '没有提取到清晰人声，请再试一次'}
        with self._lock:
            self.profiles[role] = {'embedding': emb, 'updated_at': time.time()}
            self.role = role
            self.source = 'enroll'
            self._persist()
        return {'ok': True, 'role': role, 'label': ROLES[role]}

    def delete_voiceprint(self, role: str) -> bool:
        if role not in ROLES:
            raise ValueError(f'unknown role: {role!r}')
        with self._lock:
            existed = self.profiles.pop(role, None) is not None
            self._persist()
            return existed

    def identify_audio(
        self,
        samples: np.ndarray,
        threshold: float = VERIFY_THRESHOLD,
        margin: float = VERIFY_MARGIN,
        allow_single: bool = True,
        apply: bool = True,
    ) -> tuple[str | None, float]:
        """Run local voiceprint identification (both enrolled, or single profile with stricter threshold)."""
        with self._lock:
            if not self.profiles or not self.engine.available:
                return None, 0.0
            if len(self.profiles) < 2 and not allow_single:
                return None, 0.0
            profiles = dict(self.profiles)
        arr = np.asarray(samples, dtype=np.float32).reshape(-1)
        if len(arr) < int(SAMPLE_RATE * 0.6):
            return None, 0.0
        eff_threshold = max(threshold, SINGLE_VERIFY_THRESHOLD) if len(profiles) == 1 else threshold
        emb = self.engine.extract_embedding(arr, filter_vad=True)
        role, score, _ = score_profiles(emb, profiles, eff_threshold, margin)
        if role and apply:
            self.select(role, source='voiceprint')
        return role, score

    def should_listen_ambient(
        self, *, is_idle: bool, sleeping: bool, mic_on: bool, ringing: bool, now: float | None = None,
    ) -> bool:
        """True only when quiet greeting for crab is permitted and past silence/cooldown gates."""
        t = self._now() if now is None else float(now)
        with self._lock:
            if not self.auto_greet or 'crab' not in self.profiles or not self.engine.available:
                return False
            if self._enroll is not None or self.greeting:
                return False
            if not is_idle or sleeping or not mic_on or ringing:
                return False
            if (t - self.last_activity) < self.quiet_seconds:
                return False
            return not (self.last_greet > 0.0 and (t - self.last_greet) < self.cooldown_seconds)

    def feed_ambient(self, block: np.ndarray) -> np.ndarray | None:
        """Accumulate 16 kHz blocks into ambient VAD and emit a speech segment when finished."""
        arr = np.asarray(block, dtype=np.float32).reshape(-1)
        if len(arr) == 0:
            return None
        if self.engine.ambient_vad is None:
            return None
        self._ambient_buf = np.concatenate([self._ambient_buf, arr])
        if len(self._ambient_buf) < SILERO_WINDOW:
            return None
        usable = (len(self._ambient_buf) // SILERO_WINDOW) * SILERO_WINDOW
        chunk = self._ambient_buf[:usable]
        self._ambient_buf = self._ambient_buf[usable:]
        return self.engine.push_ambient_samples(chunk)

    def check_ambient_crab(self, segment: np.ndarray) -> tuple[bool, float]:
        """Verify with near-field energy and high-confidence thresholds whether ambient speech is 小螃蟹."""
        with self._lock:
            if not self.auto_greet or 'crab' not in self.profiles or not self.engine.available:
                return False, 0.0
            profiles = dict(self.profiles)
        arr = np.asarray(segment, dtype=np.float32).reshape(-1)
        if len(arr) < int(SAMPLE_RATE * AMBIENT_MIN_SPEECH_S) or len(arr) > int(SAMPLE_RATE * AMBIENT_MAX_SPEECH_S):
            return False, 0.0
        rms = float(np.sqrt(np.mean(arr ** 2)))
        if rms < AMBIENT_MIN_RMS:
            return False, 0.0
        eff_threshold = max(AMBIENT_THRESHOLD, AMBIENT_SINGLE_THRESHOLD) if len(profiles) == 1 else AMBIENT_THRESHOLD
        emb = self.engine.extract_embedding(arr, filter_vad=False)
        role, score, _ = score_profiles(emb, profiles, eff_threshold, AMBIENT_MARGIN)
        return role == 'crab', score
