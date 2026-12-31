"""Replay files written by Python; compare wire bytes, both chains and the full position."""

import dataclasses
import random

from check import compare
from tuning import profiles

from podio import levers, session


def cases(rng):
    for p, chain in profiles(rng, 240):
        words = tuple(rng.choices(list(levers.COMPLAINTS), k=3))
        s = session.Session(p, chain, rng.getrandbits(32), (session.Heard(words),))
        for _ in range(rng.randrange(1, 21)):
            pos = session.replay(s)
            if pos.pair and rng.randrange(10):
                s = s.then(session.Answered(rng.choice(session.PICKS)))
            elif len(s.events) > 1 and rng.randrange(6) == 0:
                s = s.undone()
            else:
                available = [name for name, lever in levers.LEVERS.items() if not levers.unusable(lever, pos.chain)]
                s = s.then(session.Picked(rng.choice(available)))
        if rng.randrange(4) == 0:
            s = s.then(rng.choice([session.Answered("???"), session.Picked("bad"), session.Heard(words)]))
        about = {"media": "a\"🌳.wav", "n": 2, "something": [None, 5.0]}
        case = dict(source=session.to_json(s, about), undo=rng.randrange(5) == 0)
        try:
            if case["undo"]:
                s = s.undone()
            text = session.to_json(s, about)
            pos = session.replay(s)
            state = pos.state
            details = dataclasses.asdict(state)
            if isinstance(state, session.Choosing):
                details["suggested"] = list(state.suggested)
            yield case, dict(text=text, state=type(state).__name__.lower(), details=details, chain=pos.chain,
                pair=list(pos.pair) if pos.pair else None, answers=pos.answers, left=list(pos.left), notes=list(pos.notes),
                told=dataclasses.asdict(pos.told) if pos.told else None)
        except ValueError as exc:
            yield case, str(exc)


if __name__ == "__main__":
    compare("session", cases(random.Random(90210)))
