"""Command line interface for audiotrim."""
from __future__ import annotations

import argparse
import os
import sys
from typing import List, Optional

from . import __version__, ffmpeg as ff, pipeline as pl


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="audiotrim",
        description="Batch-trim silence from the start/end of tracks (keeping rests inside the "
        "music untouched) and normalise loudness to a common EBU R128 target.")
    p.add_argument("--version", action="version", version=f"audiotrim {__version__}")
    p.add_argument("--ffmpeg", help="path to ffmpeg (default: $FFMPEG or PATH)")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(s):
        s.add_argument("input", help="audio file or directory")
        s.add_argument("--head-db", type=float, default=-40.0, help="head threshold dBFS (default -40)")
        s.add_argument("--tail-db", type=float, default=-45.0, help="tail threshold dBFS (default -45)")
        s.add_argument("--head-pad", type=float, default=0.15, help="seconds kept before first sound")
        s.add_argument("--tail-pad", type=float, default=0.30, help="seconds kept after last sound")
        s.add_argument("--no-recursive", action="store_true")

    a = sub.add_parser("analyze", help="show where each file would be cut (writes nothing)")
    common(a)

    r = sub.add_parser("process", help="trim + normalise into an output directory")
    common(r)
    r.add_argument("-o", "--output", required=True, help="output directory (originals are never modified)")
    r.add_argument("--target", type=float, default=-16.0, help="integrated loudness LUFS (default -16)")
    r.add_argument("--true-peak", type=float, default=-1.5, help="true-peak ceiling dBTP (default -1.5)")
    r.add_argument("--lra", type=float, default=11.0)
    r.add_argument("--no-trim", action="store_true", help="only normalise loudness")
    r.add_argument("--no-normalize", action="store_true", help="only trim")
    r.add_argument("--format", choices=["wav", "flac", "mp3", "same"], default="same",
                   help="output container (default: same as input)")
    r.add_argument("--sample-rate", type=int, help="resample output, e.g. 48000")
    r.add_argument("--bit-depth", type=int, choices=[16, 24], default=24)
    r.add_argument("--bitrate", default="320k", help="for mp3/aac (default 320k)")
    return p


def _opts(a) -> pl.Options:
    o = pl.Options(head_db=a.head_db, tail_db=a.tail_db, head_pad=a.head_pad, tail_pad=a.tail_pad)
    if a.cmd == "process":
        o.target, o.true_peak, o.lra = a.target, a.true_peak, a.lra
        o.trim, o.normalize = not a.no_trim, not a.no_normalize
        o.sample_rate, o.bit_depth, o.bitrate = a.sample_rate, a.bit_depth, a.bitrate
    return o


def main(argv: Optional[List[str]] = None) -> int:
    a = build_parser().parse_args(argv)
    try:
        exe = ff.find_ffmpeg(a.ffmpeg)
    except ff.FFmpegError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    opt = _opts(a)
    files = list(pl.iter_audio(a.input, not a.no_recursive))
    if not files:
        print("no audio files found", file=sys.stderr)
        return 1
    base = a.input if os.path.isdir(a.input) else os.path.dirname(os.path.abspath(a.input))
    failed = 0
    removed_total = 0.0
    for src in files:
        try:
            if a.cmd == "analyze":
                rep = pl.plan(exe, src, opt)
                if rep.skipped:
                    print(f"{src}: skipped ({rep.skipped})")
                else:
                    print(f"{src}: keep {rep.start:.2f}s - {rep.end:.2f}s of {rep.duration:.2f}s "
                          f"(cut {rep.removed:.2f}s)")
                continue
            rel = os.path.relpath(src, base)
            if a.format != "same":
                rel = os.path.splitext(rel)[0] + "." + a.format
            dst = os.path.join(a.output, rel)
            rep = pl.process(exe, src, dst, opt)
            if rep.skipped:
                print(f"SKIP {src} ({rep.skipped})")
                continue
            removed_total += rep.removed
            lufs = f", was {rep.input_lufs:.1f} LUFS" if rep.input_lufs is not None else ""
            print(f"OK   {rel}: cut {rep.removed:.2f}s{lufs}")
        except (ff.FFmpegError, OSError, ValueError) as exc:
            failed += 1
            print(f"FAIL {src}: {exc}", file=sys.stderr)
    if a.cmd == "process":
        print(f"\n{len(files) - failed}/{len(files)} processed, {removed_total:.1f}s removed in total")
    return 1 if failed else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
