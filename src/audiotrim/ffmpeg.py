"""Thin wrappers around the ``ffmpeg`` executable (no ``ffprobe`` required)."""
from __future__ import annotations

import array
import json
import os
import re
import shutil
import subprocess
import sys
from typing import List, Optional


class FFmpegError(RuntimeError):
    pass


def find_ffmpeg(explicit: Optional[str] = None) -> str:
    """Locate ffmpeg: explicit path > $FFMPEG > PATH."""
    cand = explicit or os.environ.get("FFMPEG") or shutil.which("ffmpeg")
    if not cand or not os.path.exists(cand) and not shutil.which(cand):
        raise FFmpegError(
            "ffmpeg not found. Install it and add it to PATH, or pass --ffmpeg / set $FFMPEG."
        )
    return cand


def _run(cmd: List[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, **kw)


_DUR = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


def probe_duration(ffmpeg: str, path: str) -> float:
    """Duration in seconds, parsed from ``ffmpeg -i`` stderr."""
    r = _run([ffmpeg, "-hide_banner", "-i", path])
    text = r.stderr.decode("utf-8", "replace")
    m = _DUR.search(text)
    if not m:
        raise FFmpegError(f"cannot read duration of {path}")
    h, mi, s = m.groups()
    return int(h) * 3600 + int(mi) * 60 + float(s)


def decode_mono(ffmpeg: str, path: str, rate: int = 16000) -> array.array:
    """Decode any audio file to mono signed 16-bit samples at ``rate`` Hz."""
    cmd = [ffmpeg, "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(rate),
           "-f", "s16le", "-"]
    r = _run(cmd)
    if r.returncode != 0:
        raise FFmpegError(r.stderr.decode("utf-8", "replace").strip())
    samples = array.array("h")
    samples.frombytes(r.stdout[: len(r.stdout) // 2 * 2])
    if sys.byteorder == "big":  # pragma: no cover
        samples.byteswap()
    return samples


_JSON = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}", re.S)


def measure_loudness(ffmpeg: str, path: str, filters: str = "",
                     target: float = -16.0, tp: float = -1.5, lra: float = 11.0) -> dict:
    """Pass 1 of two-pass loudnorm.  Returns ffmpeg's measurement dict.

    ``filters`` (e.g. an ``atrim``) is applied *before* measuring so that the
    measurement matches what will be normalised.
    """
    chain = (filters + "," if filters else "") + \
        f"loudnorm=I={target}:TP={tp}:LRA={lra}:print_format=json"
    r = _run([ffmpeg, "-hide_banner", "-nostats", "-i", path, "-af", chain, "-f", "null", "-"])
    text = r.stderr.decode("utf-8", "replace")
    m = _JSON.search(text)
    if not m:
        raise FFmpegError("loudnorm measurement failed:\n" + text[-800:])
    data = json.loads(m.group(0))
    return {k: float(v) for k, v in data.items() if _isnum(v)}


def _isnum(v) -> bool:
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False


def codec_args(path: str, bit_depth: int = 24, bitrate: str = "320k") -> List[str]:
    """Sensible encoder args for the output container."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".wav":
        return ["-c:a", "pcm_s24le" if bit_depth == 24 else "pcm_s16le"]
    if ext == ".flac":
        return ["-c:a", "flac", "-sample_fmt", "s32" if bit_depth == 24 else "s16"]
    if ext == ".mp3":
        return ["-c:a", "libmp3lame", "-b:a", bitrate]
    if ext in (".m4a", ".aac"):
        return ["-c:a", "aac", "-b:a", bitrate]
    if ext == ".ogg":
        return ["-c:a", "libvorbis", "-q:a", "7"]
    return []


def render(ffmpeg: str, src: str, dst: str, filters: str, extra: Optional[List[str]] = None,
           sample_rate: Optional[int] = None) -> None:
    cmd = [ffmpeg, "-y", "-hide_banner", "-nostats", "-v", "error", "-i", src, "-vn",
           "-af", filters]
    if sample_rate:
        cmd += ["-ar", str(sample_rate)]
    cmd += (extra or []) + [dst]
    r = _run(cmd)
    if r.returncode != 0:
        raise FFmpegError(r.stderr.decode("utf-8", "replace").strip())
