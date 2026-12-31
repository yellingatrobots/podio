"""The chain proposed for a take, from takes made to measure as the reference
voices and then put off them in known ways. Measured by the real ffmpeg."""

import math
import re
import shutil
import subprocess
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

from blood.judge.probes import RIGS, propose
from blood.judge.probes import profile as measure

MID = "mid"
REFERENCE_ESS_DB = -10.7
REFERENCE_TONE = dict(boom=-4.2, mud=1.6, box=3.7, presence=-5.0, sibilance=-15.8, air=-23.3)


def replace(profile, **changes):
    return SimpleNamespace(**(vars(profile) | changes))


pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH"
)

#: The chain of the shipped rig `default`: what a new take starts from.
CHAIN = tomllib.loads(
    (RIGS / "default.toml").read_text()
)["stage"]

#: The made voice: one tone in each band of the tone.
TONES = {
    "boom": 110, "mud": 280, "box": 560, MID: 1260,
    "presence": 3300, "sibilance": 7000, "air": 11000,
}
#: A phrase starts every three seconds, and every second one can be louder.
EVERY = 3
#: The room is a tone far over every band of the tone, so that a loud room
#: is not read as air. It, the "s" and the soft sound have a whole number of
#: waves in a window of 10 ms: each window has the level they were made at.
ROOM_HZ = 22000
ESS_HZ = 7000
SOFT_HZ = 300


def peak(level_db: float) -> float:
    """The peak of a sine at this level."""
    return 10 ** (level_db / 20) * math.sqrt(2)


def made(
    path: Path,
    trim: dict[str, float],
    *,
    seconds: float = 6,
    speech_db: float = -21.0,
    room_db: float = -64.0,
    soft_db: float | None = -49.0,
    tone: dict[str, float] | None = None,
    ess: float = 0.0,
    uneven: float = 0.0,
    phrase: float = 1.8,
) -> Path:
    """A 16-bit take of phrases in a room, which measures as it is asked to.

    The voice has the tone of the reference voices, moved by `tone` dB in
    the bands it names. After each phrase comes an "s", `ess` dB sharper
    than theirs. Before each comes a soft sound that brings the room to
    `soft_db`. Every second phrase is `uneven` dB louder. `trim` is what
    `trims` measured.
    """
    over_mid = {
        band: REFERENCE_TONE.get(band, 0.0) + trim.get(band, 0.0)
        + (tone or {}).get(band, 0.0)
        for band in TONES
    }
    voice_db = 10 * math.log10(sum(10 ** (level / 10) for level in over_mid.values()))
    mean_db = 10 * math.log10((1 + 10 ** (uneven / 10)) / 2)
    mid_db = speech_db - voice_db - mean_db
    voice = "+".join(
        f"{peak(mid_db + over_mid[band]):.7f}*sin(2*PI*{hertz}*t)"
        for band, hertz in TONES.items()
    )
    spoken = f"lt(mod(t,{EVERY}),{phrase})"
    louder = f"(1+{10 ** (uneven / 20) - 1:.5f}*gte(mod(t,{2 * EVERY}),{EVERY}))"
    ess_db = speech_db + REFERENCE_ESS_DB + trim.get("ess", 0.0) + ess
    after = f"gte(mod(t,{EVERY}),{phrase})*lt(mod(t,{EVERY}),{phrase + 0.1})"
    parts = [
        f"{spoken}*{louder}*({voice})",
        f"{peak(ess_db):.7f}*{after}*sin(2*PI*{ESS_HZ}*t)",
        f"{peak(room_db):.7f}*sin(2*PI*{ROOM_HZ}*t)",
    ]
    if soft_db is not None:
        beside_room_db = 10 * math.log10(10 ** (soft_db / 10) - 10 ** (room_db / 10))
        parts.append(
            f"{peak(beside_room_db):.7f}*gte(mod(t,{EVERY}),{EVERY - 0.1})"
            f"*sin(2*PI*{SOFT_HZ}*t)"
        )
    # Two phrases are made, and played over and over for as long as the take
    # is: aevalsrc works every sample out, half a minute of it in a second.
    once = path.with_name(f"once_{path.name}")
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
            # Quoted: the expression has commas, and lavfi reads a bare one as
            # the end of the filter.
            "-i", f"aevalsrc='{'+'.join(parts)}':s=48000:d={2 * EVERY}",
            "-c:a", "pcm_s16le", str(once),
        ],
        check=True,
    )
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-stream_loop", "-1", "-i", str(once), "-t", str(seconds),
            "-c:a", "copy", str(path),
        ],
        check=True,
    )
    return path


