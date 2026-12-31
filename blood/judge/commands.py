"""Compare whole processes, including each file they leave behind. No live model or microphone."""

import argparse
import contextlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from censor import FAKE, audit
from clean import sidecar
from ffmpeg import samples
from prep import inputs
from release import prep_metadata, version_line

from podio import cli, tune

BINARY = Path(os.environ.get("PODIO_BINARY", "out/podio")).resolve(strict=True)
# The Python program gets the same word fixture and the random seed Blood
# recorded in its session. Everything else, including argparse, runs normally.
REFERENCE = '''
import sys
from unittest.mock import patch
from podio import cli, prep, tune
sys.path.insert(0, sys.argv[1])
from fake_hear import Fake
with (patch.object(cli, "WhisperXTranscriber", Fake), patch.object(prep, "WhisperXTranscriber", Fake),
      patch.object(tune.random.SystemRandom, "getrandbits", return_value=int(sys.argv[2]))):
    sys.exit(cli.main(sys.argv[3:]))
'''


def run(cmd, typed):
    env = os.environ.copy()
    if env.get("PODIO_FFMPEG"):
        env["PATH"] = str(Path(env["PODIO_FFMPEG"]).parent)
    p = subprocess.run(cmd, input=typed, capture_output=True, text=True, timeout=60, check=False, env=env)
    # ffmpeg identifies failed inputs by the address of a fresh allocation.
    return p.returncode, p.stdout, re.sub(r" @ 0x[0-9a-f]+\]", " @ ADDRESS]", p.stderr)


def reference(args, typed, seed):
    return run([sys.executable, "-c", REFERENCE, Path(__file__).parent, str(seed), *args], typed)


def decoded(path):
    streams = subprocess.check_output([
        "ffprobe", "-v", "error", "-of", "json", "-show_entries",
        "stream=codec_type,codec_name,width,height,sample_rate,channels,time_base,duration_ts:format_tags=comment", path,
    ], timeout=15)
    frames = b""
    if any(s["codec_type"] == "video" for s in json.loads(streams)["streams"]):
        frames = subprocess.check_output([
            "ffmpeg", "-v", "error", "-i", path, "-map", "0:v:0", "-fps_mode", "passthrough",
            "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
        ], timeout=15)
        assert frames, path
    return streams, samples(path), frames


def read(path):
    if path.suffix in {".mp4", ".mov", ".wav", ".mkv"}:
        return decoded(path)
    if path.name == "audio_analysis.toml":
        return sidecar(path.parent)
    if path.suffix == ".json":
        return audit(path)
    return path.read_bytes()


def compare_files(cmd, initial, work, saved):
    def names(root):
        return {p.relative_to(root) for p in root.rglob("*") if p.is_file()}

    new, old = names(saved), names(work)
    assert new == old, (cmd, new ^ old)
    for key in old:
        # Do not try to decode the intentionally corrupt inputs. Also check
        # that neither command changed a recording it was given.
        if (initial / key).is_file() and key.suffix in {".wav", ".mp4", ".mov"}:
            assert (initial / key).read_bytes() == (saved / key).read_bytes() == (work / key).read_bytes(), (cmd, key)
        else:
            expected = read(work / key)
            if cmd.startswith("prep ") and key.name.endswith(("_prepped.wav", "_prepped.mov")):
                streams, pcm, frames = expected
                expected = prep_metadata(streams), pcm, frames
            assert read(saved / key) == expected, (cmd, key)


