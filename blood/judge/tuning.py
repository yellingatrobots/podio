"""Random measured profiles and chains; compare proposed settings and explanations."""

import dataclasses
import random
import tomllib
from pathlib import Path

from check import compare

from podio import autotune, config, levers, profile
from podio.levels import Measured

RIGS = Path("data/rigs")
DEFAULT = tomllib.loads((RIGS / "default.toml").read_text())["stage"]


def profiles(rng, count):
    for _ in range(count):
        floor = rng.uniform(-90, -35)
        speech = rng.uniform(-45, -10)
        p = profile.Profile(floor, speech, rng.choice([None, floor + rng.uniform(0, 10)]),
                            rng.choice([None, floor + rng.uniform(5, 28)]), rng.uniform(-6, 2),
                            {k: v + rng.uniform(-10, 10) for k, v in profile.REFERENCE_TONE.items()},
                            rng.uniform(-20, -2), rng.choice([None, rng.uniform(1, 15)]),
                            {k: (float(i), 8.0) for i, k in enumerate(profile.PURPOSES)})
        chain = tomllib.loads(rng.choice(sorted(RIGS.glob("*.toml"))).read_text())["stage"]
        for spec in chain:
            if rng.randrange(4) == 0:
                spec["enabled"] = rng.choice([False, True])
            if spec["name"] == "eq" and rng.randrange(2):
                spec["bands"] = [dict(f=f, width=1.5, gain_db=-2.5) for f in rng.sample([110, 560, 1200, 150, 280], 3)]
            if spec["name"] == "gate" and rng.randrange(2):
                spec["threshold_db"] = rng.choice(["floor + 12", -48.1])
        yield p, chain


def request(p, chain):
    return dict(p=dataclasses.asdict(p), source="stage=" + config.toml_value(chain))


def proposals(rng):
    for p, chain in profiles(rng, 300):
        keep = rng.sample([s["name"] for s in chain], rng.randrange(4))
        offer = autotune.propose(p, chain, frozenset(keep))
        changes = autotune.changes(chain, offer.chain, Measured(p.floor_db))
        set_by_ear = sorted(autotune.set_stages(chain, DEFAULT))
        yield dict(request(p, chain), keep=keep), dict(chain=config.toml_value(offer.chain), reasons=offer.reasons,
            warnings=offer.warnings, changes=changes, set_by_ear=set_by_ear)


def settings(rng):
    for p, chain in profiles(rng, 600):
        if rng.randrange(3) == 0:
            chain.pop(rng.randrange(len(chain)))
        words = rng.choices(list(levers.COMPLAINTS), k=rng.randrange(1, 5))
        names, notes = levers.suggest(tuple(words), p, chain)
        lever = rng.choice(list(levers.LEVERS.values()))
        value = rng.uniform(lever.low - 1, lever.high + 1)
        snapped = lever.snapped(value)
        why = levers.unusable(lever, chain)
        expected = dict(names=names, notes=notes, snapped=snapped, shown=lever.shown(snapped), why=why, off=lever.off(p),
                        before=None, after=None)
        if not why:
            expected.update(before=lever.read(chain, Measured(p.floor_db)), after=config.toml_value(lever.write(chain, snapped)))
        yield dict(request(p, chain), lever=lever.name, value=value, words=words), expected


if __name__ == "__main__":
    compare("autotune", proposals(random.Random(234)))
    compare("levers", settings(random.Random(235)))