@pytest.fixture(scope="module")
def takes(tmp_path_factory):
    return tmp_path_factory.mktemp("takes")


def fitted(directory: Path, trim: dict[str, float], **how) -> dict[str, float]:
    """`trim`, put right twice by what a short take made with it measures.

    A tone does not measure as it is made: the filters of its band take a
    little off it, and each band holds a little of the tones beside it. So
    what is missing is added and the take made again. Twice is enough: the
    bands lean on each other only a little.
    """
    tone = how.get("tone", {})
    for _ in range(2):
        measured = measure(made(directory / "trial.wav", trim, **how))
        trim = {
            **{
                band: trim.get(band, 0.0) + REFERENCE_TONE[band] + tone.get(band, 0.0)
                - measured.tone[band]
                for band in REFERENCE_TONE
            },
            "ess": trim.get("ess", 0.0) + REFERENCE_ESS_DB + how.get("ess", 0.0)
            - measured.ess_db,
        }
    return trim


@pytest.fixture(scope="module")
def trims(takes):
    """What to add to each tone, and to the "s", for the made voice to
    measure as the reference voices."""
    return fitted(takes, {})


@pytest.fixture(scope="module")
def reference(takes, trims):
    """The profile of a take like those of the reference voices: speech at
    -21 dB, 43 dB over its room, phrases 6.5 dB apart."""
    return measure(made(takes / "reference.wav", trims, seconds=30, uneven=6.5))


@pytest.fixture(scope="module")
def off(takes, trims):
    """The profile of a take that is off in every way a rule looks at: a
    quiet voice in a loud room, boomy, muddy, with little presence, a sharp
    "s", and phrases 10 dB apart."""
    how = {
        "speech_db": -28.0, "room_db": -58.0, "soft_db": -47.0,
        "tone": {"boom": 9.0, "mud": 5.0, "presence": -4.0, "air": 2.0},
        "ess": 5.0, "uneven": 10.0,
    }
    return measure(made(
        takes / "off.wav", fitted(takes, trims, **how), seconds=30, **how
    ))


@pytest.fixture(scope="module")
def gentle(takes, trims):
    """The profile of a take that is off the other way: a soft "s", even
    phrases, and a room 14 dB under the speech."""
    return measure(made(
        takes / "gentle.wav", trims, seconds=30,
        room_db=-35.0, soft_db=None, ess=-5.0, uneven=2.0,
    ))


def stage(chain: list[dict], name: str) -> dict:
    return next(spec for spec in chain if spec["name"] == name)


def with_stage(name: str, **settings) -> list[dict]:
    """CHAIN with some settings of one stage changed."""
    return [
        {**spec, **settings} if spec["name"] == name else dict(spec)
        for spec in CHAIN
    ]


def test_a_take_like_the_reference_voices_gets_a_gate_and_nothing_else(reference):
    proposal = propose(reference, CHAIN)

    assert [spec for spec in proposal.chain if spec["name"] != "gate"] == [
        spec for spec in CHAIN if spec["name"] != "gate"
    ]
    assert all(reason.startswith("gate ") for reason in proposal.reasons)
    assert proposal.warnings == []


def test_the_gate_opens_2_dB_under_the_softest_speech_in_whole_dB(reference):
    """The softest speech is 15.5 dB over the floor: 13.5 dB over it is 2 dB
    under the softest speech, and 13 is that in whole dB."""
    soft = replace(reference, soft_db=-48.5)

    proposal = propose(soft, CHAIN)

    gate = stage(proposal.chain, "gate")
    assert (gate["enabled"], gate["threshold_db"], gate["range_db"]) == (
        True, "floor+13", -15.0
    )
    assert proposal.reasons[0] == (
        "gate enabled off -> on: the softest speech (-48.5 dB) is 15.5 dB over "
        "the noise floor (-64.0 dB)"
    )
    assert proposal.reasons[1] == (
        "gate threshold_db floor+12 -> floor+13: 2 dB under the softest speech, "
        "in whole dB"
    )
    assert proposal.reasons[2].startswith("gate range_db -40 -> -15: ")


