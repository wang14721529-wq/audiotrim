"""Envelope and spectral flatness analysis used to find where music starts/ends."""
from __future__ import annotations

import array
import cmath
import math
from dataclasses import dataclass
from typing import List, Optional, Sequence

FULL_SCALE = 32768.0
FLOOR_DB = -120.0


def envelope_db(samples: array.array, rate: int, window: float = 0.01) -> List[float]:
    """RMS level in dBFS for consecutive ``window``-second blocks."""
    n = max(1, int(rate * window))
    out: List[float] = []
    for i in range(0, len(samples), n):
        block = samples[i:i + n]
        if not block:
            break
        ms = sum(s * s for s in block) / len(block)
        rms = math.sqrt(ms) / FULL_SCALE
        out.append(20 * math.log10(rms) if rms > 0 else FLOOR_DB)
    return out


@dataclass
class TrimPoints:
    start: float  # seconds to keep from
    end: float    # seconds to keep until
    duration: float

    @property
    def removed(self) -> float:
        return self.duration - (self.end - self.start)

    @property
    def is_noop(self) -> bool:
        return self.start <= 0.0005 and self.end >= self.duration - 0.0005


def find_trim_points(
    env: List[float],
    duration: float,
    window: float = 0.01,
    head_db: float = -40.0,
    tail_db: float = -45.0,
    head_pad: float = 0.15,
    tail_pad: float = 0.30,
) -> Optional[TrimPoints]:
    """Locate where to cut the head and tail.

    * head: first block louder than ``head_db``, minus ``head_pad`` seconds
    * tail: last block louder than ``tail_db``, plus ``tail_pad`` seconds, so the
      natural decay / reverb tail is preserved.

    Only the *ends* are examined -- silence inside the track (rests, pauses
    between phrases) is never touched.  Returns ``None`` for a track that is
    entirely silent.
    """
    first = next((i for i, v in enumerate(env) if v > head_db), None)
    if first is None:
        return None
    last = max(i for i, v in enumerate(env) if v > tail_db) if any(v > tail_db for v in env) else first
    start = max(0.0, first * window - head_pad)
    end = min(duration, (last + 1) * window + tail_pad)
    if end <= start:
        return None
    return TrimPoints(start=start, end=end, duration=duration)


def _fft_radix2(x: List[complex]) -> List[complex]:
    """Cooley-Tukey radix-2 FFT (requires ``len(x)`` to be a power of 2)."""
    n = len(x)
    if n <= 1:
        return x
    even = _fft_radix2(x[0::2])
    odd = _fft_radix2(x[1::2])
    factor = -2j * math.pi / n
    half = n // 2
    out = [0j] * n
    for k in range(half):
        t = cmath.exp(factor * k) * odd[k]
        out[k] = even[k] + t
        out[k + half] = even[k] - t
    return out


def spectral_flatness(samples: Sequence[int | float], fft_size: int = 512) -> float:
    """Compute Wiener entropy / Spectral Flatness Measure (SFM) in ``[0.0, 1.0]``.

    Values near ``0.0`` indicate tonal/harmonic content (music, pure tones);
    values near ``1.0`` indicate broadband noise (hiss, room tone, applause).
    """
    n = 1
    while n * 2 <= min(len(samples), fft_size):
        n *= 2
    if n < 16:
        return 0.0
    frame = [
        complex(
            (float(samples[i]) / FULL_SCALE) * (0.5 - 0.5 * math.cos(2.0 * math.pi * i / (n - 1))),
            0.0,
        )
        for i in range(n)
    ]
    if sum(abs(z) for z in frame) < 1e-9:
        return 0.0
    spec = _fft_radix2(frame)
    # Positive frequency bins (exclude DC bin 0)
    mags = [(spec[k].real * spec[k].real + spec[k].imag * spec[k].imag) + 1e-18 for k in range(1, n // 2)]
    arith = sum(mags) / len(mags)
    if arith <= 1e-18:
        return 0.0
    geom = math.exp(sum(math.log(m) for m in mags) / len(mags))
    return max(0.0, min(1.0, geom / arith))


@dataclass
class NoiseReport:
    """Read-only head/tail RMS & spectral flatness diagnostics for one track."""

    duration: float
    head_s: float
    tail_s: float
    head_rms_db: float
    tail_rms_db: float
    head_sfm: float
    tail_sfm: float
    classification: str


def _slice_sfm(samples: array.array, start_idx: int, end_idx: int, rate: int) -> tuple[float, float]:
    seg = samples[max(0, start_idx):min(len(samples), end_idx)]
    if not seg:
        return FLOOR_DB, 0.0
    ms = sum(s * s for s in seg) / len(seg)
    rms = math.sqrt(ms) / FULL_SCALE
    rms_db = 20.0 * math.log10(rms) if rms > 0 else FLOOR_DB
    frame_len = min(len(seg), 512)
    step = max(256, int(rate * 0.05))
    sfms: List[float] = []
    for off in range(0, max(1, len(seg) - frame_len + 1), step):
        sfms.append(spectral_flatness(seg[off:off + frame_len]))
    avg_sfm = sum(sfms) / len(sfms) if sfms else 0.0
    return round(rms_db, 1), round(avg_sfm, 3)


def inspect_noise(
    samples: array.array,
    rate: int,
    duration: float,
    window: float = 0.01,
    head_db: float = -40.0,
    tail_db: float = -45.0,
) -> NoiseReport:
    """Inspect leading/trailing silence, room noise, or applause characteristics."""
    env = envelope_db(samples, rate, window=window)
    pts = find_trim_points(env, duration, window=window, head_db=head_db, tail_db=tail_db, head_pad=0.0, tail_pad=0.0)
    if pts is None:
        rms_db, sfm = _slice_sfm(samples, 0, len(samples), rate)
        return NoiseReport(duration, duration, 0.0, rms_db, rms_db, sfm, sfm, "silent")

    head_s = max(0.0, pts.start)
    tail_s = max(0.0, duration - pts.end)
    probe_n = max(int(rate * 0.5), 512)
    h_end = int(head_s * rate) if head_s >= 0.05 else min(len(samples), probe_n)
    t_start = int(pts.end * rate) if tail_s >= 0.05 else max(0, len(samples) - probe_n)

    h_db, h_sfm = _slice_sfm(samples, 0, h_end, rate)
    t_db, t_sfm = _slice_sfm(samples, t_start, len(samples), rate)

    max_sfm = max(h_sfm, t_sfm)
    max_db = max(h_db, t_db)
    if max_db <= -75.0:
        cls = "digital-silence"
    elif max_sfm >= 0.55 and max_db > -55.0:
        cls = "broadband-noise/applause"
    elif max_sfm >= 0.45:
        cls = "room-hiss"
    else:
        cls = "tonal/clean"

    return NoiseReport(
        duration=round(duration, 3),
        head_s=round(head_s, 3),
        tail_s=round(tail_s, 3),
        head_rms_db=h_db,
        tail_rms_db=t_db,
        head_sfm=h_sfm,
        tail_sfm=t_sfm,
        classification=cls,
    )
