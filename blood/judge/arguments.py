"""Exercise the parser without running any command, especially not bumper."""

import contextlib
import io
import os
import random

from check import compare
from help_pages import pages
from release import version_line

from podio import bleep, detect
from podio.cli import WORDLIST, build_parser


def examples(rng, parser):
    for cmd, _ in pages(parser):
        prefix = [] if cmd == "podio" else ["debug", cmd] if cmd in ("clean", "detect", "bleep", "mux", "normalize") else [cmd]
        yield [*prefix, "--help"]
        yield prefix
        yield [*prefix, "--bad"]
        yield [*prefix, "--bad", "a", "b"]
    for args in ["--version", "-h", "--ver", "clean a", "debug unknown", "tune a bad", "prep --r x", "prep --rig", "prep --jobs 0 x",
                 "prep f -j-3", "prep -jbad", "prep -j 1.5 a", "debug mux a b --audio-delay-frames a", "debug detect a --inset hi",
                 "prep f --no-bleep g", "tune --guide", "tune f --no-play start", "censor --out=x a --model=foo", "init -- --test.wav",
                 "debug bleep a b --freq=42.5", "debug clean x y --rig default --dry-run", "prep f --keep-temp out --jobs=3"]:
        yield args.split()
    for _ in range(400):
        command = rng.choice(["prep", "master", "censor", "init", "tune", "speech", "bumper", "devices", "debug clean", "debug detect",
                              "debug bleep", "debug mux", "debug normalize"])
        opts = rng.choice([[], ["--out", "out.wav"], ["--rig", "josh"], ["--auto"], ["--no-bleep"], ["--force"], ["-j2"],
                           ["--inset", "-0.1"], ["--device", "2"], ["--audio-delay-frames", "-2"], ["--min-confidence", "0.7"]])
        files = ["a.wav", "b.wav", "c.wav"][:rng.randrange(4)]
        yield [*command.split(), *(opts + files if rng.randrange(2) else files + opts)]


    for _ in range(100):
        detection = ["--model", rng.choice(["large-v3", "base.en", "tiny"]), "--asr-device", rng.choice(["cuda", "cpu"]),
                     "--language=nl", "--min-confidence", str(rng.random()), "--inset=" + str(rng.uniform(-0.2, 0.2)), "--wordlist", "./a b/words.toml"]
        rig = ["--rigs", "./rigs", "--rig", "josh", "--rnnoise-models", "./m"]
        yield ["prep", "a.wav", "b.mp4", *detection, *rig, "--keep-temp=files", "-j", str(rng.randrange(1, 16))]
        yield ["censor", *detection, "a.wav", "--freq", str(rng.uniform(100, 2000)), "--out", "./a.mov"]
        yield ["debug", "detect", "./a.wav", *detection, "--out", "./out.json"]
        yield ["tune", *rig, "a.wav", rng.choice(["start", "answer", "accept"]), "--force", "--save-rig=foo", "--no-play"]
        yield ["bumper", "--device", rng.choice(["0", "1", "mic 2"]), "--force", "a.wav"]


def effective(a):
    default = detect.Detection()
    cmd = a.step if a.command == "debug" else a.command
    fields = ["file", "step", "value"] if cmd == "tune" else ["file", "video", "audio", "manifest"]
    operands = getattr(a, "files", [getattr(a, k) for k in fields if getattr(a, k, None) is not None])
    flags = ["auto", "dry_run", "force", "guide", "no_bleep", "no_compress", "no_play"]
    switches = [k.replace("_", "-") for k in flags if getattr(a, k, False)]

    def path(k):
        v = getattr(a, k, None)
        return None if v is None else str(v)

    return dict(command=cmd, operands=list(map(str, operands)), switches=switches, jobs=getattr(a, "jobs", None),
                frames=getattr(a, "audio_delay_frames", 0), freq=getattr(a, "freq", bleep.TONE_HZ),
                model=getattr(a, "model", default.model), device=getattr(a, "asr_device", default.asr_device),
                language=getattr(a, "language", default.language), minimum=getattr(a, "min_confidence", default.min_confidence),
                inset=getattr(a, "inset", default.inset), microphone=getattr(a, "device", None), rig=getattr(a, "rig", None),
                rigs=path("rigs"), save=getattr(a, "save_rig", None), keep=path("keep_temp"), models=path("models"),
                rules=None if getattr(a, "wordlist", None) == WORDLIST else path("wordlist"), out=path("out"))


def cases(rng):
    os.environ["COLUMNS"] = "80"
    parser = build_parser()
    for args in examples(rng, parser):
        with contextlib.redirect_stderr(io.StringIO()) as err, contextlib.redirect_stdout(io.StringIO()) as out:
            try:
                parsed = parser.parse_args(args)
            except SystemExit as exc:
                stdout = out.getvalue()
                if args in (["--version"], ["--ver"]):
                    stdout = version_line(stdout)
                result = [exc.code, stdout, err.getvalue()]
            else:
                result = [0, effective(parsed), ""]
        yield args, result


if __name__ == "__main__":
    compare("arguments", cases(random.Random(53)))
