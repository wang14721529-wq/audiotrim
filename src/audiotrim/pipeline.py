"""Per-file pipeline: trim head/tail precisely, fade, then two-pass loudness normalisation."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

from . import analyze, ffmpeg as ff

AUDIO_EXTS = (".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg")


@dataclass
class Options:
    target: float = -16.0       # integrated loudness, LUFS
    true_peak: float = -1.5     # dBTP
    lra: float = 11.0
    head_db: float = -40.0
    tail_db: float = -45.0
    head_pad: float = 0.15
    tail_pad: float = 0.30
    fade_in: float = 0.03
    fade_out: float = 0.30
    trim: bool = True
    normalize: bool = True
    sample_rate: Optional[int] = None
    bit_depth: int = 24
    bitrate: str = "320k"


@dataclass
class Report:
    src: str
    dst: Optional[str]
    duration: float
    start: float
    end: float
    input_lufs: Optional[float] = None
    skipped: str = ""

    @property
    def removed(self) -> float:
        return self.duration - (self.end - self.start)


def trim_filter(start: float, end: float, fade_in: float, fade_out: float) -> str:
    """``atrim`` + short fades (avoids clicks at the cut points)."""
    length = end - start
    fo = min(fade_out, length)
    fi = min(fade_in, length)
    return (f"atrim=start={start:.4f}:end={end:.4f},asetpts=PTS-STARTPTS,"
            f"afade=t=in:st=0:d={fi:.4f},afade=t=out:st={max(0.0, length - fo):.4f}:d={fo:.4f}")


def plan(ffmpeg_exe: str, src: str, opt: Options) -> Report:
    """Analyse ``src`` and decide the cut points (does not write anything)."""
    dur = ff.probe_duration(ffmpeg_exe, src)
    if not opt.trim:
        return Report(src, None, dur, 0.0, dur)
    rate = 16000
    env = analyze.envelope_db(ff.decode_mono(ffmpeg_exe, src, rate), rate)
    pts = analyze.find_trim_points(env, dur, head_db=opt.head_db, tail_db=opt.tail_db,
                                   head_pad=opt.head_pad, tail_pad=opt.tail_pad)
    if pts is None:
        return Report(src, None, dur, 0.0, dur, skipped="silent file")
    return Report(src, None, dur, pts.start, pts.end)


def inspect_noise(ffmpeg_exe: str, src: str, opt: Options) -> analyze.NoiseReport:
    """Read-only head/tail RMS and Spectral Flatness (SFM) noise diagnostic."""
    dur = ff.probe_duration(ffmpeg_exe, src)
    rate = 16000
    samples = ff.decode_mono(ffmpeg_exe, src, rate)
    return analyze.inspect_noise(samples, rate, dur, head_db=opt.head_db, tail_db=opt.tail_db)


def process(ffmpeg_exe: str, src: str, dst: str, opt: Options, rep: Optional[Report] = None) -> Report:
    """Trim + normalise ``src`` into ``dst`` (never overwrites ``src``)."""
    if os.path.abspath(src) == os.path.abspath(dst):
        raise ValueError("refusing to overwrite the source file")
    rep = rep or plan(ffmpeg_exe, src, opt)
    if rep.skipped:
        return rep
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)

    pre = ""
    if opt.trim and not (rep.start <= 0.0005 and rep.end >= rep.duration - 0.0005):
        pre = trim_filter(rep.start, rep.end, opt.fade_in, opt.fade_out)

    if opt.normalize:
        # Measure AFTER trimming: cutting changes the loudness.
        m = ff.measure_loudness(ffmpeg_exe, src, pre, opt.target, opt.true_peak, opt.lra)
        rep.input_lufs = m.get("input_i")
        ln = (f"loudnorm=I={opt.target}:TP={opt.true_peak}:LRA={opt.lra}"
              f":measured_I={m['input_i']}:measured_TP={m['input_tp']}"
              f":measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}"
              f":offset={m['target_offset']}:linear=true")
        chain = (pre + "," if pre else "") + ln
    else:
        chain = pre or "anull"

    ff.render(ffmpeg_exe, src, dst, chain,
              ff.codec_args(dst, opt.bit_depth, opt.bitrate), opt.sample_rate)
    rep.dst = dst
    return rep


def iter_audio(root: str, recursive: bool = True):
    if os.path.isfile(root):
        yield root
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for f in sorted(filenames):
            if f.lower().endswith(AUDIO_EXTS):
                yield os.path.join(dirpath, f)
        if not recursive:
            break
