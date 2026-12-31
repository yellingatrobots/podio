"""Differential judges. Run in blood/ with the podio Python environment."""

import dataclasses
import json
import math
import random
import subprocess
import sys
import tempfile
from array import array
from pathlib import Path

from podio import bleep, levels, speech
from podio.adjust import adjust_spans
from podio.detect import transcribe_and_detect
from podio.manifest import CensorSpan, Char, Manifest, Transcript, Word
from podio.text import normalize
from podio.wordlist import WordList, find_spans


def compare(name, pairs):
    cases = list(pairs)
    payload = "".join(json.dumps(case, allow_nan=False) + "\n" for case, _ in cases)
    result = subprocess.run(
        ["out/judge", name], input=payload.encode(), stdout=subprocess.PIPE, check=True
    )
    for i, ((case, expected), line) in enumerate(zip(cases, result.stdout.splitlines(), strict=True)):
        got = json.loads(line)
        if got != expected:
            a, b = repr(expected), repr(got)
            pos = next((p for p, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))
            region = slice(max(0, pos - 80), pos + 120)
            raise AssertionError((name, i, repr(case)[:150], a[region], b[region]))
    print(f"{name}: {len(cases)} matched")


def text(rng):
    alphabet = "abc_DAMN?…—-😊中ẞß½ŽèÉαΣ._'!\n\x00\u0301\u05b0\u2164İ"
    tokens = ["Damn", "fuck!", "...damn,", "bull-shit", "!!!", "", "İŞ", "ΟΣ", "ΟΣΣ", "ΟΣ’Α"]
    tokens += ["".join(rng.choices(alphabet, k=rng.randrange(24))) for _ in range(5000)]
    for _ in range(5000):
        c = chr(rng.randrange(0x110000))
        if not 0xD800 <= ord(c) <= 0xDFFF:
            tokens.append(c + "X" + c)
    for token in tokens:
        yield token, normalize(token)


VOCAB = ["Fuck!", "shitbird", "...class", "café", "😊bULLshIT!", "fuckshit", "ΟΣ", "İshit", "—", "\n", '"', "\\", "\x7f", "son", "of", "a", "bitch"]
STAMP = "2026-01-19T13:14:15.432100+00:00"


def words(rng, vocabulary=VOCAB):
    for i in range(rng.randrange(24)):
        text = rng.choice(vocabulary)
        start = i / 2 + rng.random() / 10
        chars = tuple(Char(c, start + k / 50, start + (k + 1) / 50)
                      if rng.randrange(3) else Char(c, None, None)
                      for k, c in enumerate(text)) if rng.randrange(2) else ()
        yield Word(text, start, start + 0.4, rng.random(), chars)


def spans(rng):
    for _ in range(rng.randrange(20)):
        start = rng.randrange(50) / 10
        end = start + rng.random()
        yield CensorSpan(start, end, rng.choice(VOCAB), rng.choice(VOCAB), rng.random(),
                         rng.choice([True, False]), rng.choice([True, False]))


def manifest(rng):
    for i in range(250):
        name = rng.choice(VOCAB) + "1e-7.wav"
        transcript = Transcript(name, list(words(rng)), generated_at=STAMP)
        edits = Manifest(name, list(spans(rng)), generated_at=STAMP)
        if i < 50:
            transcript.words.append(Word("ok", -0.0, 10.0 ** (i - 22), 1.0))
        yield dict(audio_path=name, generated_at=STAMP, spans=edits.to_dict()["spans"],
                   words=[dataclasses.asdict(w) for w in transcript.words]), [
            edits.to_json(), transcript.to_json()
        ]


def rules(rng):
    terms = ["a", "SHITbird", "shit", "bitch", "son of a", "son of a bitch", "café", "a a", "Ｆoo", "class"]
    stems = ["s", "shit", "it", "fuck", "class", "é", "a", "bullet", "bull", "bitch", "SHI"]
    for _ in range(500):
        data = dict(terms=rng.choices(terms, k=rng.randrange(16)),
                    stems=rng.choices(stems, k=rng.randrange(10)),
                    allowlist=rng.choices(["class", "café", "son", "a bitch", "shitake"], k=rng.randrange(3)))
        ws = list(words(rng, VOCAB + ["shitake", "fuckshit", "shitshit", "ŠHIT", "Ｆoo"]))
        if rng.randrange(3) == 0:
            ws += [Word(w, 12.0 + i, 12.6 + i, rng.random()) for i, w in enumerate("son of a bitch".split())]
        yield data, ws


