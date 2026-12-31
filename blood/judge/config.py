"""Parity of the ordered rig search path, discovery, TOML and overrides."""

import json
import random
import tempfile
import tomllib
from pathlib import Path

from check import compare

from podio import config

SHIPPED = Path("data/rigs")


def rig_cases(tmp, rng):
    for i, contents in enumerate([None, "", "rigs='mine'", "rigs='gone'", "rigs=3", "rig='show'",
                                  "rigs=''", "rigs='~no-such-podio-user/rigs'", "rigs = \n"]):
        root = tmp / str(i)
        root.mkdir()
        for name in ["mine", "rigs"]:
            own = root / name
            own.mkdir()
            for speaker in ["zoë", "josh", "alice", "foo.bar"]:
                (own / f"{speaker}.toml").write_text(f"audio_delay_frames={rng.randint(-5, 5)}")
        if contents is not None:
            (root / "config.toml").write_text(contents)
        for given in [None, root / "mine", root / "unknown"]:
            for target in ["josh", "missing", "zoë", "foz"]:
                case = dict(given=str(given) if given else None, shipped=str(SHIPPED), root=str(root), target=target)
                try:
                    rigs = config.find_rigs(given, SHIPPED, root)
                    result = dict(names=rigs.names(), path=str(rigs.find(target)),
                                  write=str(config.rigs_to_write(given, root)))
                except ValueError as exc:
                    result = str(exc)
                yield case, result


def discovery(tmp, rng):
    for i in range(40):
        root = tmp / f"media{i}"
        root.mkdir()
        for _ in range(20):
            name = rng.choice(["a", "B", "A", "é", "b.2", "B_prepped", "a_muxed", "normalized", "a_mastered", "a_censored"])
            (root / (name + rng.choice([".wav", ".mp4", ".mov", ".WAV", ".m4v", ".mkv", ".txt"]))).touch()
        yield str(root), list(map(str, config.find_takes(root)))


def merges(rng):
    for _ in range(350):
        entries = []
        for name in rng.sample(["a", "b", "c", "d"], rng.randrange(5)):
            entries.append(f'{{ name="{name}", enabled=false, f={rng.uniform(1, 200)}, model="x" }}')
        lines = ["stage=[" + ", ".join(entries) + "]", "[settings]"]
        for name in rng.sample(["a", "b", "c", "d"], rng.randrange(4)):
            lines.append(f'{name}={{ enabled=true, bands=[{{f=80, gain_db=-2.5}}], name="{name}" }}')
        source = "\n".join(lines)
        data = tomllib.loads(source)
        try:
            result = config.toml_value(config.merge_chain(data["stage"], data["settings"]))
        except ValueError as exc:
            result = str(exc)
        yield source, result


def values(rng):
    for _ in range(300):
        value = [rng.uniform(-1e-5, 1e-5), False, 2.0, 3, 5.25, 1e18, '"a\\b',
                 dict(f=rng.randrange(24), width=rng.random(), gain_db=-3.0)]
        source = "value = [" + ", ".join(json.dumps(x) for x in value[:-1]) + ", " + config.toml_value(value[-1]) + "]"
        yield source, config.toml_value(tomllib.loads(source)["value"])


if __name__ == "__main__":
    rng = random.Random(1701)
    with tempfile.TemporaryDirectory(dir="out") as d:
        tmp = Path(d)
        compare("rigs", rig_cases(tmp, rng))
        compare("discovery", discovery(tmp, rng))
        compare("merges", merges(rng))
        compare("values", values(rng))
