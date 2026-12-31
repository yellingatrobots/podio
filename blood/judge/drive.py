"""Run identical sessions in the same folder and compare files, reports and terminal output."""

import io
import json
import shutil
import subprocess
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from ffmpeg import samples
from tuning import RIGS

from podio import interact, rigs, tune


def run(root, steps, typed=None):
    media = root / "guest.wav"
    options = tune.Options(rigs.Rigs((RIGS,)), None, root, play=False)
    audio = root / "audio.toml"
    work = tune.workspace(media)
    store = work / tune.SESSION
    backup = root / "held"
    if store.exists():
        shutil.copytree(root / ".podio", backup)
    result = subprocess.run(["out/judge", "drive", media, *steps], input=typed, capture_output=True, text=True, check=False)
    assert result.returncode == 0 and not result.stderr, (steps, result.returncode, result.stderr)
    seed = json.loads(store.read_text())["seed"] if store.exists() else 0

    def snapshot():
        paths = [store, work / tune.CANDIDATE, work / "first.wav", work / "second.wav", audio, root / "audio.toml.bak"]
        return {p.name: samples(p) if p.suffix == ".wav" else p.read_bytes() for p in paths if p.exists()}

    files = snapshot()
    copy = root / ("blood" + str(len(list(root.glob("blood*")))))
    copy.mkdir()
    for path in (root / ".podio", audio, root / "audio.toml.bak"):
        if path.exists():
            path.rename(copy / path.name)
    if backup.exists():
        backup.rename(root / ".podio")
    with patch.object(tune.random.SystemRandom, "getrandbits", return_value=seed), redirect_stdout(io.StringIO()) as out:
        if typed is not None:
            with patch("sys.stdin", io.StringIO(typed)):
                interact.interact(media, options, input, print)
        else:
            print(json.dumps(tune.step(steps[0], media, options, *steps[1:]), indent=2))
    assert result.stdout == out.getvalue(), (steps, result.stdout[:500], out.getvalue()[:500])
    expected = snapshot()
    assert files.keys() == expected.keys(), (steps, files.keys(), expected.keys())
    for key, raw in files.items():
        assert raw == expected[key], (steps, key)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="out") as tmp:
        folder = Path(tmp)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anoisesrc=d=2:c=pink:s=3:a=0.1", folder / "guest.wav"], check=True)
        run(folder, [], "bad\nmuddy\nx\nq\n")
        run(folder, [], "f\nd\n")
        for step in ("start muddy", "status", "lever mud", "play", "answer first", "undo", "answer same", "answer second", "accept"):
            run(folder, step.split())
        print("drive: 2 terminal scripts and 9 tune steps matched, including files and decoded pairs")
