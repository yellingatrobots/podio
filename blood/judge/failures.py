"""Exercise native failure cleanup at process and filesystem boundaries, without changing tests."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from censor import FAKE
from commands import BINARY, reference

CLIENT = Path(__file__).with_name("fixture_client.py")


def run(root):
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg
    stub = root / "partial"
    stub.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{CLIENT}" "$@"\n')
    stub.chmod(0o700)
    os.environ.update(PODIO_FFMPEG=str(stub), REAL_FFMPEG=ffmpeg, PODIO_TEST_PARTIAL="1",
                      PODIO_HEAR=FAKE, XDG_CONFIG_HOME=str(root / "config"))
    source = root / "guest.wav"
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "anoisesrc=d=2:c=pink:a=0.1:s=11", source], check=True)
    spans = root / "edits.json"
    spans.write_text('{"spans": []}')
    # Make the second debug-detect write fail without touching a model.
    (root / "guest_transcript.json").mkdir()
    paths = [("normalize", [source, "--out", root / "normalized.wav"], root / "normalized.wav"),
             ("bleep", [source, spans, "--out", root / "bleeped.wav"], root / "bleeped.wav"),
             ("clean", [source, "--rig", "default"], root / "guest_cleaned.wav"),
             ("detect", [source, "--out", root / "guest_manifest.json"], root / "guest_manifest.json")]
    for name, args, output in paths:
        output.write_bytes(b"earlier output")
        expected = {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}
        argv = ["debug", name, *map(str, args)]
        p = subprocess.run([BINARY, *argv], capture_output=True, check=False, text=True, timeout=15)
        prefix = "guest  floor   -35.0 dB  48000 Hz\nerror:" if name == "clean" else "error:"
        assert p.returncode == 1 and not p.stdout and p.stderr.startswith(prefix), (name, p.stderr)
        assert expected == {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}, name
        status, out, err = reference(argv, "", 0)
        assert (status, out) == (p.returncode, p.stdout)
        assert expected == {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}, name
        if name != "detect":
            assert "stopped after writing" in err and "stopped after writing" in p.stderr
        # Only the unique scratch directory of debug clean is nondeterministic.
        def stable(text):
            return re.sub(r"/podio_[^/\s]+/guest_chain.wav", "/WORK/guest_chain.wav", text)
        assert stable(err) == stable(p.stderr), (name, err, p.stderr)
    print("failures: 4 interrupted debug writes preserved earlier outputs and removed partial files")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="out") as tmp:
        run(Path(tmp).resolve())