def test_a_gate_is_switched_off_when_the_softest_speech_is_too_near_the_floor(off):
    """11 dB over it: no threshold is clear of both."""
    proposal = propose(off, with_stage("gate", enabled=True))

    gate = stage(proposal.chain, "gate")
    assert gate["enabled"] is False
    assert gate["threshold_db"] == "floor+12"
    (reason,) = (r for r in proposal.reasons if r.startswith("gate"))
    assert reason == (
        "gate enabled on -> off: the softest speech (-47.0 dB) is 11.0 dB over "
        "the noise floor (-58.0 dB)"
    )


def test_the_threshold_is_never_more_than_20_dB_over_the_floor(reference):
    """The softest speech is 44 dB over a very quiet room."""
    quiet = replace(reference, floor_db=-84.0, room_db=-84.0, soft_db=-40.0)

    assert stage(propose(quiet, CHAIN).chain, "gate")["threshold_db"] == "floor+20"


def test_a_quiet_room_gets_no_denoiser(reference):
    """The speech is 43 dB over the room."""
    proposal = propose(reference, with_stage("afftdn", enabled=True))

    assert stage(proposal.chain, "afftdn")["enabled"] is False
    assert (
        "afftdn enabled on -> off: the speech (-21.0 dB) is 43.0 dB over the "
        "room (-64.0 dB)"
    ) in proposal.reasons


def test_a_loud_room_gets_the_denoiser_by_how_loud_it_is(off):
    """The speech is 30 dB over the room: 16 dB short of 46."""
    afftdn = stage(propose(off, CHAIN).chain, "afftdn")

    assert (afftdn["enabled"], afftdn["reduction_db"]) == (True, 16.0)


def test_a_denoiser_that_is_switched_on_does_not_track_and_is_told_a_higher_floor(
    off, reference
):
    """As a stage has them by itself, it takes little of the noise off."""
    afftdn = stage(propose(off, CHAIN).chain, "afftdn")

    assert (afftdn["track_noise"], afftdn["noise_floor_db"]) == (False, "floor+10")
    # One that stays off keeps what its rig gave it.
    assert stage(propose(reference, CHAIN).chain, "afftdn") == stage(CHAIN, "afftdn")


def test_the_denoiser_is_never_asked_for_more_than_18_dB(gentle):
    """The speech is 14 dB over the room."""
    afftdn = stage(propose(gentle, CHAIN).chain, "afftdn")

    assert (afftdn["enabled"], afftdn["reduction_db"]) == (True, 18.0)


def test_with_no_pause_to_read_the_room_in_the_noise_floor_stands_in(off):
    """As in a take whose pauses are all too short, or cut to silence."""
    busy = replace(off, room_db=None)

    proposal = propose(busy, CHAIN)

    assert stage(proposal.chain, "afftdn")["reduction_db"] == 16.0
    assert any(
        re.fullmatch(
            r"afftdn enabled off -> on: the speech \(-28\.0 dB\) is 30\.\d dB "
            r"over the noise floor \(-58\.\d dB\)", reason,
        )
        for reason in proposal.reasons
    )


def test_a_band_that_is_off_gets_the_opposite_gain_and_the_others_none(off):
    """Boom 9 dB over, and no band is moved more than 6. Mud 5 dB over,
    presence 4 dB under. Air 2 dB over, which is within what a voice does."""
    eq = stage(propose(off, CHAIN).chain, "eq")

    assert eq["enabled"] is True
    assert eq["bands"] == [
        {"f": 110.0, "width": 1.0, "gain_db": -6.0},
        {"f": 280.0, "width": 1.0, "gain_db": -5.0},
        {"f": 3300.0, "width": 1.0, "gain_db": 4.0},
    ]


