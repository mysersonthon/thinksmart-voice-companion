"""Wake word spotting with sherpa-onnx (open vocabulary: keywords are written as pinyin tokens)."""
import collections
import logging
import pathlib
import tempfile
import time

import numpy as np
import sherpa_onnx  # type: ignore[import-not-found]

log = logging.getLogger(__name__)

REFRACTORY = 2.0  # seconds after a hit during which the same speech can't wake again
# Feed the model 40 ms at a time with one thread (onnxruntime's worker threads spin while waiting:
# two threads + a decode every 20 ms cost ~1.7 cores idle on this device). It decodes only once it
# has a whole chunk, so smaller batches cost little; with 100 ms the wake word was reported ~40 ms
# later on average (eval: 398 -> 361 ms after the end of the word)
BATCH = 640
# Decoding costs ~37% of a core; in a quiet room skip it. Speech starts the decoder again
# together with the quiet audio just before it (PREROLL batches, ~0.1 s), so the start of the wake
# word isn't lost.
QUIET_RMS = 10 ** (-50 / 20)
PREROLL = 6
# Batches (1 s) to keep decoding after the sound stops. The model needs ~0.5 s after a keyword
# to report it; with 0.5 s a quietly spoken wake word (-48 dBFS) was often reported only when the
# next sound started the decoder again (21 of 250 hits; 1 with 1 s; eval/wake)
HANGOVER = 25
RECENT = 3.0  # seconds of audio kept for a second look at a hit (wake_verify.py)
MISS_LOG_INTERVAL = 30.0  # seconds: throttle speech-without-hit diagnostics
DEFAULT_GAIN_DB = 6.0  # anti-saturation default front-end gain
MIN_GAIN_DB = -20.0
MAX_GAIN_DB = 8.0


class Kws:
    def __init__(self, model_dir, keywords, score=2.0, threshold=0.25, paths=16, gain_db=DEFAULT_GAIN_DB):
        """keywords: lines like 'x iǎo m ài x iǎo m ài @小麦小麦'. gain_db: applied to what the model
        hears (clamped to <= 8 dB to avoid far-field TV saturation)."""
        self._paths = max(1, int(paths))
        try:
            raw_gain = DEFAULT_GAIN_DB if gain_db is None or isinstance(gain_db, bool) else float(gain_db)
        except (TypeError, ValueError):
            log.warning('invalid kws gain_db %r, using %.1f dB', gain_db, DEFAULT_GAIN_DB)
            raw_gain = DEFAULT_GAIN_DB
        self._gain_db = max(MIN_GAIN_DB, min(MAX_GAIN_DB, raw_gain))
        if self._gain_db != raw_gain:
            log.warning('kws gain_db %.1f dB clamped to %.1f dB (max %.1f dB)', raw_gain, self._gain_db, MAX_GAIN_DB)
        # sherpa-onnx only takes keywords from a file, and reads it here once
        with tempfile.NamedTemporaryFile('w', suffix='.txt', encoding='utf-8', delete=False) as kw_file:
            kw_path = pathlib.Path(kw_file.name)
            kw_file.write('\n'.join(keywords) + '\n')
        try:
            self._spotter = sherpa_onnx.KeywordSpotter(
                tokens=f'{model_dir}/tokens.txt',
                encoder=f'{model_dir}/encoder.onnx',
                decoder=f'{model_dir}/decoder.onnx',
                joiner=f'{model_dir}/joiner.onnx',
                keywords_file=str(kw_path),
                num_threads=1,
                max_active_paths=self._paths,
                keywords_score=score,
                keywords_threshold=threshold,
                num_trailing_blanks=1,
                provider='cpu',
            )
        finally:
            kw_path.unlink(missing_ok=True)
        self._stream = self._spotter.create_stream()
        self._gain = 10 ** (self._gain_db / 20)
        self._last_hit = 0.0
        self._peak_rms = 0.0
        self._last_miss_log = -MISS_LOG_INTERVAL
        self._pending = []
        self._pending_n = 0
        self._hang = 0
        self._preroll = collections.deque(maxlen=PREROLL)
        self._recent = collections.deque()
        self._recent_n = 0
        log.info(
            'kws ready: keywords=%d paths=%d gain=%.1f dB score=%.2f threshold=%.2f',
            len(keywords), self._paths, self._gain_db, score, threshold,
        )

    def recent(self):
        """The last RECENT seconds of audio fed in (ends where the last hit was found)."""
        return np.concatenate(self._recent) if self._recent else np.zeros(0, np.float32)

    def _log_miss(self, now):
        peak, self._peak_rms = self._peak_rms, 0.0
        if peak <= 0.0 or now - self._last_miss_log < MISS_LOG_INTERVAL:
            return
        self._last_miss_log = now
        peak_db = 20.0 * float(np.log10(max(peak, 1e-12)))
        log.info(
            'kws speech without hit: peak=%.1f dBFS gain=%.1f dB paths=%d',
            peak_db, self._gain_db, self._paths,
        )

    def _flush_preroll(self, rate):
        if self._hang == 0 and self._preroll:
            scaled_preroll = np.clip(np.concatenate(self._preroll) * self._gain, -1.0, 1.0)
            self._stream.accept_waveform(rate, scaled_preroll)
            self._preroll.clear()

    def _gate(self, batch, rms, rate):
        if rms >= QUIET_RMS:
            self._peak_rms = max(self._peak_rms, rms)
            self._flush_preroll(rate)
            self._hang = HANGOVER
            return True
        if self._hang == 0:
            self._preroll.append(batch)
            return False
        self._hang -= 1
        if self._hang == 0:
            self._log_miss(time.monotonic())
        return True

    def _push_recent(self, samples, rate):
        self._recent.append(samples)
        self._recent_n += len(samples)
        while self._recent_n - len(self._recent[0]) >= RECENT * rate:
            self._recent_n -= len(self._recent.popleft())

    def _decode_ready(self):
        while self._spotter.is_ready(self._stream):
            self._spotter.decode_stream(self._stream)
            hit = self._spotter.get_result(self._stream)
            if not hit:
                continue
            self._spotter.reset_stream(self._stream)
            self._peak_rms = 0.0
            now = time.monotonic()
            if now - self._last_hit >= REFRACTORY:
                self._last_hit = now
                return hit
        return None

    def feed(self, samples, rate=16000):
        """Returns the keyword's label when it was just spoken, else None."""
        self._push_recent(samples, rate)
        self._pending.append(samples)
        self._pending_n += len(samples)
        if self._pending_n < BATCH:
            return None
        batch = np.concatenate(self._pending)
        self._pending, self._pending_n = [], 0
        rms = float(np.sqrt(np.mean(batch ** 2)))
        if not self._gate(batch, rms, rate):
            return None
        self._stream.accept_waveform(rate, np.clip(batch * self._gain, -1.0, 1.0))
        return self._decode_ready()