def list_case(data, ws):
    toml = "\n".join(f"{key} = {json.dumps(value, ensure_ascii=False)}" for key, value in data.items())
    return dict(toml=toml, words=[dataclasses.asdict(w) for w in ws])


def wordlist(rng):
    for data, ws in rules(rng):
        yield list_case(data, ws), [dataclasses.asdict(s) for s in find_spans(ws, WordList.from_dict(data))]
    for data in [{"term": ["foo"], "stom": 4}, {"allowlist": []}, {"terms": "foo"}, {"terms": ["x", 7]},
                 {"terms": ["!!"]}, {"terms": [""]}, {"terms": ["son of a -"]}, {"terms": [], "allowlist": ["..."]},
                 {"terms": [], "allowlist": "oops"}, {"terms": [], "stems": ["two words"]},
                 {"terms": [], "stems": ["!!"]}, {"terms": [], "stems": "shit"}]:
        try:
            WordList.from_dict(data)
        except ValueError as exc:
            yield list_case(data, []), str(exc)
        else:
            raise AssertionError(data)
    path = "data/wordlist.toml"
    ws = [Word(w, float(i), i + 0.4) for i, w in enumerate(
        "fucks fuckers motherfuckers motherfucking shitty bullshit assholes shit class cockpit shitake".split())]
    yield dict(path=path, words=[dataclasses.asdict(w) for w in ws]), [
        dataclasses.asdict(s) for s in find_spans(ws, WordList.from_file(path))]
    yield dict(path="out/absent.toml", words=[]), "no wordlist at out/absent.toml"


def adjust(rng):
    for i in range(1000):
        ss = list(spans(rng))
        if i % 2 == 0:
            ss = [dataclasses.replace(s, end=round(s.end, 1)) for s in ss]
        inset = rng.choice([0.0, 0.03, -0.02, 0.05, 0.3, rng.random()])
        yield dict(spans=[dataclasses.asdict(s) for s in ss], inset=inset), [
            dataclasses.asdict(s) for s in adjust_spans(ss, inset)]


class Fake:
    def __init__(self, heard):
        self.heard = heard

    def transcribe(self, audio_path):
        assert audio_path == "test.wav"
        return self.heard


def detect(rng):
    for data, ws in rules(rng):
        inset, minimum = rng.choice([0.03, 0.0, -0.1, 0.2]), rng.choice([0.0, 0.5, 1.0, rng.random()])
        ws += [Word("tied", 20.0, 21.0, minimum)]
        data["terms"].append("tied")
        case = dict(list_case(data, ws), inset=inset, minimum=minimum)
        transcript, edits = transcribe_and_detect("test.wav", Fake(ws), WordList.from_dict(data), inset, minimum)
        transcript.generated_at = edits.generated_at = "1970-01-01T00:00:00+00:00"
        yield case, [edits.to_json(), transcript.to_json()]


def level_cases(rng):
    for _ in range(5000):
        db = rng.uniform(-120, 10)
        peak = rng.choice([-1.0, rng.uniform(-3, 0)])
        lufs = rng.choice([-17.0, -16.2, -15.8, -15.0, rng.uniform(-40, -8)])
        scale = rng.choice([32767, 2**31 - 1, rng.randrange(1, 2**31)])
        value = rng.choice([db, str(db), "floor", " floor + 12 ", "floor-0.8", "floor+.5", "floor-3.",
                            "floor-" + str(abs(db)), "1e-2", "1_200", "ceiling+12", "bad+", "nope",
                            "floor-..", "floor+1.3.4", "floor + 4 dB", "\tfloor", "floor\t-\t3"])
        try:
            resolved = levels.resolve_db(value, levels.Measured(db))
        except ValueError as exc:
            resolved = str(exc)
        yield dict(db=db, lufs=lufs, peak=peak, scale=scale, value=value), dict(
            resolved=resolved, linear=levels.db_to_linear(db), amplitude=levels.tone_amplitude(db, scale),
            gain=levels.delivery_gain(lufs), settled=levels.delivery_settled(lufs),
            meets=levels.meets_delivery(lufs, peak))


