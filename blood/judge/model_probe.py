"""Supply fake alignments, or tap the real ones before conversion for the reference."""

import json
import os
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import hear

wav = Path(sys.argv[1])
probe = wav.with_suffix(".json")
assert sys.argv[2:] == ["base.en", "cpu", "en", "4", "16"]
with wave.open(str(wav)) as f:
    assert (f.getframerate(), f.getnchannels(), f.getsampwidth()) == (16000, 1, 2)
    assert f.getnframes() == (60 if os.environ["REAL_MODEL"] == "yes" else 1) * 16000

if os.environ["REAL_MODEL"] == "yes":
    convert = hear.words_from_segments

    def compare(segments):
        probe.write_text(json.dumps(segments, default=float))
        return convert(segments)

    hear.words_from_segments = compare
else:
    def fake(*args):
        return json.loads(probe.read_text())

    hear.align = fake

hear.main()
