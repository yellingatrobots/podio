"""Differential ffmpeg builders, parsers and real decoded splice samples."""

import json
import math
import os
import random
import subprocess
import tempfile
from pathlib import Path

from check import compare

from podio import bleep, ffmpeg


def commands(rng):
    for _ in range(250):
        src = Path("a file é.mp4")
        dst = Path(rng.choice(["o.wav", "o.mp4", "z.mkv", "t.MOV"]))
        chain = rng.choice(["", "highpass=f=80", "afftdn=nf=-70,highpass=f=80"])
        rate, channels = rng.choice([16000, 44100, 48000]), rng.randint(1, 6)
        start, lead, seconds = rng.uniform(2, 8000), rng.random(), rng.uniform(1, 8)
        gain = rng.uniform(-20, 45)
        delay = rng.choice([0.0, rng.uniform(-1, 1)])
        pad = rng.choice([False, True])
        comment = rng.choice(["", "a comment"])
        band = (rng.uniform(1, 500), rng.uniform(1000, 10000))
        yield dict(src=str(src), dst=str(dst), chain=chain, rate=rate, channels=channels,
                   start=start, lead=lead, seconds=seconds, gain=gain, delay=delay, pad=pad,
                   comment=comment, low=band[0], high=band[1]), [
            ffmpeg.analyse_command(src), ffmpeg.speech_levels_command(src, voice_band=True),
            ffmpeg.speech_levels_command(src, voice_band=False), ffmpeg.band_levels_command(src, band),
            ffmpeg.render_command(src, chain, dst),
            ffmpeg.excerpt_command(src, chain, dst, start=start, lead=lead, seconds=seconds),
            ffmpeg.gain_command(src, gain, dst), ffmpeg.normalize_command(src, dst, rate),
            ffmpeg.audio_shape_command(src), ffmpeg.decode_command(src),
            ffmpeg.write_pcm_command(rate, dst, channels=channels),
            ffmpeg.mux_pcm_command(src, rate, dst, channels=channels), ffmpeg.measure_command(src),
            ffmpeg.level_command(src, gain, dst),
            ffmpeg.encode_video_command(src, "audio", dst, delay, pad=pad, comment=comment),
            ffmpeg.tag_command(src, dst, comment)]


def parsers(rng):
    for _ in range(450):
        lines = ["noise and nonsense"]
        for _ in range(rng.randrange(100)):
            value = rng.choice(["-inf", f"{rng.uniform(-120, 0):.6f}"])
            lines += [f"lavfi.astats.Overall.RMS_level={value}",
                      f"lavfi.astats.Overall.Number_of_samples={rng.randrange(481)}.00000"]
        for _ in range(rng.randrange(4)):
            lines += [f"    I:   {rng.uniform(-30, 0):.1f} LUFS", f"    Peak:  {rng.uniform(-4, 2):.1f} dBFS"]
        for _ in range(rng.randrange(3)):
            fps = rng.choice(["", ", 25 fps", ", 29.97 fps"])
            art = rng.choice(["", " (attached pic)"])
            lines += [f"  Stream #0:1: Video: h264{fps}, 30 tbr{art}"]
        output = "\n".join(lines)
        expected = {}
        for func in ["noise_floor", "loudness", "frame_rate", "has_picture", "window_levels", "window_samples"]:
            try:
                value = getattr(ffmpeg, f"parse_{func}")(output)
                if func == "window_levels":
                    value = [v if math.isfinite(v) else None for v in value]
                if func == "loudness":
                    value = list(value)
                expected[func] = value
            except ValueError as exc:
                expected[func] = str(exc)
        yield output, expected


def samples(path):
    return subprocess.check_output(["ffmpeg", "-v", "error", "-i", path, "-map", "0:a:0", "-f", "s32le", "-"])


def rendered(tmp):
    for i, (rate, channels, suffix) in enumerate([(48000, 1, ".wav"), (44100, 2, ".wav"),
                                                 (48000, 3, ".mov"), (48000, 2, ".mov"), (48000, 2, ".mp4")]):
        source = tmp / f"source{i}.mov"
        dest = tmp / f"blood{i}{suffix}"
        ref = tmp / f"old{i}{suffix}"
        cmd = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=64x64:r=25:d=3",
               "-f", "lavfi", "-i", f"sine=f=337:d=3:r={rate}", "-ac", str(channels),
               "-c:v", "mpeg4", "-c:a", "pcm_s24le", source]
        subprocess.run(cmd, check=True)
        edits = tmp / "edits.json"
        edits.write_text(json.dumps({"spans": [{"start": 0.1, "end": 0.21}, {"start": 1.0, "end": 2.98}]}))
        bleep.render_file(source, edits, ref, freq=913.5)
        case = dict(source=str(source), edits=str(edits), dest=str(dest), freq=913.5)
        compare("render", [(case, [rate, channels])])
        assert samples(dest) == samples(ref), (source, dest)
        normalized = tmp / f"{i}.wav"
        ffmpeg.normalize(source, normalized)
        assert samples(str(dest) + ".wav") == samples(normalized)
    print("render: 5 decoded outputs and normalized WAVs matched")


if __name__ == "__main__":
    os.environ.pop("PODIO_FFMPEG", None)
    rng = random.Random(226)
    compare("commands", commands(rng))
    compare("parsers", parsers(rng))
    with tempfile.TemporaryDirectory(dir="out") as d:
        rendered(Path(d))
