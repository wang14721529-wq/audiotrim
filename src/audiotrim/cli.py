"""Command line interface for audiotrim."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
import json
import os
import sys
from typing import List, Optional, Tuple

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
        s.add_argument("--workers", type=int, default=1, help="parallel worker threads (default 1)")

    a = sub.add_parser("analyze", help="show where each file would be cut (writes nothing)")
    common(a)

    n = sub.add_parser("inspect-noise", help="read-only head/tail RMS & spectral flatness (SFM) diagnostic")
    common(n)
    n.add_argument("--json", action="store_true", help="output JSON array")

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


def _process_one(src: str, a: argparse.Namespace, exe: str, opt: pl.Options, base: str) -> Tuple[bool, str, float, bool, Optional[dict]]:
    """Run analyze, inspect-noise, or process for one file."""
    try:
        if a.cmd == "analyze":
            rep = pl.plan(exe, src, opt)
            if rep.skipped:
                return True, f"{src}: skipped ({rep.skipped})", 0.0, False, None
            return (
                True,
                f"{src}: keep {rep.start:.2f}s - {rep.end:.2f}s of {rep.duration:.2f}s "
                f"(cut {rep.removed:.2f}s)",
                0.0,
                False,
                None,
            )
        if a.cmd == "inspect-noise":
            nr = pl.inspect_noise(exe, src, opt)
            payload = {"file": src, **asdict(nr)}
            line = (
                f"{src}: [{nr.classification}] head={nr.head_s:.2f}s ({nr.head_rms_db:.1f} dB, SFM {nr.head_sfm:.3f}) "
                f"| tail={nr.tail_s:.2f}s ({nr.tail_rms_db:.1f} dB, SFM {nr.tail_sfm:.3f})"
            )
            return True, line, 0.0, False, payload
        rel = os.path.relpath(src, base)
        if a.format != "same":
            rel = os.path.splitext(rel)[0] + "." + a.format
        dst = os.path.join(a.output, rel)
        rep = pl.process(exe, src, dst, opt)
        if rep.skipped:
            return True, f"SKIP {src} ({rep.skipped})", 0.0, False, None
        lufs = f", was {rep.input_lufs:.1f} LUFS" if rep.input_lufs is not None else ""
        return True, f"OK   {rel}: cut {rep.removed:.2f}s{lufs}", rep.removed, False, None
    except (ff.FFmpegError, OSError, ValueError) as exc:
        return False, f"FAIL {src}: {exc}", 0.0, True, None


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
    workers = max(1, int(a.workers))
    if workers > 1 and len(files) > 1:
        with ThreadPoolExecutor(max_workers=min(workers, len(files))) as pool:
            results = list(pool.map(lambda s: _process_one(s, a, exe, opt, base), files))
    else:
        results = [_process_one(s, a, exe, opt, base) for s in files]

    failed = 0
    skipped = 0
    removed_total = 0.0
    json_items: List[dict] = []
    for ok, msg, removed, is_err, payload in results:
        if not ok:
            failed += 1
        elif a.cmd == "process" and msg.startswith("SKIP "):
            skipped += 1
        removed_total += removed
        if a.cmd == "inspect-noise" and getattr(a, "json", False):
            if payload is not None:
                json_items.append(payload)
            if is_err:
                print(msg, file=sys.stderr)
        else:
            print(msg, file=sys.stderr if is_err else sys.stdout)
    if a.cmd == "inspect-noise" and getattr(a, "json", False):
        print(json.dumps(json_items, ensure_ascii=False, indent=2))
    if a.cmd == "process":
        processed = len(files) - failed - skipped
        parts = []
        if skipped:
            parts.append(f"{skipped} skipped")
        if failed:
            parts.append(f"{failed} failed")
        extra = f" ({', '.join(parts)})" if parts else ""
        print(f"\n{processed}/{len(files)} processed{extra}, {removed_total:.1f}s removed in total")
    return 1 if failed else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
