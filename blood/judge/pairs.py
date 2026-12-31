"""Compare rendered listening pairs after decoding each side."""

import random
import subprocess
import tempfile
from pathlib import Path

from check import compare
from ffmpeg import samples
from tuning import profiles

from podio import autotune, pairs
from podio.levels import Measured


def cases(root, rng):
    for i, (p, chain) in enumerate(profiles(rng, 6)):
        src = root / f"{i}.wav"
        signal = "anoisesrc=d=6:c=pink:a=0.1:s=11" if i % 2 else "sine=f=430:d=6:r=44100"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", signal, src], check=True)
        changed = autotune.propose(p, chain).chain
        excerpt = rng.uniform(0, 3.6), 2.0
        old = pairs.render(src, (chain, changed), Measured(p.floor_db), root, excerpt, root / f"old{i}")
        yield dict(source=str(src), first=chain, second=changed, floor=p.floor_db, start=excerpt[0], seconds=excerpt[1],
                   directory=str(root / f"new{i}")), old.difference_lu


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="out") as tmp:
        root = Path(tmp)
        compare("pairs", cases(root, random.Random(37)))
        for i in range(6):
            for name in (pairs.FIRST, pairs.SECOND):
                assert samples(root / f"old{i}" / name) == samples(root / f"new{i}" / name), (i, name)
        print("pairs: 12 decoded renders matched")
