"""Opening a saved session compares the rig structurally but the episode by bytes."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

# Equivalent key order, number spelling, and comments do not stale a rig.
RIG = "[[stage]]\nname='highpass'\nf=80\n"


def check(root):
    source = root / "take.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anoisesrc=d=2:c=pink:a=0.1:s=11", source], check=True)
    rig = root / "default.toml"
    rig.write_text(RIG)
    config = root / "audio.toml"
    config.write_text("# episode\n")
    env = dict(os.environ, XDG_CONFIG_HOME=str(root / "config"))
    args = ["tune", str(source), "--rigs", str(root), "--no-play"]
    old = [sys.executable, "-m", "podio"]
    new = ["out/podio"]
    subprocess.run([*old, *args, "start", "muddy"], env=env, stdout=subprocess.PIPE, check=True)
    session = root / ".podio/tune/take/session.json"
    intact = session.read_bytes()

    def compare(expected_status, *extra):
        outputs = []
        for command in [old, new]:
            proc = subprocess.run([*command, *args, "status", *extra], env=env, capture_output=True, check=False)
            outputs.append((proc.returncode, proc.stdout, proc.stderr))
        assert outputs[0] == outputs[1] and outputs[0][0] == expected_status, (outputs[0][2], outputs[1][2])

    compare(0)
    rig.write_text("# changed layout\n[[stage]]\nf=80.0\nname='highpass'\n")
    compare(0)
    rig.write_text(RIG.replace("80", "90"))
    compare(1)
    rig.write_text(RIG)
    config.write_text("# edited\n")
    compare(1)
    compare(1, "--rig", "josh")
    assert session.read_bytes() == intact
    session.write_text(json.dumps({"version": 2}))
    compare(1)
    for damaged in [{}, {"version": 1}, {"version": 1, "profile": {}}]:
        session.write_text(json.dumps(damaged))
        compare(1)
    print("stale: 9 reopening and refusal cases matched")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="out") as tmp:
        check(Path(tmp).resolve())
