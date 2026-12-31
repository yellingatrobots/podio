"""Fake aligned segments cross hear.py and the Blood word decoder, never a live model."""

import json
import os
import sys
import wave

from blood.judge.probes import probe


def test_word_and_character_alignment(tmp_path):
    wav = tmp_path / "speech.wav"
    with wave.open(str(wav), "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        out.writeframes(bytes(32000))

    def chars(text):
        return [dict(char=c, start=i / 10, end=(i + 1) / 10, score=0.9) if c != "1" else dict(char=c)
                for i, c in enumerate(text)]

    wav.with_suffix(".json").write_text(json.dumps([
        dict(words=[dict(word="you", start=0, end=0.3, score=0.9), dict(word="shitbird!", start=0.4, end=1.3, score=0.8)],
             chars=chars("you shitbird!")),
        dict(words=[dict(word="a1", start=0, end=0.2)], chars=chars("a1")),
        dict(words=[dict(word="shitbird", start=0, end=0.8)], chars=chars("shitbirds")),
        dict(words=[dict(word="hi", start=0, end=1)]),
        dict(words=[dict(word="hi"), dict(word="there", start=1, end=2)]),
    ]))
    env = dict(os.environ, REAL_MODEL="no", PODIO_PYTHON=sys.executable, PODIO_HEAR="judge/model_probe.py")
    you, bird, digit, mismatch, plain, last = probe("hear", str(wav), env=env)
    assert [c["text"] for c in bird["chars"]] == list("shitbird!")
    assert bird["chars"][0] == dict(text="s", start=0.4, end=0.5)
    assert (you["text"], you["start"], you["end"], you["confidence"]) == ("you", 0.0, 0.3, 0.9)
    assert digit["chars"][1] == dict(text="1", start=None, end=None)
    assert mismatch["chars"] == [] and (mismatch["start"], mismatch["end"]) == (0.0, 0.8)
    assert plain["chars"] == [] and plain["confidence"] == 1.0
    assert last["text"] == "there"
