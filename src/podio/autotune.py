"""A chain for a take from its profile alone, with a reason for each change.

Nobody is asked anything and nothing is listened to, so the rules are crude
on purpose: each sets one stage from one or two measurements, and none knows
what another did. A take that measures like the reference voices keeps
nearly all of its chain, and that is a good result. What a rule cannot hear
is for a person to set by ear afterwards.

A rule switches a stage on or off only where the measurement decides it:
the denoiser, the gate, and the equalizer when it gets a band. Any other
stage that a person switched off stays off, with the settings it would have.

The profile is of the raw take, so what a rule says does not depend on the
chain it says it to: proposed again for its own chain, nothing changes.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .config import Spec
from .levels import Measured, resolve_db
from .profile import REFERENCE_ESS_DB, REFERENCE_TONE, Profile
from .stages import Stage, build_stage

#: A measure this far from the reference voices is taken for the take's
#: own, and is set right. Nearer than this it may be the voice: each of the
#: reference voices stayed within 2 dB of itself from one episode to the next.
TOLERANCE_DB = 3.0

#: The frequency the equalizer is set at for each band of the tone it can
#: mend, in Hz. The bands at these frequencies are the proposal's: it sets,
#: changes and removes them. A band at any other frequency is a person's, and
#: stays. Sibilance is not here: the de-esser has it.
EQ_CENTRES: dict[str, int] = {
    "boom": 110,
    "mud": 280,
    "box": 560,
    "presence": 3300,
    "air": 11000,
}
#: The Q of those bands, and the most one is moved. A band gets the gain
#: that is the opposite of how far it measures off. At this Q that puts it
#: back: a take with 8 dB added at 280 Hz measured 5.1 dB more mud, got
#: -6 dB, and then measured as the take without the 8 dB did. With 8 dB
#: taken off at 3300 Hz the presence came back by half.
EQ_WIDTH = 1.0
EQ_MOST_DB = 6.0
EQ_STEP_DB = 0.5

HIGHPASS_HZ = 80.0
#: Where the highpass goes for a voice with too much boom.
HIGHPASS_BOOMY_HZ = 100.0

#: Speech this far over the room needs no denoiser: the reference takes are
#: 43 to 47 dB over theirs.
CLEAR_DB = 40.0
#: The denoiser is asked for what the take is short of this, within the
#: limits below. A first guess, not set by ear.
DENOISED_DB = 46.0
REDUCTION_DB = (6.0, 18.0)
#: What a denoiser gets with it when it is switched on, here or by a person
#: who sets it by ear: no tracking of the noise, and a noise floor this far
#: over the measured one. As a stage has it by itself, with tracking and at
#: the floor, 18 dB asked took 4 dB off white and off pink noise 30 dB under
#: speech, and 1.7 dB off brown. With these it took 18, 14 and 7 dB, and the
#: median level of the voice stayed where it was. 12 dB over the floor took
#: 2 dB more off pink and brown, and cost soft speech: 6 to 8 % of the
#: windows of word ends and soft consonants lost more than 3 dB to it. At
#: 10 dB that is 3 to 5 %.
DENOISER_ON: dict[str, Any] = {"track_noise": False, "noise_floor_db": "floor+10"}

#: With the softest speech nearer the floor than this, no threshold is clear
#: of both: a gate would open on the room or close on a word.
GATE_MARGIN_DB = 12.0
#: The threshold is put this far under the softest speech. Half way from the
#: floor to it, as it was first, is too near the room for the gate to close
#: on: of ten minutes of five reference takes, the room of one was not
#: turned down at all, and that of another by 4.7 dB of the 15 asked. This
#: near the softest speech nearly all of the room is turned down in full.
#: And with the threshold at the softest speech itself, no take had more
#: than 0.53 % of its soft speech cut by more than 3 dB.
GATE_UNDER_SOFT_DB = 2.0
#: How far over the floor a threshold may be put, in whole dB.
GATE_OVER_FLOOR_DB = (6, 20)
#: How far the gate turns the room down. Not the -40 dB a gate has by
#: itself: a room that is turned down is not missed, one that is cut off is.
GATE_RANGE_DB = -15.0

#: The compressor starts this far over the level of the speech, so that it
#: works on the loud phrases and leaves the rest. The -18 dB of the rigs is
#: this for a voice at -21 dB; a voice at -28 dB is 10 dB under it.
COMPRESS_OVER_SPEECH_DB = 3.0
#: What a compressor takes for a threshold.
THRESHOLD_DB = (-60.0, 0.0)
#: The ratio for a spread under each limit, in dB: an even voice is pressed
#: less, an uneven one more. The whole reference takes have 5.4 to 7.1 dB,
#: and so keep the 3 of their rigs.
RATIOS = ((5.0, 2.5), (8.0, 3.0), (math.inf, 4.0))

#: The intensity of the de-esser for an "s" under each limit, in dB from
#: that of the reference voices: softer, like theirs, sharper. The steps are
#: small because the stage is steep. On one reference take the sharpest "s"
#: came down 0.4 dB at 0.4, 3 dB at 0.5, 6 dB at 0.6 and 12 dB at 0.8, and at
#: 0.2 not at all. With 8 dB added at 7 kHz, 0.6 left the "s" 5.5 dB under
#: that of the take without it, and 0.5 left it 1.6 dB under.
INTENSITIES = ((-TOLERANCE_DB, 0.2), (TOLERANCE_DB, 0.4), (math.inf, 0.5))


@dataclass(frozen=True)
class Advice:
    """One setting of a stage as a rule would have it, and why."""

    setting: str
    value: Any
    why: str


@dataclass(frozen=True)
class Proposal:
    """A chain, what was changed in it and why, and what no stage can mend.

    `reasons` has one line for each setting that changed, with the
    measurement it was set from. With none, the chain is as it was.
    """

    chain: list[Spec]
    reasons: list[str]
    warnings: list[str]


def _off(profile: Profile, band: str) -> float:
    """How far over the reference voices a band of the tone is."""
    return profile.tone[band] - REFERENCE_TONE[band]


def _far(off: float) -> str:
    return f"{abs(off):.1f} dB {'over' if off > 0 else 'under'} the reference voices"


def _within(value: float, limits: tuple[float, float]) -> float:
    least, most = limits
    return min(most, max(least, value))


def _highpass(profile: Profile, stage: Stage) -> list[Advice]:
    off = _off(profile, "boom")
    if off > TOLERANCE_DB:
        return [Advice("f", HIGHPASS_BOOMY_HZ, f"the boom is {_far(off)}")]
    return [Advice(
        "f", HIGHPASS_HZ, f"the boom is no more than {TOLERANCE_DB:g} dB over "
        f"the reference voices ({off:+.1f} dB)",
    )]


def _afftdn(profile: Profile, stage: Stage) -> list[Advice]:
    room, name = (
        (profile.floor_db, "noise floor") if profile.room_db is None
        else (profile.room_db, "room")
    )
    clear = profile.speech_db - room
    why = (
        f"the speech ({profile.speech_db:.1f} dB) is {clear:.1f} dB over the "
        f"{name} ({room:.1f} dB)"
    )
    if clear >= CLEAR_DB:
        return [Advice("enabled", False, why)]
    return [
        Advice("enabled", True, why),
        Advice(
            "reduction_db", _within(float(round(DENOISED_DB - clear)), REDUCTION_DB),
            f"{DENOISED_DB - clear:.1f} dB short of {DENOISED_DB:g} dB over the {name}",
        ),
        *(
            Advice(setting, value, "what a denoiser that is on takes the most noise off with")
            for setting, value in DENOISER_ON.items()
        ),
    ]


def _gate(profile: Profile, stage: Stage) -> list[Advice]:
    if profile.soft_db is None:
        return []
    margin = profile.soft_db - profile.floor_db
    why = (
        f"the softest speech ({profile.soft_db:.1f} dB) is {margin:.1f} dB over "
        f"the noise floor ({profile.floor_db:.1f} dB)"
    )
    if margin < GATE_MARGIN_DB:
        return [Advice("enabled", False, why)]
    over = int(_within(math.floor(margin - GATE_UNDER_SOFT_DB), GATE_OVER_FLOOR_DB))
    return [
        Advice("enabled", True, why),
        Advice(
            "threshold_db", f"floor+{over}",
            f"{GATE_UNDER_SOFT_DB:g} dB under the softest speech, in whole dB",
        ),
        Advice("range_db", GATE_RANGE_DB, "the room is turned down, not cut off"),
    ]


def _eq(profile: Profile, stage: Stage) -> list[Advice]:
    bands = [band.model_dump() for band in stage.bands]
    kept = [band for band in bands if band["f"] not in EQ_CENTRES.values()]
    far = {
        name: _off(profile, name) for name in EQ_CENTRES
        if abs(_off(profile, name)) > TOLERANCE_DB
    }
    own = [
        {
            "f": float(EQ_CENTRES[name]),
            "width": EQ_WIDTH,
            "gain_db": -_within(
                round(off / EQ_STEP_DB) * EQ_STEP_DB, (-EQ_MOST_DB, EQ_MOST_DB)
            ),
        }
        for name, off in far.items()
    ]
    why = ", ".join(f"the {name} is {_far(off)}" for name, off in far.items()) or (
        f"no band is more than {TOLERANCE_DB:g} dB from the reference voices"
    )
    advice = [Advice("bands", kept + own, why)]
    if own:
        advice.append(Advice("enabled", True, "it has a band to set"))
    return advice


def _compressor(profile: Profile, stage: Stage) -> list[Advice]:
    threshold = _within(
        float(round(profile.speech_db + COMPRESS_OVER_SPEECH_DB)), THRESHOLD_DB
    )
    advice = [Advice(
        "threshold_db", threshold,
        f"{COMPRESS_OVER_SPEECH_DB:g} dB over the speech ({profile.speech_db:.1f} dB)",
    )]
    if profile.spread_db is not None:
        ratio = next(ratio for under, ratio in RATIOS if profile.spread_db < under)
        advice.append(Advice(
            "ratio", ratio,
            f"the loud phrases are {profile.spread_db:.1f} dB over the quiet ones",
        ))
    return advice


def _deesser(profile: Profile, stage: Stage) -> list[Advice]:
    off = profile.ess_db - REFERENCE_ESS_DB
    intensity = next(intensity for under, intensity in INTENSITIES if off < under)
    return [Advice("intensity", intensity, f"the \"s\" is {_far(off)}")]


#: The rule of each stage a proposal sets. A stage that is not here is never
#: touched: `rnnoise` is for a person to reach for.
RULES: dict[str, Callable[[Profile, Stage], list[Advice]]] = {
    "highpass": _highpass,
    "afftdn": _afftdn,
    "gate": _gate,
    "eq": _eq,
    "compressor": _compressor,
    "deesser": _deesser,
}


def _plain(value: Any, measured: Measured) -> Any:
    """A setting as what it comes to, so that two ways to write one value
    are one value: "floor + 12" and "floor+12", bands in another order."""
    if isinstance(value, str):
        return resolve_db(value, measured)
    if isinstance(value, list):
        return sorted(sorted(band.items()) for band in value)
    return value


def _shown(value: Any) -> str:
    """A setting as a person reads it in a reason."""
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, list):
        return ", ".join(
            f"{band['f']:g} Hz {band['gain_db']:+g} dB" for band in value
        ) or "none"
    return f"{value:g}" if isinstance(value, float) else str(value)


def changes(before: list[Spec], after: list[Spec], measured: Measured) -> list[str]:
    """What `after` sets that `before` does not, one line for each setting.

    The two are chains of the same stages in the same order. A setting
    written another way with the same value is not a change.
    """
    def plain(value: Any) -> Any:
        try:
            return _plain(value, measured)
        except ValueError:
            # A string that is no level: the model of the neural denoiser.
            return value

    lines = []
    for was, now in zip(before, after, strict=True):
        old, new = build_stage(was).model_dump(), build_stage(now).model_dump()
        lines += [
            f"{now['name']} {setting} {_shown(old[setting])} -> {_shown(new[setting])}"
            for setting in new
            if plain(old[setting]) != plain(new[setting])
        ]
    return lines


def set_stages(chain: list[Spec], untouched: list[Spec]) -> frozenset[str]:
    """The stages of `chain` that somebody has set: those that are not as they
    are in `untouched`, the chain that no one has worked on."""
    plain = {spec["name"]: build_stage(spec) for spec in untouched}
    return frozenset(
        spec["name"] for spec in chain if build_stage(spec) != plain.get(spec["name"])
    )


def propose(
    profile: Profile, chain: list[Spec], keep: frozenset[str] = frozenset()
) -> Proposal:
    """The chain as the rules would have it for the take of `profile`.

    A stage in `keep` stays as it is: it may have been set by ear, and a
    measure that knows two other voices does not know better than an ear.

    Only the stages `chain` has are set, in the order it has them, and of
    those only the settings a rule speaks of. `chain` itself is left as it
    is. A clipped take is warned of and nothing is changed for it: no stage
    puts back a peak that was cut off.
    """
    measured = Measured(floor_db=profile.floor_db)
    proposed: list[Spec] = []
    reasons: list[str] = []
    for spec in chain:
        rule = None if spec["name"] in keep else RULES.get(spec["name"])
        stage = build_stage(spec)
        settings = stage.model_dump()
        changed = dict(spec)
        for advice in rule(profile, stage) if rule else []:
            now = settings[advice.setting]
            if _plain(now, measured) == _plain(advice.value, measured):
                continue
            changed[advice.setting] = advice.value
            reasons.append(
                f"{spec['name']} {advice.setting} {_shown(now)} -> "
                f"{_shown(advice.value)}: {advice.why}"
            )
        # A rule that asks for what its stage refuses is stopped here.
        build_stage(changed)
        proposed.append(changed)
    warnings = []
    if profile.clipped:
        warnings.append(
            f"the take is clipped: its true peak is {profile.true_peak_db:+.1f} "
            f"dBTP, and no stage puts back what was cut off"
        )
    return Proposal(proposed, reasons, warnings)
