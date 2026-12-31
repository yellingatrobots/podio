"""Prep complete generated takes, exercising the fake model, sync, and simultaneous workers."""

import io
import json
import os
import subprocess
import tempfile
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from censor import FAKE, audit
from clean import sidecar
from fake_hear import Fake
from ffmpeg import samples
from release import prep_metadata
from tuning import RIGS

from podio import detect, prep, rigs


def inputs(root):
    rules = root / "words.toml"
    rules.write_text('terms=["fuck", "dammit"]\n')
    wav, video = root / "a.wav", root / "b.mp4"
    (root / "audio.toml").write_text("[takes.a]\naudio_delay_frames=-1\n[takes.b]\naudio_delay_frames=2\n")
    src = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anoisesrc=d=2:c=pink:a=0.1:s=11"]
    subprocess.run([*src, wav], check=True)
    subprocess.run([*src, "-f", "lavfi", "-i", "color=c=red:r=25:d=2:s=96x64", "-c:v", "mpeg4", video], check=True)
    return [wav, video], rules


def outputs(paths, keep):
    result = {}
    for path in paths:
        out = prep.output_path(path)
        result[out.name] = samples(out)
        result[out.name + "tag"] = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format_tags=comment", out])
    if keep:
        for path in keep.glob("*/*"):
            if path.suffix == ".toml":
                result[str(path)] = sidecar(path.parent)
            elif path.suffix == ".json":
                result[str(path)] = audit(path)
            else:
                result[str(path)] = samples(path)
    return result


def check(root, parallel, bleep):
    root.mkdir()
    files, rules = inputs(root)
    keep = root / "kept" if bleep else None
    jobs = prep.plan(files, rigs=rigs.Rigs((RIGS,)), rig="default", bleep=bleep, wordlist=None,
                     default_wordlist=rules, detection=detect.Detection(), rnnoise_models=root, keep_temp=keep)
    stderr = io.StringIO()
    with patch.object(prep, "WhisperXTranscriber", Fake), redirect_stderr(stderr):
        assert prep.run(jobs, 1) == 0
    expected = outputs(files, keep)
    for path in files:
        tag = prep.output_path(path).name + "tag"
        expected[tag] = prep_metadata(expected[tag])
    if keep:
        keep.rename(root / "reference")
    for job in jobs:
        job.output.rename(root / ("reference_" + job.output.name))
    case = dict(files=list(map(str, files)), rules=str(rules), keep=str(keep) if keep else None, bleep=bleep, parallel=parallel)
    result = subprocess.run(["out/judge", "prep"], input=json.dumps(case), capture_output=True, text=True, check=False,
                            env=dict(os.environ, PODIO_HEAR=FAKE))
    assert result.returncode == 0 and result.stdout == "0\n", result.stderr
    wanted, got = stderr.getvalue().splitlines(), result.stderr.splitlines()
    if parallel > 1:
        wanted.sort()
        got.sort()
    assert wanted == got, (wanted, got)
    actual = outputs(files, keep)
    assert actual.keys() == expected.keys()
    for key, raw in actual.items():
        assert raw == expected[key], key


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="out") as tmp:
        check(Path(tmp) / "one", 1, False)
        check(Path(tmp) / "both", 2, True)
    print("prep: 4 WAV/video outputs, tags, stderr, kept files and decoded samples matched")