def test_a_band_a_person_set_at_another_frequency_stays(off):
    own = {"f": 1200.0, "width": 2.0, "gain_db": -3.0}

    eq = stage(propose(off, with_stage("eq", bands=[own])).chain, "eq")

    assert eq["bands"][0] == own
    assert [band["f"] for band in eq["bands"]] == [1200.0, 110.0, 280.0, 3300.0]


def test_a_band_of_an_earlier_proposal_goes_when_the_take_does_not_need_it(reference):
    earlier = with_stage("eq", enabled=True, bands=[
        {"f": 280.0, "width": 1.0, "gain_db": -4.0},
        {"f": 1200.0, "width": 2.0, "gain_db": -3.0},
    ])

    proposal = propose(reference, earlier)

    assert stage(proposal.chain, "eq")["bands"] == [
        {"f": 1200.0, "width": 2.0, "gain_db": -3.0}
    ]
    assert (
        "eq bands 280 Hz -4 dB, 1200 Hz -3 dB -> 1200 Hz -3 dB: no band is more "
        "than 3 dB from the reference voices"
    ) in proposal.reasons


def test_a_boomy_voice_has_its_highpass_at_100_hz(off, reference):
    assert stage(propose(off, CHAIN).chain, "highpass")["f"] == 100.0
    assert stage(propose(reference, with_stage("highpass", f=120.0)).chain,
                 "highpass")["f"] == 80.0


def test_the_compressor_starts_3_dB_over_the_speech(off, reference):
    assert stage(propose(off, CHAIN).chain, "compressor")["threshold_db"] == -25.0
    assert stage(propose(reference, CHAIN).chain, "compressor")["threshold_db"] == -18.0


def test_the_ratio_follows_how_far_the_phrases_are_apart(off, reference, gentle):
    """10 dB, 6.5 dB and 2 dB."""
    def ratio(profile):
        return stage(propose(profile, with_stage("compressor", ratio=5.0)).chain,
                     "compressor")["ratio"]

    assert (ratio(off), ratio(reference), ratio(gentle)) == (4.0, 3.0, 2.5)


def test_a_take_too_short_to_say_how_even_it_is_keeps_its_ratio(reference):
    short = replace(reference, spread_db=None)

    proposal = propose(short, with_stage("compressor", ratio=5.0))

    assert stage(proposal.chain, "compressor")["ratio"] == 5.0


def test_the_de_esser_follows_how_sharp_the_s_is(off, reference, gentle):
    """5 dB sharper than the reference voices, as sharp, and 5 dB softer."""
    def intensity(profile):
        return stage(propose(profile, CHAIN).chain, "deesser")["intensity"]

    assert (intensity(off), intensity(reference), intensity(gentle)) == (
        0.5, 0.4, 0.2
    )


def test_a_stage_a_person_switched_off_stays_off_with_what_it_would_have(off):
    proposal = propose(off, with_stage("compressor", enabled=False))

    compressor = stage(proposal.chain, "compressor")
    assert compressor["enabled"] is False
    assert compressor["threshold_db"] == -25.0


def test_only_the_stages_the_chain_has_are_set_and_rnnoise_never(off):
    rnnoise = {"name": "rnnoise", "enabled": True, "model": "bd"}
    chain = [rnnoise, stage(CHAIN, "compressor")]

    proposal = propose(off, chain)

    assert [spec["name"] for spec in proposal.chain] == ["rnnoise", "compressor"]
    assert proposal.chain[0] == rnnoise
    assert all(reason.startswith("compressor ") for reason in proposal.reasons)


def test_proposed_again_for_its_own_chain_nothing_changes(off):
    first = propose(off, CHAIN)

    again = propose(off, first.chain)

    assert again.chain == first.chain
    assert again.reasons == []


def test_a_clipped_take_is_warned_of_and_nothing_is_changed_for_it(off):
    clipped = replace(off, true_peak_db=0.4)
    proposal = propose(clipped, CHAIN)
    assert proposal.clipped

    (warning,) = proposal.warnings
    assert warning == (
        "the take is clipped: its true peak is +0.4 dBTP, and no stage puts "
        "back what was cut off"
    )
    assert proposal.chain == propose(off, CHAIN).chain
