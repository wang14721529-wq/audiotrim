import array
import math
import os
import shutil
import wave

import pytest

from audiotrim import analyze, ffmpeg as ff, pipeline as pl
from audiotrim.cli import main

FFMPEG = shutil.which("ffmpeg") or os.environ.get("FFMPEG")
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="ffmpeg not installed")

RATE = 16000


def tone(seconds, amp=0.3, freq=440.0):
    n = int(seconds * RATE)
    return [int(amp * 32767 * math.sin(2 * math.pi * freq * i / RATE)) for i in range(n)]


def silence(seconds):
    return [0] * int(seconds * RATE)


def write_wav(path, samples):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(array.array("h", samples).tobytes())


@pytest.fixture
def song(tmp_path):
    # 1.0s silence | 2s tone | 1s rest | 2s tone | 1.5s silence   (7.5 s)
    p = tmp_path / "song.wav"
    write_wav(p, silence(1.0) + tone(2) + silence(1.0) + tone(2) + silence(1.5))
    return p


# ---------- pure analysis (no ffmpeg) ----------

def test_envelope_levels():
    env = analyze.envelope_db(array.array("h", tone(0.1, amp=0.5)), RATE)
    assert -10 < sum(env) / len(env) < -5       # 0.5 amp sine -> ~ -9 dBFS RMS
    assert analyze.envelope_db(array.array("h", silence(0.1)), RATE)[0] == analyze.FLOOR_DB


def test_trim_points_keep_inner_rest():
    s = array.array("h", silence(1.0) + tone(2) + silence(1.0) + tone(2) + silence(1.5))
    env = analyze.envelope_db(s, RATE)
    pts = analyze.find_trim_points(env, 7.5)
    assert pts.start == pytest.approx(0.85, abs=0.03)
    assert pts.end == pytest.approx(6.0 + 0.3, abs=0.05)
    # inner rest (3.0-4.0s) lies inside the kept range, so it is preserved
    assert pts.start < 3.0 and pts.end > 4.0


def test_trim_points_silent_file_is_none():
    env = analyze.envelope_db(array.array("h", silence(2)), RATE)
    assert analyze.find_trim_points(env, 2.0) is None


def test_trim_points_noop_when_tight():
    s = array.array("h", tone(1.0))
    pts = analyze.find_trim_points(analyze.envelope_db(s, RATE), 1.0)
    assert pts.is_noop


def test_trim_filter_clamps_fades():
    f = pl.trim_filter(0.0, 0.1, 0.03, 0.3)
    assert "afade=t=out:st=0.0000:d=0.1000" in f


# ---------- end to end (needs ffmpeg) ----------

@needs_ffmpeg
def test_probe_duration(song):
    assert ff.probe_duration(FFMPEG, str(song)) == pytest.approx(7.5, abs=0.05)


@needs_ffmpeg
def test_process_trims_and_normalises(song, tmp_path):
    out = tmp_path / "out" / "song.wav"
    rep = pl.process(FFMPEG, str(song), str(out), pl.Options())
    assert out.exists()
    new_dur = ff.probe_duration(FFMPEG, str(out))
    # head ~0.85 s and tail ~1.2 s removed -> about 5.45 s left
    assert new_dur == pytest.approx(rep.end - rep.start, abs=0.08)
    assert 5.2 < new_dur < 5.7
    # the one-second rest in the middle must survive
    env = analyze.envelope_db(ff.decode_mono(FFMPEG, str(out), RATE), RATE)
    quiet = sum(1 for v in env if v < -60)
    assert quiet * 0.01 > 0.8
    # loudness lands on target
    m = ff.measure_loudness(FFMPEG, str(out))
    assert m["input_i"] == pytest.approx(-16.0, abs=0.6)
    assert m["input_tp"] <= -1.0


@needs_ffmpeg
def test_two_tracks_end_up_equally_loud(tmp_path):
    quiet = tmp_path / "quiet.wav"
    loud = tmp_path / "loud.wav"
    write_wav(quiet, silence(0.5) + tone(3, amp=0.05) + silence(0.5))
    write_wav(loud, silence(0.5) + tone(3, amp=0.6) + silence(0.5))
    levels = []
    for f in (quiet, loud):
        dst = tmp_path / "o" / f.name
        pl.process(FFMPEG, str(f), str(dst), pl.Options())
        levels.append(ff.measure_loudness(FFMPEG, str(dst))["input_i"])
    assert abs(levels[0] - levels[1]) < 0.7


