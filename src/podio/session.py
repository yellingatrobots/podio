"""A session of setting a chain by ear: what was said, and where that leaves it.

A session is a list of events and nothing else: what the person hears, the
lever they turn to, each answer to a pair. Where the session stands is worked
out from the list each time: the chain so far, the pair to hear next, what is
left to do. So to undo is to drop the last event, a session that was stopped
goes on from its file, and a person at the keys and an agent that sends one
step at a time are in the same session.

One lever is set at a time, by halving. Of two values of it the person says
which is better, and the search goes on in that half of what is left. Two
values far apart are told apart by an ear that could not name either, and
each answer is to one thing only.
"""

import json
import random
from dataclasses import asdict, dataclass, replace
from typing import Any

from .config import Spec
from .levels import Measured
from .levers import LEVERS, SAME, Lever, suggest, unusable
from .profile import Profile

#: The form of a session as a file. Another number is another form.
VERSION = 1
#: After this many answers the session has no more to ask: an ear that has
#: compared this many pairs is tired, and hears what it expects.
MOST_ANSWERS = 12
#: A lever is searched for with this many pairs at most. Three bring it to an
#: eighth of where the search started.
MOST_PAIRS = 3

FIRST, SECOND, SAME_PICK = "first", "second", "same"
PICKS = (FIRST, SECOND, SAME_PICK)


@dataclass(frozen=True)
class Heard:
    """What the person hears in the take: words of levers.COMPLAINTS."""

    words: tuple[str, ...]


@dataclass(frozen=True)
class Picked:
    """The person turns to a lever."""

    lever: str


@dataclass(frozen=True)
class Answered:
    """Which of the pair the person liked better, by when it was heard."""

    pick: str


Event = Heard | Picked | Answered


@dataclass(frozen=True)
class Session:
    """What a session started from, and everything that was said in it."""

    #: The take as it measured, and the chain the session started with.
    profile: Profile
    chain: list[Spec]
    #: What decides which of each pair is heard first. Drawn once, so that a
    #: session read again from its file plays each pair as it did.
    seed: int
    events: tuple[Event, ...]

    def then(self, event: Event) -> "Session":
        return replace(self, events=(*self.events, event))

    def undone(self) -> "Session":
        """The session without its last event. What was heard is not one to
        undo: without it there is no session."""
        if len(self.events) < 2:
            raise ValueError("nothing to undo: no lever was picked yet")
        return replace(self, events=self.events[:-1])


@dataclass(frozen=True)
class Choosing:
    """No pair is open. `suggested` are the levers for what was heard that
    are not set yet, the next one first."""

    suggested: tuple[str, ...]


@dataclass(frozen=True)
class Comparing:
    """A pair of two values of a lever, in a search between `lo` and `hi`."""

    lever: str
    lo: float
    hi: float
    gentler: float
    stronger: float


@dataclass(frozen=True)
class Confirming:
    """The last pair of a lever: the value found against the one it had."""

    lever: str
    before: float
    after: float


@dataclass(frozen=True)
class Finished:
    """Nothing more is asked: every lever for what was heard is set, or the
    answers are used up. A lever can still be picked by hand."""


State = Choosing | Comparing | Confirming | Finished


@dataclass(frozen=True)
class Told:
    """What the last pair was, said once the answer to it is in: the value
    heard first, the one heard second, and the one the answer kept."""

    lever: str
    first: float
    second: float
    kept: float


@dataclass(frozen=True)
class Position:
    """Where a session stands."""

    state: State
    #: The chain so far: every lever that was set, at its value.
    chain: list[Spec]
    #: The chains of the pair, the one heard first first. None with no pair.
    #: Which of the two values each is, is not for the person before they
    #: answer, so the state does not say.
    pair: tuple[list[Spec], list[Spec]] | None
    answers: int
    #: The levers for what was heard that are not set yet, the next first.
    left: tuple[str, ...]
    #: What there is to say about what was heard that no lever says.
    notes: tuple[str, ...]
    #: Set when the last event was an answer.
    told: Told | None


@dataclass(frozen=True)
class _Search:
    """A lever being set: where it was, what is left of its range, and the
    pairs answered."""

    lever: Lever
    before: float
    lo: float
    hi: float
    pairs: int = 0
    #: The value the search came to, once it has: the last pair is then this
    #: against `before`.
    found: float | None = None

    def values(self) -> tuple[float, float]:
        """The two values to compare, the gentler first."""
        if self.found is not None:
            gentler = self.lever.gentler(self.before, self.found)
            return gentler, self.found if gentler == self.before else self.before
        quarter = (self.hi - self.lo) / 4
        one, other = self.lo + quarter, self.hi - quarter
        gentler = self.lever.gentler(one, other)
        return gentler, other if gentler == one else one


def _range(lever: Lever, now: float) -> tuple[float, float]:
    """Where a search starts: half the lever on each side of where it is."""
    half = (lever.high - lever.low) / 2
    now = min(lever.high, max(lever.low, now))
    return max(lever.low, now - half), min(lever.high, now + half)


def _first(session: Session, index: int, values: tuple[float, float]) -> float:
    """Which of a pair is heard first: by chance, and the same each time the
    pair that event `index` answers is read."""
    return random.Random(f"{session.seed}/{index}").choice(values)


