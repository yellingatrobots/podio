"""Follow file and rig symlinks, including the take's saved source mark."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="out") as tmp:
        work = Path(tmp).resolve()
        audio = work / "raw.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anoisesrc=d=2:c=pink:a=0.1:s=11", audio], check=True)
        (work / "josh.wav").symlink_to(audio)
        rigs = work / "rigs"
        rigs.mkdir()
        (rigs / "josh.toml").symlink_to(Path("data/rigs/josh.toml").resolve())
        (work / "linked").symlink_to(rigs)
        env = dict(os.environ, XDG_CONFIG_HOME=str(work / "config"))
        for args in [["speech", "josh.wav"], ["debug", "clean", "--dry-run", "josh.wav", "--rigs", "linked"],
                     ["tune", "josh.wav", "start", "muddy", "--no-play"], ["tune", "josh.wav", "status", "--no-play"]]:
            outputs = []
            for command in [[sys.executable, "-m", "podio"], [Path("out/podio").resolve()]]:
                p = subprocess.run([*command, *args], cwd=work, env=env, capture_output=True, check=False)
                outputs.append((p.returncode, p.stdout, p.stderr))
                if "start" in args and p.returncode == 0:
                    stored = work / ".podio/tune/josh/session.json"
                    mark = json.loads(stored.read_text())["about"]["source"]
                    assert mark["mtime_ns"] == audio.stat().st_mtime_ns and mark["size"] == audio.stat().st_size
                    if len(outputs) == 1:
                        stored.rename(work / "reference.json")
            assert outputs[0] == outputs[1] and outputs[0][0] == 0, (args, outputs[0][2], outputs[1][2])
        print("links: 4 commands and source marks matched")
