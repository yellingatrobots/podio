"""Synthetic passes exercise excerpt ranking; actual files exercise the pass scheduler."""

import dataclasses
import json
import random
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

from check import compare

from podio import profile, speech


def cases(rng):
    for _ in range(50):
        n = rng.choice([25, 800, 801, 1500, 4200])
        full = [round(rng.uniform(-65, -50) if i % 200 < 70 else rng.uniform(-32, -14), 5) for i in range(n)]
        voice = [x - 3.0 for x in full]
        bands = [[round(x + rng.uniform(-16, 5), 5) for x in full] for _ in profile.BANDS]
        count = n * 480 - rng.randrange(480)
        floor, peak = rng.uniform(-90, -45), rng.uniform(-5, 1)

        def levels(args, bands=bands, voice=voice):
            chain = args[args.index("-af") + 1]
            for i, (low, high) in enumerate(profile.BANDS.values()):
                if f"highpass=f={low},highpass=f={low},lowpass=f={high}," in chain:
                    return bands[i]
            assert "highpass=f=100,lowpass=f=1000" in chain
            return voice

        with (patch.object(profile, "_full_levels", return_value=(full, count)),
              patch.object(profile, "_levels", side_effect=levels),
              patch.object(profile.ffmpeg, "run_stdout", return_value=f"lavfi.astats.Overall.RMS_level={floor}"),
              patch.object(profile.ffmpeg, "run", return_value=f"  I: -16 LUFS\n Peak: {peak} dBFS")):
            p = profile.measure(Path("fake.wav"))
        yield dict(full=full, voice=voice, bands=bands, samples=count, floor=floor, peak=peak), json.loads(json.dumps(dataclasses.asdict(p)))


def real(root):
    for i, signal in enumerate(["anoisesrc=d=2:a=0.01:s=42", "anoisesrc=d=11:c=pink:s=3", "sine=f=337:d=2:r=44100"]):
        path = root / f"{i}.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", signal, path], check=True)
        p = profile.measure(path)
        bounds = speech.find(path)
        yield str(path), [json.loads(json.dumps(dataclasses.asdict(p))), dict(start=bounds[0], end=bounds[1])]


if __name__ == "__main__":
    compare("profile", cases(random.Random(48)))
    with tempfile.TemporaryDirectory(dir="out") as tmp:
        compare("profile_file", real(Path(tmp)))