def options(parser):
    """A new flag in the reference must have its own whole-command case."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for sub in action.choices.values():
                yield from options(sub)
    yield parser.prog.split()[1:], set(parser._option_string_actions)


def commands(root):
    initial = root / "inputs"
    initial.mkdir()
    inputs(initial)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=96x64:r=15:d=2", "-i", initial / "a.wav",
                    "-c:v", "mpeg4", "-c:a", "pcm_s24le", initial / "c.mov"], check=True, timeout=15)
    (initial / "edits.json").write_text('{"spans":[{"start":0.21,"end":0.75}]}')
    (initial / "backwards.json").write_text('{"spans":[{"start":1,"end":0}]}')
    for ext in ("wav", "mp4", "mov"):
        (initial / f"bad.{ext}").write_bytes(b"not a recording")
    shutil.copytree(cli.RIGS, initial / "rigs")
    # The reference lives in the read-only Nix store. This is the user's
    # writable rig directory in the --save-rig cases, not the installation.
    (initial / "rigs").chmod(0o755)
    required = {tuple(args): flags for args, flags in options(cli.build_parser())}
    total = 0

    def compare(line, status=0, typed="", *, resume=False):
        nonlocal total
        args = shlex.split(line)
        prefix = tuple(args[:2] if args[:1] == ["debug"] and len(args) > 1 and not args[1].startswith("-") else args[:1])
        if not prefix or prefix[0].startswith("-"):
            prefix = ()
        work = root / "episode"
        os.environ["XDG_CONFIG_HOME"] = str(work / "config")
        saved = root / f"actual{total}"
        if resume:
            start = root / f"start{total}"
            shutil.copytree(work, start)
        else:
            start = initial
            if work.exists():
                work.rename(root / f"old{total}")
            shutil.copytree(start, work)
        with contextlib.chdir(work):
            got = run([BINARY, *args], typed)
            session = tune.workspace(work / "a.wav") / tune.SESSION
            seed = json.loads(session.read_text())["seed"] if session.exists() else 0
        work.rename(saved)
        shutil.copytree(start, work)
        with contextlib.chdir(work):
            wanted = reference(args, typed, seed)
        if line == "--version":
            wanted = wanted[0], version_line(wanted[1]), wanted[2]
        for tag, a, b in zip(["status", "stdout", "stderr"], got, wanted, strict=True):
            if a != b:
                at = next((i for i, (x, y) in enumerate(zip(str(a), str(b), strict=False)) if x != y), 0)
                region = slice(max(0, at-80), at+320)
                raise AssertionError((line, tag, str(a)[region], str(b)[region], got[2][-300:]))
        assert wanted[0] == status, (line, wanted)
        compare_files(line, initial, work, saved)
        if not status:
            required[prefix].difference_update(arg.split("=")[0] for arg in args)
        total += 1

    def usage(prefix):
        for flag in ("--help", "-h"):
            compare(" ".join([*prefix, flag]))
        compare(" ".join([*prefix, "--bad"]), 2)

    capture = {("devices",), ("bumper",)}
    for prefix in required:
        if prefix not in capture:
            usage(prefix)
    compare("--version")
    for line in ["", "debug", "unknown", "speech", "prep --jobs 0 x", "prep --jobs xx x", "prep --rig", "prep --r a",
                 "censor c.mov --freq invalid", "debug mux c.mov a.wav --audio-delay-frames x", "debug detect b.mp4 --inset x"]:
        compare(line, 2)
    for line in ["prep --no-bleep x", "prep a.wav --no-bleep", "prep a.wav --rig default --wordlist bad.toml", "debug detect a --wordlist bad",
                 "tune", "tune a.wav status", "tune a.wav --auto start", "tune a.wav lever", "tune a.wav answer --save-rig x",
                 "init a.wav", "init a.wav ../a.wav", "master nothere", "master a.wav --out a.wav", "censor a.wav --out a.wav",
                 "debug bleep a.wav missing", "debug bleep c.mov backwards.json", "speech missing", "debug mux a.wav a.wav --audio-delay-frames 1",
                 "debug normalize bad.wav", "debug mux bad.mp4 a.wav", "speech bad.mov"]:
        compare(line, 1)
    detection = "--wordlist words.toml --model tiny --asr-device cpu --language en --inset .04 --min-confidence .5"
    rig = "--rigs rigs --rig default --rnnoise-models models"
    for line in ["tune --guide", "speech a.wav", "speech b.mp4", "speech c.mov", "debug normalize b.mp4", "debug normalize a.wav --out custom.wav",
                 "debug normalize c.mov", "debug mux b.mp4 a.wav --audio-delay-frames -2", "debug mux b.mp4 a.wav --out result.mp4",
                 "debug mux c.mov a.wav --audio-delay-frames 3", "debug bleep b.mp4 edits.json --out result.mov --freq 650",
                 "debug bleep a.wav edits.json", "debug bleep c.mov edits.json --out result.mp4", f"debug detect a.wav {detection} --out a_manifest.json",
                 "debug detect c.mov", "debug detect b.mp4", f"debug clean a.wav --dry-run {rig}", "debug clean a.wav --rig default",
                 f"debug clean b.mp4 c.mov {rig}", "master b.mp4", "master c.mov", "master a.wav --no-compress --out mix.mp4",
                 "censor a.wav --wordlist words.toml", "censor b.mp4 --freq=700 --min-confidence=0.5 --out done.mov", f"censor c.mov {detection}",
                 "prep a.wav --rig default --no-bleep", "prep c.mov -j 1 --rig default --no-bleep", "prep b.mp4 -j1 --rig default --keep-temp kept --wordlist words.toml",
                 f"prep a.wav b.mp4 c.mov --jobs 1 --keep-temp kept {detection} {rig}", "init --force a.wav b.mp4", "init --force --rigs rigs",
                 "tune a.wav --auto --save-rig guest", f"tune c.mov --auto --force --save-rig guest {rig}", "tune a.wav --no-play"]:
        compare(line, typed="muddy\nq\n")
    for step in ("start muddy", "status", "lever mud", "play", "answer first", "undo", "answer same", "answer second", "accept --save-rig guest",
                 "start muddy", "discard"):
        compare(f"tune a.wav {step} --no-play", resume=not step.startswith("start"))

    # The only recording backend on this PATH copies a generated tone.
    fake = root / "fake-ffmpeg"
    fake.write_text('''#!/bin/sh
case "$*" in
*-devices*) echo ' D  openal    capture';;
*-list_devices*) printf '[al] List of OpenAL capture devices:\\n[al]    Mock Mic\\n';;
*) for out do :; done
   if [ "$out" = recorded.wav ]; then "$COPY" a.wav "$out"; else exit 7; fi;;
esac
''')
    fake.chmod(0o700)
    with patch.dict(os.environ, PODIO_FFMPEG=str(fake), COPY=shutil.which("cp")):
        # Even a regression in help or error handling cannot start a real recording.
        for prefix in sorted(capture):
            usage(prefix)
        compare("devices")
        compare("bumper a.wav", 1)
        compare("bumper --device 50", 1)
        compare("bumper --device 0", 1)
        compare("bumper recorded.wav --force --device 0")
    assert not any(required.values()), required
    print(f"commands: {total} matched (all flags, status, stdout, stderr, decoded samples and frames, JSON and TOML)")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="out") as tmp:
        with patch.dict(os.environ, COLUMNS="80", PODIO_PYTHON=sys.executable, PODIO_HEAR=FAKE, PODIO_FFMPEG=""):
            commands(Path(tmp).resolve())
