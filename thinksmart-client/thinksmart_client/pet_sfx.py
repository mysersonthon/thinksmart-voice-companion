"""Soft, short 48 kHz stereo touch sound effects for M2-2 pet interactions."""
import numpy as np

from .audio import OUT_RATE

PET_SFX_COOLDOWN = 0.22
PET_SFX_MAX_BUFFER = 0.25


def _stereo(mono):
    x = np.clip(mono, -1.0, 1.0).astype(np.float32)
    return np.repeat(x[:, None], 2, axis=1)


def _glide(f0, f1, dur, peak=0.13, curve=1.0):
    n = max(1, int(OUT_RATE * dur))
    t = np.arange(n, dtype=np.float64) / OUT_RATE
    u = t / dur
    freqs = f0 + (f1 - f0) * (u ** curve)
    phase = 2.0 * np.pi * np.cumsum(freqs) / OUT_RATE
    env = np.minimum(1.0, t / 0.008) * np.exp(-4.2 * u)
    fade_out = min(n, int(OUT_RATE * 0.015))
    env[-fade_out:] *= np.linspace(1.0, 0.0, fade_out)
    wave = np.sin(phase) * env
    top = float(np.max(np.abs(wave))) or 1.0
    return _stereo(wave * (peak / top))


def _chime(notes, gap=0.06, peak=0.13, dur=0.22):
    n_note = max(1, int(OUT_RATE * dur))
    t = np.arange(n_note, dtype=np.float64) / OUT_RATE
    total = int(OUT_RATE * (gap * max(0, len(notes) - 1) + dur))
    out = np.zeros(total, dtype=np.float64)
    for i, f in enumerate(notes):
        tone = (
            np.sin(2.0 * np.pi * f * t) * np.exp(-9.5 * t)
            + 0.25 * np.sin(2.0 * np.pi * 2.0 * f * t) * np.exp(-18.0 * t)
        ) * np.minimum(1.0, t / 0.003)
        start = int(OUT_RATE * gap * i)
        out[start:start + n_note] += tone
    fade = min(len(out), int(OUT_RATE * 0.015))
    out[-fade:] *= np.linspace(1.0, 0.0, fade)
    top = float(np.max(np.abs(out))) or 1.0
    return _stereo(out * (peak / top))


def _dodge_zip():
    up = _glide(520.0, 1080.0, 0.075, peak=0.12, curve=0.8)
    down = _glide(1040.0, 680.0, 0.085, peak=0.10, curve=1.2)
    return np.concatenate([up, down], axis=0)


def build_pet_sounds():
    """Pre-render all 7 gentle touch sound effects once at startup."""
    return {
        'poke': _glide(480.0, 980.0, 0.085, peak=0.13, curve=0.75),
        'dodge': _dodge_zip(),
        'dizzy': _chime([988.0, 784.0, 932.0, 698.0], gap=0.055, peak=0.11, dur=0.15),
        'shy': _glide(740.0, 460.0, 0.14, peak=0.10, curve=1.1),
        'tickle': _chime([784.0, 988.0, 1175.0, 1568.0], gap=0.048, peak=0.13, dur=0.15),
        'pet': _chime([784.0, 988.0], gap=0.07, peak=0.12, dur=0.22),
        'starry': _chime([784.0, 1175.0, 1568.0], gap=0.055, peak=0.13, dur=0.24),
    }
