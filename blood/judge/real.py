"""Opt-in, offline prep of two real takes. Never invoked by pytest or the flake.

Set PODIO_BINARY to the installed program. Supply --take RIG VIDEO WAV twice.
Use a read-only mount for the source recordings and disable network access.
"""

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path


def run(command, work, takes, env):
    work.mkdir()
    cameras = []
    for name, video, audio in takes:
        camera = name + Path(video).suffix
        shutil.copyfile(video, work / camera)
        shutil.copyfile(audio, work / f"{name}.wav")
        cameras.append(camera)
    subprocess.run([*command, "prep", *cameras, "--keep-temp", "kept"], cwd=work, env=env, check=True, timeout=1200)


def audit(path):
    data = json.loads(path.read_text())
    del data["generated_at"]
    return data


def samples(path):
    # Keep the floating point chain at its native precision. Decode the
    # 24-bit delivery files losslessly, including the audio in the MOV.
    codec = "pcm_f32le" if path.name.endswith("_chain.wav") else "pcm_s32le"
    return subprocess.check_output([
        "ffmpeg", "-v", "error", "-xerror", "-i", path, "-map", "0:a:0", "-c:a", codec, "-f", "hash", "-",
    ], timeout=120)


def compare(old, new, name):
    a = old / "kept" / name
    b = new / "kept" / name
    assert {p.name for p in a.iterdir()} == {p.name for p in b.iterdir()}, name
    counts = {}
    for label, field in [("transcript", "words"), ("manifest", "spans")]:
        file = f"{name}_{label}.json"
        expected, actual = audit(a / file), audit(b / file)
        counts[field] = len(expected[field])
        assert expected == actual, (file, counts[field], len(actual[field]), "entries or metadata differ")
    assert counts["words"] > 0, name
    sidecar = "audio_analysis.toml"
    assert tomllib.loads((a / sidecar).read_text()) == tomllib.loads((b / sidecar).read_text()), (name, sidecar)
    for stage in ("chain", "cleaned", "censored"):
        file = f"{name}_{stage}.wav"
        assert samples(a / file) == samples(b / file), file
    output = f"{name}_prepped.mov"
    assert samples(old / output) == samples(new / output), output
    print(f"{name}: {counts['words']} words, {counts['spans']} spans, sidecar and 4 decoded audio streams matched", flush=True)


def judge(tmp, takes):
    binary = Path(os.environ["PODIO_BINARY"]).resolve(strict=True)
    assert len(takes) == 2 and len({name for name, _, _ in takes}) == 2
    assert all(name.isidentifier() for name, _, _ in takes)
    env = dict(os.environ, HOME=str(tmp), TMPDIR=str(tmp), XDG_CONFIG_HOME=str(tmp / "config"),
               XDG_CACHE_HOME=str(tmp / "cache"), HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
               HF_HUB_DISABLE_TELEMETRY="1", PYANNOTE_METRICS_ENABLED="0", ORT_DISABLE_TELEMETRY="1",
               DO_NOT_TRACK="1", DISABLE_TELEMETRY="1", PYTHONDONTWRITEBYTECODE="1")
    for key in ("PODIO_FFMPEG", "PODIO_HEAR", "PODIO_PYTHON", "PYTHONPATH"):
        env.pop(key, None)
    # WhisperX looks up Punkt only after ASR. Check it before either pass
    # and keep the tokenizer in the same private home as the model copies.
    tokenizer = Path("nltk_data/tokenizers/punkt_tab/english")
    shutil.copytree(Path.home() / tokenizer, tmp / tokenizer)
    env["NLTK_DATA"] = str(tmp / "nltk_data")
    for key, folder, model in [("HF_HOME", "huggingface", "hub/models--Systran--faster-whisper-base.en"),
                               ("TORCH_HOME", "torch", "hub/checkpoints/wav2vec2_fairseq_base_ls960_asr_ls960.pth")]:
        source = Path(os.environ.get(key, Path.home() / ".cache" / folder)) / model
        target = tmp / folder / model
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target, symlinks=True)
        else:
            shutil.copyfile(source, target)
        env[key] = str(tmp / folder)
    old, new = tmp / "python", tmp / "blood"
    run([os.environ["PODIO_JUDGE_PYTHON"], "-m", "podio"], old, takes,
        dict(env, PYTHONPATH=os.environ["PODIO_REFERENCE"]))
    run([binary], new, takes, env)
    for name, _, _ in takes:
        compare(old, new, name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--take", nargs=3, metavar=("RIG", "VIDEO", "WAV"), action="append", required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        judge(Path(directory), args.take)