@needs_ffmpeg
def test_refuses_to_overwrite_source(song):
    with pytest.raises(ValueError):
        pl.process(FFMPEG, str(song), str(song), pl.Options())


@needs_ffmpeg
def test_silent_file_is_skipped(tmp_path):
    p = tmp_path / "s.wav"
    write_wav(p, silence(2))
    rep = pl.process(FFMPEG, str(p), str(tmp_path / "o" / "s.wav"), pl.Options())
    assert rep.skipped and not (tmp_path / "o" / "s.wav").exists()


@needs_ffmpeg
def test_cli_analyze_and_process(song, tmp_path, capsys):
    assert main(["--ffmpeg", FFMPEG, "analyze", str(song)]) == 0
    assert "keep 0.8" in capsys.readouterr().out
    out = tmp_path / "res"
    assert main(["--ffmpeg", FFMPEG, "process", str(song), "-o", str(out), "--format", "flac"]) == 0
    assert (out / "song.flac").exists()
    assert song.exists()  # original untouched


def test_cli_missing_ffmpeg(tmp_path, monkeypatch):
    monkeypatch.delenv("FFMPEG", raising=False)
    monkeypatch.setattr(shutil, "which", lambda *_: None)
    assert main(["analyze", str(tmp_path)]) == 2


@needs_ffmpeg
def test_cli_parallel_workers(tmp_path, capsys):
    src_dir = tmp_path / "batch"
    src_dir.mkdir()
    write_wav(src_dir / "a.wav", silence(0.6) + tone(1.5) + silence(0.6))
    write_wav(src_dir / "b.wav", silence(0.6) + tone(1.5) + silence(0.6))
    assert main(["--ffmpeg", FFMPEG, "analyze", str(src_dir), "--workers", "2"]) == 0
    out_analyze = capsys.readouterr().out
    assert "a.wav" in out_analyze and "b.wav" in out_analyze

    out_dir = tmp_path / "batch_out"
    assert main(["--ffmpeg", FFMPEG, "process", str(src_dir), "-o", str(out_dir), "--workers", "2"]) == 0
    assert (out_dir / "a.wav").exists() and (out_dir / "b.wav").exists()
    assert "2/2 processed" in capsys.readouterr().out


def test_spectral_flatness_distinguishes_tone_and_noise():
    import random

    pure = tone(0.1, amp=0.5, freq=440.0)
    rng = random.Random(42)
    hiss = [rng.randint(-4000, 4000) for _ in range(int(0.1 * RATE))]
    assert analyze.spectral_flatness(pure) < 0.15
    assert analyze.spectral_flatness(hiss) > 0.55

    samples = array.array("h", hiss * 6 + tone(1.5, amp=0.6) + silence(0.6))
    rep = analyze.inspect_noise(samples, RATE, 2.7, head_db=-15.0)
    assert rep.head_sfm > 0.5
    assert rep.classification == "broadband-noise/applause"


@needs_ffmpeg
def test_cli_inspect_noise_json(tmp_path, capsys):
    import json
    import random

    rng = random.Random(7)
    applause = [rng.randint(-4000, 4000) for _ in range(int(0.8 * RATE))]
    p = tmp_path / "live.wav"
    write_wav(p, applause + tone(1.2, amp=0.6) + silence(0.6))
    assert main(["--ffmpeg", FFMPEG, "inspect-noise", str(p), "--head-db", "-15", "--json"]) == 0
    items = json.loads(capsys.readouterr().out)
    assert len(items) == 1
    assert items[0]["head_sfm"] > 0.5
    assert items[0]["classification"] == "broadband-noise/applause"


@needs_ffmpeg
def test_cli_process_summary_counts_skipped(tmp_path, capsys):
    src_dir = tmp_path / "mix"
    src_dir.mkdir()
    write_wav(src_dir / "a.wav", silence(0.5) + tone(1.2) + silence(0.5))
    write_wav(src_dir / "silent.wav", silence(1.5))
    out_dir = tmp_path / "mix_out"
    assert main(["--ffmpeg", FFMPEG, "process", str(src_dir), "-o", str(out_dir)]) == 0
    out = capsys.readouterr().out
    assert "1/2 processed (1 skipped)" in out
