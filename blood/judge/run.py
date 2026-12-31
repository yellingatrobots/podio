"""Run from blood/ with the reference and its own interpreter from the flake."""

import argparse
import os
import subprocess
import sys
from pathlib import Path

QUICK = (
    "check arguments capture config chain episode models ffmpeg tuning sessions tune "
    "interrupt links stale failures commands"
).split()
EXTENDED = "clean profile_cases pairs drive censor prep master".split()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true", help="the flake check subset")
    args = parser.parse_args()
    reference = Path(os.environ["PODIO_REFERENCE"]).resolve(strict=True)

    # Compare data as well as running both programs with the same inputs.
    def data(root):
        return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}

    assert data(Path("data")) == data(reference / "podio/data"), "shipped rigs, guide or wordlist differ"
    python = os.environ["PODIO_JUDGE_PYTHON"]
    env = dict(os.environ, PYTHONPATH=str(reference), PYTHONDONTWRITEBYTECODE="1",
               PODIO_PYTHON=python, PODIO_FFMPEG="", COLUMNS="80")
    subprocess.run([python, "-c", "import podio, sys; assert podio.__file__ == sys.argv[1]",
                    reference / "podio/__init__.py"], env=env, check=True)
    for name in QUICK if args.quick else EXTENDED + QUICK:
        subprocess.run([python, f"judge/{name}.py"], env=env, check=True)
    if not args.quick:
        subprocess.run([sys.executable, "judge/blackbox.py"], check=True)


if __name__ == "__main__":
    main()
