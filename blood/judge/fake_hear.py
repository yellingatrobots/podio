"""Deterministic model adapter fixture; does not import any inference libraries."""

import json
import sys
import wave

WORDS = [dict(text=word, start=start, end=start + 0.3, confidence=score)
         for word, start, score in [("Oh", 0.1, 0.99), ("fuck!", 0.5, 0.9), ("Dammit", 1.3, 0.4)]]


class Fake:
    def __init__(self, **kwargs):
        self.options = kwargs

    def transcribe(self, audio_path):
        from podio.manifest import Word

        return [Word(**w) for w in WORDS]


if __name__ == "__main__":
    _, path, model, device, language, threads, batch = sys.argv
    with wave.open(path) as wav:
        assert wav.getframerate() == 16000 and wav.getnchannels() == 1 and wav.getsampwidth() == 2
        assert wav.getnframes() > 0
    assert int(threads) > 0 and int(batch) == 16
    print(json.dumps(WORDS))
