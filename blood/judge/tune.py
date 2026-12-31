"""Compare session files and JSON reports, fixing only the model measurements and the seed."""

import dataclasses
import json
import random
import tempfile
from pathlib import Path
from unittest.mock import patch

from check import compare
from tuning import RIGS, profiles

from podio import interact, levers, pairs, rigs, session, tune


def cases(root, rng, count=100, *, screens=False):
    options = tune.Options(rigs.Rigs((RIGS,)), None, root, play=False)
    for i, (p, _) in enumerate(profiles(rng, count)):
        folder = root / str(i)
        folder.mkdir()
        media = folder / rng.choice(["fred.wav", "josh.mp4", "foz.wav"])
        media.write_bytes(b"not measured")
        if rng.randrange(3) == 0:
            (folder / "audio.toml").write_text(f"[takes.{media.stem}.gate]\nrange_db=-13\n")
        take, original = tune._read(media, options)
        begun = tune.Begun(media, take, original, p)
        seed = rng.getrandbits(32)
        words = ", ".join(rng.sample(list(levers.COMPLAINTS), rng.randrange(4)))
        diff = rng.random()
        work = tune.workspace(media)
        fake = pairs.Pair(work / pairs.FIRST, work / pairs.SECOND, diff)
        steps = []
        with patch.object(tune, "render", return_value=fake), patch.object(tune.random.SystemRandom, "getrandbits", return_value=seed):
            report = tune.started(begun, words, options)
            for _ in range(rng.randrange(6)):
                if report["pair"]:
                    name, value = "answer", rng.choice(session.PICKS)
                elif report["suggested"]:
                    name, value = "lever", report["suggested"][0]
                else:
                    break
                steps.append(dict(name=name, value=value))
                report = tune.step(name, media, options, value)
        source = work / tune.SESSION
        text = source.read_text()
        source.rename(folder / "reference.json")
        case = dict(media=str(media), seed=seed, words=words, steps=steps, difference=diff, profile=dataclasses.asdict(p))
        if screens:
            menu = "end" if report["state"] == "finished" else "pair" if report["pair"] else "choosing"
            yield case, [interact.measured(begun), "\n".join(interact._opened(report)), interact._screen(report, menu),
                         interact._prompt(interact.MENUS[menu]), interact._screen(report, "end")]
        else:
            yield case, [text, json.dumps(report, indent=2)]


if __name__ == "__main__":
    compare("guide", [(None, tune.guide())])
    with tempfile.TemporaryDirectory(dir="out") as tmp:
        compare("tune", cases(Path(tmp), random.Random(103)))
    with tempfile.TemporaryDirectory(dir="out") as tmp:
        compare("interact", cases(Path(tmp), random.Random(106), screens=True))
