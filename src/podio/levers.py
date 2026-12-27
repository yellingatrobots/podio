"""The levers a chain is set with by ear, and the words for what is heard.

A stage has many settings, and most are right as its rig has them. A lever
is the one setting of a stage, or the one band of the equalizer, that a
person can judge with their ears: more of it or less. Each has a place where
it does nothing, its rest, and there it switches its stage or its band off
where that leaves the sound alone.

A person does not hear a setting. They hear a muddy voice, a sharp "s", a
room that comes and goes. `COMPLAINTS` gives for each such word the levers
that mend it, the first one first.

Both are tables. A new lever or a new word is a line in one of them.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .autotune import CLEAR_DB, DENOISER_ON, EQ_CENTRES, EQ_STEP_DB, EQ_WIDTH
from .config import Spec
from .levels import Measured, resolve_db
from .profile import (
    PURPOSES,
    REFERENCE_ESS_DB,
    REFERENCE_SPREAD_DB,
    REFERENCE_TONE,
    Profile,
)
from .stages import build_stage

#: The frequency of the band a nasal voice is mended at, in Hz. It is in the
#: band every other is weighed against, so no measure says a voice is nasal:
#: only a person does.
NASAL_HZ = 1200
#: Two values of a lever nearer than this are one value.
SAME = 1e-6


@dataclass(frozen=True)
class Lever:
    """One thing about the sound that a person turns up or down by ear.

    A value is in the unit of the setting. `get` reads it from the settings
    of the lever's stage, every one of them there, and `put` gives the
    settings to change for a value.
    """

    name: str
    #: What it does, and what is heard when it is too strong: the words a
    #: person is told while they compare.
    purpose: str
    harm: str
    #: The stage it is a setting of.
    stage: str
    unit: str
    #: The two ends of it: where it does least and where it does most, but
    #: for a lever that goes both ways from its rest.
    gentle: float
    strong: float
    #: Where it does nothing. Of two values, the one nearer to it is the
    #: gentler.
    rest: float
    #: How near a search for its value gets: the search stops when what is
    #: left of it is this wide, and the value is the middle of that.
    resolution: float
    #: What a value is written in whole numbers of, from `rest`: no finer
    #: than a person would write it by hand. Half the resolution at most, so
    #: that a value on a step is still as near as the search got.
    step: float
    #: Which excerpt of the take it is judged on: one of profile.PURPOSES.
    excerpt: str
    get: Callable[[Spec, Measured], float]
    put: Callable[[Spec, float], Spec]
    #: Whether `put` switches the stage on. A lever that does not is of no
    #: use while its stage is off: both of a pair would sound the same.
    switches: bool
    #: How far the take is off in the way this lever mends, in dB, from its
    #: profile: over 0 is off. None when no measure says.
    off: Callable[[Profile], float | None]

    @property
    def low(self) -> float:
        return min(self.gentle, self.strong)

    @property
    def high(self) -> float:
        return max(self.gentle, self.strong)

    def read(self, chain: list[Spec], measured: Measured) -> float:
        """The value the lever has in `chain`."""
        spec = next(spec for spec in chain if spec["name"] == self.stage)
        return self.get(build_stage(spec).model_dump(), measured)

    def write(self, chain: list[Spec], value: float) -> list[Spec]:
        """`chain` with the lever at `value`. `chain` itself is left as it is."""
        changed = [
            {**spec, **self.put(build_stage(spec).model_dump(), value)}
            if spec["name"] == self.stage else dict(spec)
            for spec in chain
        ]
        for spec in changed:
            build_stage(spec)
        return changed

    def gentler(self, one: float, other: float) -> float:
        """The one of two values that does less."""
        return min(one, other, key=lambda value: abs(value - self.rest))

    def snapped(self, value: float) -> float:
        """`value` on the nearest step of the lever, inside its ends."""
        steps = round((value - self.rest) / self.step)
        return min(self.high, max(self.low, round(self.rest + steps * self.step, 6)))

    def shown(self, value: float) -> str:
        """A value as a person reads it."""
        return f"{value:g} {self.unit}".strip()


def _none(profile: Profile) -> float | None:
    return None


def _over(band: str) -> Callable[[Profile], float]:
    """How far a band of the tone is over the reference voices."""
    return lambda profile: profile.tone[band] - REFERENCE_TONE[band]


def _under(band: str) -> Callable[[Profile], float]:
    return lambda profile: REFERENCE_TONE[band] - profile.tone[band]


def _unclear(profile: Profile) -> float:
    """How far the speech is short of clear of the room."""
    room = profile.floor_db if profile.room_db is None else profile.room_db
    return CLEAR_DB - (profile.speech_db - room)


def _uneven(profile: Profile) -> float | None:
    if profile.spread_db is None:
        return None
    return profile.spread_db - REFERENCE_SPREAD_DB


def _switched(setting: str, rest: float, on: Spec | None = None) -> dict[str, Any]:
    """A lever that is one setting of a stage, and at `rest` the stage off.

    `on` is what the stage gets with it when the lever switches it on.
    """
    def get(settings: Spec, measured: Measured) -> float:
        return float(settings[setting]) if settings["enabled"] else rest

    def put(settings: Spec, value: float) -> Spec:
        if abs(value - rest) < SAME:
            return {"enabled": False}
        first = {} if settings["enabled"] else (on or {})
        return {"enabled": True, **first, setting: value}

    return {"get": get, "put": put, "switches": True}


def _plain(setting: str) -> dict[str, Any]:
    """A lever that is one setting of a stage, and leaves the stage on or off."""
    return {
        "get": lambda settings, measured: float(settings[setting]),
        "put": lambda settings, value: {setting: value},
        "switches": False,
    }


def _over_floor() -> dict[str, Any]:
    """The threshold of the gate, as how far it is over the noise floor.

    Written back as an auto value, so that it follows the floor of the take.
    """
    def get(settings: Spec, measured: Measured) -> float:
        return resolve_db(settings["threshold_db"], measured) - measured.floor_db

    return {
        "get": get,
        "put": lambda settings, value: {"threshold_db": f"floor+{value:g}"},
        "switches": False,
    }


def _band(hertz: int) -> dict[str, Any]:
    """A lever that is the gain of the one band of the equalizer at `hertz`.

    At 0 dB the band is not there, and an equalizer with no band is off. A
    band of an equalizer that is off is not heard, so it reads as 0 dB.
    """
    def get(settings: Spec, measured: Measured) -> float:
        if not settings["enabled"]:
            return 0.0
        return next(
            (band["gain_db"] for band in settings["bands"] if band["f"] == hertz), 0.0
        )

    def put(settings: Spec, value: float) -> Spec:
        others = [band for band in settings["bands"] if band["f"] != hertz]
        if abs(value) < SAME:
            return {"bands": others} if others else {"bands": [], "enabled": False}
        width = next(
            (band["width"] for band in settings["bands"] if band["f"] == hertz),
            EQ_WIDTH,
        )
        band = {"f": float(hertz), "width": width, "gain_db": value}
        return {"enabled": True, "bands": [*others, band]}

    return {"get": get, "put": put, "switches": True, "stage": "eq", "unit": "dB"}


def _cut(name: str, hertz: int, purpose: str, harm: str, off) -> Lever:
    """A lever that takes some of one band off."""
    return Lever(
        name=name, purpose=purpose, harm=harm, gentle=0.0, strong=-8.0, rest=0.0,
        resolution=1.0, step=EQ_STEP_DB, excerpt="typical", off=off, **_band(hertz),
    )


#: Every lever, by its name. A search starts over half of a lever at least
#: and all of it at most, and three pairs bring it to an eighth of that: so
#: no resolution is under an eighth of its lever.
LEVERS: dict[str, Lever] = {
    lever.name: lever for lever in (
        Lever(
            name="gate_depth",
            purpose="how far the room is turned down between the words",
            harm="the room comes and goes with the voice, and that is heard "
                 "more than a steady room",
            stage="gate", unit="dB", gentle=0.0, strong=-30.0, rest=0.0,
            resolution=4.0, step=1.0, excerpt="room", off=_none,
            **_switched("range_db", 0.0),
        ),
        Lever(
            name="gate_threshold",
            purpose="how loud a sound must be for the gate to let it through, "
                    "over the noise floor",
            harm="soft words and the ends of words are cut off",
            stage="gate", unit="dB over the noise floor", gentle=6.0, strong=30.0,
            rest=6.0, resolution=3.0, step=1.0, excerpt="room", off=_none,
            **_over_floor(),
        ),
        Lever(
            name="denoise",
            purpose="how much of a steady noise is taken off: a fan, a hiss",
            harm="the voice sounds as if under water, and soft consonants go",
            stage="afftdn", unit="dB", gentle=0.0, strong=24.0, rest=0.0,
            resolution=3.0, step=1.0, excerpt="room", off=_unclear,
            **_switched("reduction_db", 0.0, DENOISER_ON),
        ),
        Lever(
            name="lowcut",
            purpose="the frequency under which the rumble is cut off",
            harm="the voice is thin, with no chest in it",
            stage="highpass", unit="Hz", gentle=60.0, strong=140.0, rest=60.0,
            resolution=10.0, step=5.0, excerpt="typical", off=_over("boom"),
            **_plain("f"),
        ),
        _cut(
            "boom", EQ_CENTRES["boom"],
            "less of the boom of a voice close to the microphone",
            "the voice is small and has no weight", _over("boom"),
        ),
        _cut(
            "mud", EQ_CENTRES["mud"],
            "less of the thick low part that makes words hard to follow",
            "the voice is hollow and thin", _over("mud"),
        ),
        _cut(
            "box", EQ_CENTRES["box"],
            "less of the sound of a voice in a cardboard box",
            "the voice is scooped out and far away", _over("box"),
        ),
        _cut(
            "nasal", NASAL_HZ,
            "less of the honk of a voice that speaks through the nose",
            "the voice is dull and the vowels are not clear", _none,
        ),
        Lever(
            name="presence",
            purpose="more of what makes the words clear and near",
            harm="the voice is hard, and tires the ear",
            gentle=0.0, strong=6.0, rest=0.0, resolution=1.0, step=EQ_STEP_DB,
            excerpt="typical", off=_under("presence"),
            **_band(EQ_CENTRES["presence"]),
        ),
        Lever(
            name="air",
            purpose="more or less of the highest part: the breath of a voice, "
                    "and the hiss of a microphone",
            harm="turned up, hiss and a sharp \"s\"; turned down, a voice "
                 "under a blanket",
            gentle=-8.0, strong=4.0, rest=0.0, resolution=2.0, step=EQ_STEP_DB,
            excerpt="typical", off=lambda profile: abs(_over("air")(profile)),
            **_band(EQ_CENTRES["air"]),
        ),
        Lever(
            name="compression",
            purpose="how much the loud phrases are brought down to the quiet "
                    "ones: the ratio of the compressor",
            harm="the voice is flat, and the room and the breaths come up "
                 "between the words",
            stage="compressor", unit=": 1", gentle=1.0, strong=6.0, rest=1.0,
            resolution=1.0, step=0.5, excerpt="loudest", off=_uneven,
            **_switched("ratio", 1.0),
        ),
        Lever(
            name="deess",
            purpose="how hard a sharp \"s\" is held back",
            harm="an \"s\" turns to a lisp",
            stage="deesser", unit="", gentle=0.0, strong=1.0, rest=0.0,
            resolution=0.125, step=0.05, excerpt="ess", off=lambda profile: (
                profile.ess_db - REFERENCE_ESS_DB
            ), **_switched("intensity", 0.0),
        ),
    )
}
assert all(lever.excerpt in PURPOSES for lever in LEVERS.values())


@dataclass(frozen=True)
class Complaint:
    """One thing a person says of a take, and the levers that mend it."""

    #: What it sounds like, for a person who does not know the word.
    heard: str
    #: The levers to set, the first one first.
    levers: tuple[str, ...] = ()
    #: What to do, when no lever mends it.
    instead: str = ""


#: What is said when nothing is wrong that a person can name: the levers
#: are then those whose measure is furthest off.
NOTHING = "nothing"
#: How many levers a take is looked at with when the measures choose them.
MOST_MEASURED = 3

#: What a person hears, by the word for it.
COMPLAINTS: dict[str, Complaint] = {
    "muddy": Complaint("thick and woolly, the words hard to follow", ("mud", "box")),
    "boxy": Complaint("as if spoken into a cardboard box", ("box",)),
    "nasal": Complaint("honking, as if spoken through the nose", ("nasal",)),
    "dull": Complaint("far away, under a blanket", ("presence", "air")),
    "hissy": Complaint("a steady hiss behind the voice", ("denoise", "air")),
    "harsh_s": Complaint("each \"s\" is sharp and whistles", ("deess",)),
    "boomy": Complaint("too much bass, the voice booms", ("lowcut", "boom")),
    "uneven": Complaint(
        "some phrases are much louder than others", ("compression",)
    ),
    "choppy": Complaint(
        "words or their ends are cut off", ("gate_threshold", "gate_depth")
    ),
    "noisy_pauses": Complaint(
        "the room is heard between the words", ("gate_depth", "gate_threshold")
    ),
    "echoey": Complaint(
        "the room is heard around the voice", instead=(
            "no stage takes the echo of a room off a voice: record nearer to "
            "the microphone, or in a room with more soft things in it"
        ),
    ),
    NOTHING: Complaint("nothing is wrong that you have a word for"),
}
assert all(
    name in LEVERS for complaint in COMPLAINTS.values() for name in complaint.levers
)


def unusable(lever: Lever, chain: list[Spec]) -> str | None:
    """Why `lever` cannot be set in `chain`, or None when it can."""
    spec = next((spec for spec in chain if spec["name"] == lever.stage), None)
    if spec is None:
        return f"the chain has no {lever.stage} stage"
    if lever.switches or build_stage(spec).enabled:
        return None
    first = next(
        (other.name for other in LEVERS.values()
         if other.stage == lever.stage and other.switches),
        None,
    )
    how = f"set {first} first" if first else "switch it on in audio.toml first"
    return f"the {lever.stage} is off, and {lever.name} does not switch it on: {how}"


def _furthest(profile: Profile) -> list[str]:
    """The levers whose measure is furthest off, the furthest first."""
    off = {
        name: far for name, lever in LEVERS.items()
        if (far := lever.off(profile)) is not None and far > 0
    }
    return sorted(off, key=off.get, reverse=True)[:MOST_MEASURED]


def suggest(
    words: tuple[str, ...], profile: Profile, chain: list[Spec]
) -> tuple[list[str], list[str]]:
    """The levers to set for what is heard, in order, and what else to say.

    Each lever is there once. One that cannot be set in `chain` is left out,
    and why is in what else is said.

    Raises ValueError for a word that is not in COMPLAINTS.
    """
    names: list[str] = []
    notes: list[str] = []
    for word in words:
        if word not in COMPLAINTS:
            raise ValueError(
                f"no word {word!r} for what is heard; the words are: "
                f"{', '.join(COMPLAINTS)}"
            )
        complaint = COMPLAINTS[word]
        if complaint.instead:
            notes.append(f"{word}: {complaint.instead}")
        found = _furthest(profile) if word == NOTHING else complaint.levers
        if word == NOTHING and not found:
            notes.append(
                f"{word}: no measure of the take is off the reference voices in "
                f"a way a lever mends"
            )
        for name in found:
            why = unusable(LEVERS[name], chain)
            if why:
                notes.append(f"{name}: {why}")
            elif name not in names:
                names.append(name)
    return names, notes
