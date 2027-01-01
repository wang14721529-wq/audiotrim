# audiotrim

[![CI](https://github.com/wang14721529-wq/audiotrim/actions/workflows/ci.yml/badge.svg)](https://github.com/wang14721529-wq/audiotrim/actions)
[![PyPI](https://img.shields.io/pypi/v/audiotrim.svg)](https://pypi.org/project/audiotrim/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**English** | [简体中文](README.zh-CN.md)

Batch-trim the **start and end** of audio tracks and bring every track to the **same loudness**
(EBU R128) — using plain `ffmpeg`, with no Python dependencies.

## Why another one?

The popular one-liner for this is:

```
ffmpeg -af "silenceremove=start_periods=1:...,silenceremove=stop_periods=-1:..."
```

`stop_periods=-1` removes **every** silence in the file, not just the one at the end. Rests and
pauses between phrases vanish, notes get glued together and you hear clicks at the splice points.
`audiotrim` instead:

1. decodes the track and measures a 10 ms RMS envelope,
2. finds the first and last real sound (default thresholds −40 dB head / −45 dB tail),
3. cuts **only the ends** with a precise `atrim`, keeping a little lead-in (0.15 s) and a natural
   decay tail (0.3 s),
4. adds short fades at the cut points (no clicks),
5. runs **two-pass `loudnorm`** measured *after* trimming (cutting changes loudness) to hit
   the target.

Originals are never modified; output goes to a separate directory.

## Install

Requires Python 3.9+ and `ffmpeg` on `PATH` (or `--ffmpeg PATH` / `$FFMPEG`). `ffprobe` is **not** needed.

```bash
pip install audiotrim
# or from source
pip install .
```

## Usage

```bash
# 1. look first: where would each file be cut? (writes nothing)
audiotrim analyze ~/Music/album

# 1b. optional: inspect head/tail noise floor & spectral flatness (SFM)
audiotrim inspect-noise ~/Music/album --json

# 2. trim + normalise to -16 LUFS into a new folder (parallel workers supported)
audiotrim process ~/Music/album -o ~/Music/album_clean --workers 4

# only unify loudness, keep lengths / as FLAC
audiotrim process ~/Music/album -o out --no-trim --format flac

# quiet piano recordings: lower thresholds; podcast target
audiotrim process in -o out --head-db -50 --tail-db -55 --target -16
```

Output of `analyze`:

```
track01.mp3: keep 2.05s - 107.02s of 107.02s (cut 2.05s)
```

| Option | Default | Meaning |
| --- | --- | --- |
| `--target` | −16 LUFS | integrated loudness (music ≈ −16…−14, broadcast −23) |
| `--true-peak` | −1.5 dBTP | peak ceiling |
| `--head-db` / `--tail-db` | −40 / −45 | level that counts as "sound" |
| `--head-pad` / `--tail-pad` | 0.15 / 0.30 s | audio kept around the first/last sound |
| `--format` | same | `wav`, `flac`, `mp3` or keep input format |
| `--workers` | `1` | parallel worker threads for `analyze` / `process` |

> Tip: boundary decisions are a matter of taste. Run `analyze` first, listen to a few results, then
> process the rest. Note that MP3 cannot hold 24-bit audio; use WAV/FLAC for that.

### `inspect-noise` SFM Reference Guide

| Scenario | Typical Head/Tail RMS | Spectral Flatness (SFM) | Recommended Action |
| --- | --- | --- | --- |
| Studio / Podcast voice | `< -50 dB` | `< 0.25` | Default thresholds (`-40 / -45 dB`) work cleanly |
| Live room / AC hum | `-48 … -35 dB` | `0.25 … 0.50` | Raise `--head-db` / `--tail-db` slightly (e.g. `-35 / -38`) |
| Applause / Tape hiss | `> -35 dB` | `> 0.50` | Inspect boundary with `analyze` before batch `process` |

## Development

```bash
pip install -e .[dev]
pytest          # end-to-end tests are skipped if ffmpeg is missing
```

## Roadmap

Tracked in [GitHub Issues](https://github.com/wang14721529-wq/audiotrim/issues):

- [#1](https://github.com/wang14721529-wq/audiotrim/issues/1) — Read-only `audiotrim inspect-noise` command with spectral flatness (SFM) head/tail diagnostics
- [#2](https://github.com/wang14721529-wq/audiotrim/issues/2) — Parallel batch processing via `--workers N`

## License

MIT