def replay(session: Session) -> Position:
    """Where `session` stands, from its events alone.

    Raises ValueError, in one line, for an event that does not follow from
    those before it: an answer with no pair, a lever that is not one.
    """
    if not session.events or not isinstance(session.events[0], Heard):
        raise ValueError("a session starts with what is heard")
    heard = session.events[0].words
    measured = Measured(floor_db=session.profile.floor_db)
    chain = session.chain
    search: _Search | None = None
    done: list[str] = []
    answers = 0
    told: Told | None = None

    for index, event in enumerate(session.events[1:], start=1):
        told = None
        if isinstance(event, Heard):
            raise ValueError("what is heard is said once, at the start")
        if isinstance(event, Picked):
            search = _picked(event.lever, chain, measured)
            continue
        if event.pick not in PICKS:
            raise ValueError(
                f"an answer is one of {', '.join(PICKS)}, not {event.pick!r}"
            )
        if search is None:
            raise ValueError("there is no pair to answer: pick a lever first")
        answers += 1
        gentler, stronger = search.values()
        first = _first(session, index, (gentler, stronger))
        second = stronger if first == gentler else gentler
        kept = {FIRST: first, SECOND: second, SAME_PICK: gentler}[event.pick]
        lever = search.lever
        told = Told(lever.name, first, second, kept)
        if search.found is None:
            search = _narrowed(search, kept)
            if search.found is not None and abs(search.found - search.before) < SAME:
                # The search came back to where the lever was: nothing to
                # set, and no pair of one value against itself.
                done.append(lever.name)
                search = None
            continue
        if abs(kept - search.before) >= SAME:
            chain = lever.write(chain, kept)
        done.append(lever.name)
        search = None

    suggested, notes = suggest(heard, session.profile, chain)
    left = tuple(name for name in suggested if name not in done)
    index = len(session.events)
    if search is None:
        state: State = (
            Choosing(left) if left and answers < MOST_ANSWERS else Finished()
        )
        return Position(state, chain, None, answers, left, tuple(notes), told)
    gentler, stronger = search.values()
    first = _first(session, index, (gentler, stronger))
    second = stronger if first == gentler else gentler
    lever = search.lever
    pair = (lever.write(chain, first), lever.write(chain, second))
    if search.found is None:
        state = Comparing(lever.name, search.lo, search.hi, gentler, stronger)
    else:
        state = Confirming(lever.name, search.before, search.found)
    return Position(state, chain, pair, answers, left, tuple(notes), told)


def state(session: Session) -> State:
    """The state of `session`: what it waits for."""
    return replay(session).state


def _picked(name: str, chain: list[Spec], measured: Measured) -> _Search:
    if name not in LEVERS:
        raise ValueError(f"no lever {name!r}; the levers are: {', '.join(LEVERS)}")
    lever = LEVERS[name]
    why = unusable(lever, chain)
    if why:
        raise ValueError(why)
    before = lever.read(chain, measured)
    return _Search(lever, before, *_range(lever, before))


def _narrowed(search: _Search, kept: float) -> _Search:
    """The search after one answer: the half that holds the value kept."""
    middle = (search.lo + search.hi) / 2
    lo, hi = (search.lo, middle) if kept < middle else (middle, search.hi)
    pairs = search.pairs + 1
    found = None
    if hi - lo <= search.lever.resolution + SAME or pairs == MOST_PAIRS:
        found = search.lever.snapped((lo + hi) / 2)
    return replace(search, lo=lo, hi=hi, pairs=pairs, found=found)


def to_json(session: Session, about: dict[str, Any]) -> str:
    """`session` as the text of its file. `about` is what whoever keeps the
    file needs to know it again: it is kept as it is."""
    return json.dumps({
        "version": VERSION,
        "about": about,
        "profile": asdict(session.profile),
        "chain": session.chain,
        "seed": session.seed,
        "events": [_event_json(event) for event in session.events],
    }, indent=2) + "\n"


def from_json(text: str) -> tuple[Session, dict[str, Any]]:
    """The session of a file, and what was kept with it.

    Raises ValueError for a file that is not a session of this form.
    """
    try:
        stored = json.loads(text)
        if stored["version"] != VERSION:
            raise ValueError(
                f"it is of form {stored['version']}, and this podio reads form "
                f"{VERSION}"
            )
        profile = dict(stored["profile"])
        profile["excerpts"] = {
            purpose: tuple(excerpt) for purpose, excerpt in profile["excerpts"].items()
        }
        session = Session(
            profile=Profile(**profile),
            chain=stored["chain"],
            seed=stored["seed"],
            events=tuple(_event(event) for event in stored["events"]),
        )
        return session, stored["about"]
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        raise ValueError(f"not a session of podio tune ({error!r})") from None


def _event_json(event: Event) -> dict[str, Any]:
    if isinstance(event, Heard):
        return {"heard": list(event.words)}
    if isinstance(event, Picked):
        return {"lever": event.lever}
    return {"answer": event.pick}


#: The key of each event in the file, and what makes the event of its value.
_EVENTS = {
    "heard": lambda words: Heard(tuple(words)),
    "lever": Picked,
    "answer": Answered,
}


def _event(stored: dict[str, Any]) -> Event:
    (key, value), = stored.items()
    return _EVENTS[key](value)
