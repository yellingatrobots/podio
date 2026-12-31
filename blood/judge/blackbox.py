"""Run the actual command, replacing only the external models, player and recorder."""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLIENT = ROOT / "judge/fixture_client.py"
BINARY = Path(os.environ.get("PODIO_BINARY", ROOT / "out/podio")).resolve(strict=True)
CALLS = []


def invoke(argv, tmp):
    # Empty, not unset: the Nix wrapper must not substitute a real player,
    # recorder or decoder in tests that control PATH (including a missing ffmpeg).
    log = tmp / "requests"
    env = dict(os.environ, PODIO_HEAR=str(CLIENT), PODIO_PYTHON=sys.executable,
               PODIO_TEST_MODE=argv[0], PODIO_TEST_LOG=str(log), PODIO_FFMPEG="")
    env.pop("REAL_FFMPEG", None)
    if argv[0] == "bumper" or "PODIO_TEST_PARTIAL" in env or "PODIO_TEST_METER" in env:
        backend = tmp / "fake-ffmpeg"
        backend.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{CLIENT}" "$@"\n')
        backend.chmod(0o700)
        env["PODIO_FFMPEG"] = str(backend)
        if argv[0] == "bumper":
            env["PATH"] = str(tmp)
        else:
            env["REAL_FFMPEG"] = shutil.which("ffmpeg")
    if argv[0] == "devices":
        assert not shutil.which("ffmpeg")
    if "play" in argv or (argv[0] == "tune" and "--no-play" not in argv):
        # conftest puts its player beside a link to ffmpeg, before anything real.
        assert Path(shutil.which("ffplay")).parent == Path(shutil.which("ffmpeg")).parent
        assert "played.txt" in Path(shutil.which("ffplay")).read_text()
    typed = sys.stdin.read() if isinstance(sys.stdin, io.StringIO) else ""
    result = subprocess.run([BINARY, *argv], env=env, input=typed, capture_output=True, text=True, timeout=60, check=False)
    if "PODIO_TEST_PARTIAL" in env:
        assert "stopped after writing" in result.stderr, result.stderr
    if log.exists():
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        if argv[0] == "bumper":
            assert "PODIO_TEST_CAPTURE" in env, "unexpected attempt to record"
        else:
            assert "PODIO_TEST_WORDS" in env, "unexpected attempt to transcribe"
        if "PODIO_TEST_CALLS" in env:
            Path(env["PODIO_TEST_CALLS"]).write_text(json.dumps(calls))
    return result


def main(argv):
    CALLS.append(os.environ["PYTEST_CURRENT_TEST"].rsplit(" (", 1)[0])
    with tempfile.TemporaryDirectory() as tmp:
        result = invoke(argv, Path(tmp))
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    if result.returncode == 2:
        raise SystemExit(2)
    return result.returncode


if __name__ == "__main__":
    sys.exit(subprocess.call([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *(sys.argv[1:] or [ROOT.parent / "tests"])], cwd=ROOT.parent))
