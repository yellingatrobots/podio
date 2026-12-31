"""The only planned differences from a16e909 are the two release stamps."""

import tomllib
from pathlib import Path

REFERENCE = "podio 0.8.0"
RELEASE = "podio " + tomllib.loads((Path(__file__).resolve().parents[2] / "pyproject.toml").read_text())["project"]["version"]


def version_line(reference):
    assert reference == REFERENCE + "\n", reference
    return RELEASE + "\n"


def prep_metadata(reference):
    # Preserve the rest of the ffprobe output byte for byte, including the
    # bleep count. A missing, duplicate or wrong reference stamp is an error.
    old = (REFERENCE + ": ").encode()
    assert reference.count(old) == 1, reference
    return reference.replace(old, (RELEASE + ": ").encode(), 1)
