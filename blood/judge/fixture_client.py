"""The process side of the repository tests' model and recording doubles."""

import json
import os
import subprocess
import sys
import wave
from pathlib import Path

# Inject faults at the executable boundary, never in the application.
if "REAL_FFMPEG" in os.environ:
    ffmpeg = os.environ["REAL_FFMPEG"]
    out = Path(sys.argv[-1])
    if "PODIO_TEST_PARTIAL" in os.environ and out.name.startswith(".") and out.suffix == ".wav":
        if "-i" in sys.argv and sys.argv[sys.argv.index("-i") + 1] == "-":
            sys.stdin.buffer.read()
        out.write_bytes(b"not a finished file")
        print("stopped after writing", file=sys.stderr)
        sys.exit(7)
    if "PODIO_TEST_METER" in os.environ and any("alimiter=" in arg for arg in sys.argv):
        subprocess.run([ffmpeg, *sys.argv[1:]], check=True, timeout=30)
        print(os.environ["PODIO_TEST_METER"], file=sys.stderr)
        sys.exit(0)
    os.execv(ffmpeg, [ffmpeg, *sys.argv[1:]])

mode = os.environ["PODIO_TEST_MODE"]
if mode == "bumper":
    if "-devices" in sys.argv:
        print(" D  openal    capture")
        sys.exit(0)
    if "-list_devices" in sys.argv:
        print("List of OpenAL capture devices:\n[AL]    PodMic")
        sys.exit(0)

with Path(os.environ["PODIO_TEST_LOG"]).open("a") as log:
    print(json.dumps(sys.argv[1:]), file=log)
if mode == "bumper":
    status = int(os.environ["PODIO_TEST_CAPTURE"])
    if status == 0:
        Path(sys.argv[-1]).write_bytes(b"RIFF")
    sys.exit(status)

with wave.open(sys.argv[1]) as wav:
    assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (16000, 1, 2)
    assert wav.getnframes() > 0
print(os.environ["PODIO_TEST_WORDS"])
