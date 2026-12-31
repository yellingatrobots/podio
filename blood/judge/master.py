"""Compare a publication encode, including metering after AAC."""

import random
import tempfile
from pathlib import Path

from check import compare
from ffmpeg import samples
from prep import inputs

from podio import master


def chains(rng):
    for _ in range(250):
        level, compress = rng.uniform(-60.0, -1.0), rng.choice([False, True])
        yield dict(level=level, compress=compress), master.bus_chain(level, compress=compress)


def cases(root):
    files, _ = inputs(root)
    for i, path in enumerate(files * 2):
        old = root / f"old{i}.mp4"
        new = root / f"new{i}.mp4"
        result = master.master(path, old, compress=i < 2)
        yield dict(source=str(path), default_path=str(master.output_path(path)), output=str(new), compress=i < 2), [
            result.source.integrated_lufs, result.source.true_peak_db, result.leveled.gain_db,
            result.leveled.rendered.integrated_lufs, result.leveled.rendered.true_peak_db,
            result.delivered.integrated_lufs, result.delivered.true_peak_db]


if __name__ == "__main__":
    compare("bus", chains(random.Random(888)))
    with tempfile.TemporaryDirectory(dir="out") as tmp:
        folder = Path(tmp)
        compare("master", cases(folder))
        for i in range(4):
            assert samples(folder / f"old{i}.mp4") == samples(folder / f"new{i}.mp4")
    print("master: 4 decoded encodes matched")
