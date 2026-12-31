"""Compare clean, re-metering, sidecar bytes, stderr and the decoded samples."""

import io
import json
import random
import re
import subprocess
import tempfile
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from check import compare
from ffmpeg import samples

from podio import clean, config, deliver
from podio.rigs import Rigs


def leveling(rng):
    for _ in range(500):
        start = rng.uniform(-50, 0)
        measurements = [deliver.Loudness(rng.choice([rng.uniform(-20, -14), -16.1, -18.0]), -1.5)
                        for _ in range(4)]
        with patch.object(deliver, "_render", side_effect=measurements) as render:
            out = deliver.level(Path("in"), deliver.Loudness(start, 0), Path("out"))
        yield dict(start=start, reports=[m.integrated_lufs for m in measurements]), dict(
            passes=render.call_count, gain=out.gain_db, settled=out.settled,
            warning="" if out.settled else deliver.unsettled(out))


def sidecar(root):
    return re.sub(rb"^# written by podio at [^\n]+", b"# time", (root / "audio_analysis.toml").read_bytes())


def rendered(root):
    rigs = Path("data/rigs")
    for i, rig in enumerate(["josh", "foz", "foz_dji", "josh_dji", "default"]):
        source = root / f"{rig}.wav"
        signal = "sine=frequency=340:duration=2:sample_rate=44100" if i % 2 else "anoisesrc=d=2:c=pink:a=0.1:s=11"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", signal, "-ac", str(i % 2 + 1),
                        "-c:a", "pcm_s24le", source], check=True)
        t = config.load_take(source, Rigs((rigs,)))
        old, new = root / f"old{i}", root / f"new{i}"
        old.mkdir()
        new.mkdir()
        report = io.StringIO()
        with redirect_stderr(report):
            result = clean.process(t, root, old, old / "out.wav")
        clean.write_sidecar(old / "audio_analysis.toml", [result])
        measured = deliver.measure(old / "out.wav")
        case = dict(source=str(source), rigs=str(rigs), work=str(new), models=str(root))
        proc = subprocess.run(["out/judge", "clean"], input=json.dumps(case), capture_output=True, text=True, check=False)
        assert proc.returncode == 0 and proc.stderr == report.getvalue(), (proc.stderr, report.getvalue())
        assert json.loads(proc.stdout) == [measured.integrated_lufs, measured.true_peak_db]
        assert sidecar(old) == sidecar(new), (sidecar(old), sidecar(new))
        for path in ["out.wav", f"{rig}_chain.wav"]:
            assert samples(old / path) == samples(new / path)
    print("clean: 5 rigs, sidecars, stderr, meters and decoded samples matched")


if __name__ == "__main__":
    compare("deliver", leveling(random.Random(27)))
    with tempfile.TemporaryDirectory(dir="out") as tmp:
        rendered(Path(tmp))
