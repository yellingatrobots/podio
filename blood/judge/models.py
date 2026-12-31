"""Exercise the Blood process boundary. --real runs WhisperX exactly once."""

import argparse
import dataclasses
import json
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path

from podio.transcribe import words_from_segments


def segments(rng):
    for _ in range(500):
        raw = rng.choices(["a1", "😊", "shitbird!", "Hello", "Ångström"], k=rng.randrange(10))
        words = []
        for i, word in enumerate(raw):
            record = {"word": word}
            if rng.randrange(3):
                record.update(start=float(i), end=i + 0.9)
            if rng.randrange(2):
                record.update(score=rng.random())
            words.append(record)
        text = rng.choice([" ", "  ", "\t", "\u00a0"]).join(raw)
        if rng.randrange(4) == 0:
            text += "s"
        chars = [dict(char=c, start=i / 10, end=(i + 1) / 10) if rng.randrange(3) else dict(char=c)
                 for i, c in enumerate(text)]
        yield dict(words=words, chars=chars if rng.randrange(4) else None)


def check(real):
    with tempfile.TemporaryDirectory(dir="out") as tmp:
        wav = Path(tmp) / "take with spaces.wav"
        probe = wav.with_suffix(".json")
        if real:
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", real, "-t", "60", "-ac", "1",
                            "-ar", "16000", "-c:a", "pcm_s16le", wav], check=True)
        else:
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "sine=d=1",
                            "-ar", "16000", "-c:a", "pcm_s16le", wav], check=True)
            probe.write_text(json.dumps(list(segments(random.Random(3232)))))
        env = dict(os.environ, PODIO_HEAR="judge/model_probe.py", PODIO_PYTHON=sys.executable,
                   REAL_MODEL="yes" if real else "no")
        got = subprocess.check_output(["out/judge", "hear"], input=json.dumps(str(wav)).encode(), env=env)
        expected = [dataclasses.asdict(w) for w in words_from_segments(json.loads(probe.read_text()))]
        expected = json.loads(json.dumps(expected))
        assert expected and any(w["chars"] for w in expected)
        assert json.loads(got) == expected, "words/characters/times differ"
        print(f"hear ({'60s real' if real else 'fake'}): {len(expected)} words and alignments matched")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--real", type=Path)
    check(parser.parse_args().real)
