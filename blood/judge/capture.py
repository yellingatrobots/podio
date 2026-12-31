"""Synthetic device listings and argv only: never probe hardware or record."""

import dataclasses
import random
from pathlib import Path
from unittest.mock import patch

from check import compare

from podio import capture


def cases(rng):
    with patch.object(capture.ffmpeg, "executable", return_value="fake-ffmpeg"):
        for _ in range(400):
            platform = rng.choice(["linux", "darwin", "linux2", "win32", "linux"])
            installed = " D. = Demuxing supported\n" + "".join(
                f" {rng.choice(['D ', 'DE', ' E'])} {name}    input\n" for name in ("openal", "pulse", "alsa", "avfoundation"))
            openal = "[AL @ 0] List of OpenAL capture devices:\n" + "".join(
                f"[AL @ 0]    mic {n} — a [b]\n" for n in range(rng.randrange(4))) + "[AL @ 0] End\n"
            outputs = {"openal": rng.choice([openal, "bad", openal]), "pulse": rng.choice(["Cannot list sources", "", "* abc [ABC] (audio)"]),
                       "alsa": "  v [] (video)\n* hw:0 [My mic] (audio, video)\n  hw:1 [] (audio)"}
            chosen = rng.choice([None, "0", "02", "name", "", "1"])
            force = rng.choice([True, False])
            case = dict(platform=platform, installed=installed, outputs=outputs, chosen=chosen, force=force)
            try:
                backends = capture.backend_for(platform, capture.parse_backends(installed))
                backend, devices = capture.enumerate_devices(backends, lambda cmd, outputs=outputs: outputs["openal" if "-f" in cmd else cmd[-1]])
                device = capture.resolve_device(chosen, devices, backend)
                args = capture.record_command(backend, device, Path("out.wav"), overwrite=force)
            except ValueError as exc:
                yield case, str(exc)
            else:
                yield case, [dict(backend=backend.format, devices=list(map(dataclasses.asdict, devices))), backend.list_command(), args]


if __name__ == "__main__":
    compare("capture", cases(random.Random(824)))
