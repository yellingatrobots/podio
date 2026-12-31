"""Black-box test helpers. No imports from the Python reference or the speech stack."""

import json
import re
import subprocess
import tomllib
from collections import namedtuple
from types import SimpleNamespace

from blood.judge.blackbox import ROOT

RIGS = ROOT / "data/rigs"
Loudness = namedtuple("Loudness", "integrated_lufs true_peak_db")


def probe(command, request, *, env=None):
    output = subprocess.check_output([ROOT / "out/judge", command], cwd=ROOT, env=env,
                                     input=json.dumps(request, allow_nan=False).encode(), timeout=60)
    return json.loads(output)


def run(command):
    return subprocess.run(command, capture_output=True, text=True, timeout=60, check=True).stderr


def measure(path):
    output = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-map", "0:a:0",
                  "-af", "ebur128=peak=true", "-f", "null", "-"])
    summary = output.rsplit("Summary:", 1)[1]
    return Loudness(float(re.search(r"I:\s*([-\d.]+) LUFS", summary)[1]),
                    float(re.search(r"Peak:\s*([-\d.]+) dBFS", summary)[1]))


def load_take(media, rigs=RIGS):
    result = probe("takes", dict(media=str(media), dirs=[str(rigs)], rig=None, unnamed=None))
    assert isinstance(result, dict), result
    result["chain"] = tomllib.loads("stage=" + result["chain"])["stage"]
    return SimpleNamespace(**result)


def stages(chain):
    return probe("settings", dict(chain=chain))


def profile(path):
    result = probe("measure", str(path))
    if isinstance(result, str):
        raise ValueError(result)
    result["excerpts"] = {key: tuple(value) for key, value in result["excerpts"].items()}
    return SimpleNamespace(**result)


def propose(profile, chain):
    result, reasons, warnings, clipped = probe("proposal", dict(profile=vars(profile), chain=chain))
    return SimpleNamespace(chain=result, reasons=reasons, warnings=warnings, clipped=clipped)
