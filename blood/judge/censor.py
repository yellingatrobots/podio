"""Check both audit files and the decoded censor render using a fake model."""

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from fake_hear import Fake
from ffmpeg import samples

from podio import censor, wordlist

FAKE = str(Path(__file__).with_name("fake_hear.py"))


def audit(file):
    return re.sub(rb'"generated_at": "[^"]*"', b'"generated_at": "time"', file.read_bytes())


def cases(root):
    rules = root / "words.toml"
    rules.write_text('terms = ["fuck", "dammit"]\n')
    for i, confidence in enumerate([0.0, 0.5, 0.95]):
        src = root / f"voice{i}.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=512:r=44100:d=2", "-ac", str(i+1), src], check=True)
        old, new = root / f"old{i}", root / f"new{i}"
        old.mkdir()
        new.mkdir()
        manifest, count = censor.detect_into(src, old, src.stem, wordlist.WordList.from_file(rules), Fake(), inset=0.025, min_confidence=confidence)
        rendered = censor.splice(src, manifest, old, src.stem)
        case = dict(source=str(src), directory=str(new), rules=str(rules), confidence=confidence)
        proc = subprocess.run(["out/judge", "censor"], input=json.dumps(case), capture_output=True, text=True,
                              env=dict(os.environ, PODIO_HEAR=FAKE), check=False)
        assert proc.returncode == 0 and not proc.stderr, proc.stderr
        assert json.loads(proc.stdout) == [count, str(censor.output_path(src, has_picture=bool(i)))]
        for path in old.glob("*.json"):
            assert audit(path) == audit(new / path.name)
        assert samples(rendered) == samples(new / rendered.name)
    print("censor: 3 decoded renders and 6 audit files matched")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="out") as tmp:
        cases(Path(tmp))
