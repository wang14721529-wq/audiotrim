"""Envelope analysis used to find where the music really starts and ends."""
from __future__ import annotations

import array
import math
from dataclasses import dataclass
from typing import List, Optional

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