def pcm(rng):
    for i in range(600):
        channels = rng.choice([1, 2, 3, 6])
        rate = rng.choice([100, 441, 8000, 16000, 44100, 48000, 96000])
        frames = rng.randrange(1, 2000)
        samples = array("i", rng.randbytes(4 * channels * frames))
        spans_in = []
        for _ in range(rng.randrange(7)):
            start = rng.uniform(-0.2, 1.1) * frames / rate
            spans_in.append((start, start + rng.uniform(0, 1.4) * frames / rate))
        if i % 6 == 0:
            spans_in.append((0.5 / rate, (frames - 1.5) / rate))
        freq = rng.choice([37.0, 1000.0, rng.uniform(1, 20000)])
        amplitude = rng.choice([bleep.TONE_AMPLITUDE, 3_000_000_000, rng.randrange(2**31)])
        fade = rng.choice([0.0, 0.005, 0.2, rng.random() / 100])
        case = dict(samples=samples.tobytes().hex(), rate=rate, channels=channels,
                    bounds=[dict(start=a, end=b) for a, b in spans_in], freq=freq,
                    amplitude=amplitude, fade=fade, chunk=rng.randrange(1, frames + 1))
        out = bleep.bleep_pcm(samples, rate, spans_in, freq=freq, amplitude=amplitude,
                              channels=channels, fade_seconds=fade)
        yield case, out.tobytes().hex()


def load_spans(rng):
    with tempfile.TemporaryDirectory(dir="out") as d:
        path = Path(d) / "m.json"
        cases = ["not json", "[]", "{}", '{"spans": [3]}', '{"spans": [{"start":1}]}',
                 '{"spans":[{"start":0,"end":NaN}]}', '{"spans":[{"start":"2","end":"1"}]}']
        for _ in range(250):
            points = [{"start": rng.uniform(-1, 5), "end": rng.uniform(-1, 5)} for _ in range(rng.randrange(8))]
            cases.append(json.dumps(dict(spans=points)))
        for source in cases:
            path.write_text(source)
            try:
                expected = [dict(start=a, end=b) for a, b in bleep._load_spans(path)]
            except ValueError as exc:
                expected = str(exc)
            yield dict(path=str(path), source=source), expected


def speech_cases(rng):
    def finite(x):
        return x if math.isfinite(x) else None

    for _ in range(600):
        n = rng.randrange(400)
        full = [rng.choice([-math.inf, rng.uniform(-100, 0), -70.0]) for _ in range(n)]
        voice = [x - rng.uniform(0, 20) for x in full]
        if rng.randrange(5) == 0:
            voice = [-math.inf] * n
        if rng.randrange(10) == 0:
            voice.append(-18.0)
        size = max(0, n * 480 - rng.randrange(530))
        try:
            bounds = speech.speech_bounds(full, voice, size)
            if bounds:
                bounds = dict(start=bounds[0], end=bounds[1])
        except ValueError as exc:
            bounds = str(exc)
        yield dict(full=list(map(finite, full)), voice=list(map(finite, voice)), samples=size), dict(
            mean=finite(speech.mean_level(full)), loud=finite(speech.speech_level(full)),
            voiced=speech.voiced_windows(voice), bounds=bounds)


JUDGES = {"text": text, "manifest": manifest, "wordlist": wordlist, "adjust": adjust, "detect": detect,
          "levels": level_cases, "bleep": pcm, "load_spans": load_spans, "speech": speech_cases}

if __name__ == "__main__":
    for name in sys.argv[1:] or JUDGES:
        compare(name, JUDGES[name](random.Random(314159)))
