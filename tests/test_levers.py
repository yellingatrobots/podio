"""The levers a chain is set with by ear, and the words for what is heard."""

import tomllib
from dataclasses import replace
from pathlib import Path

import podio
from podio.levels import Measured
from podio.levers import LEVERS, suggest, unusable
from podio.profile import PURPOSES, REFERENCE_ESS_DB, REFERENCE_TONE, Profile

#: The chain of the shipped rig `default`: the gate, the denoiser and the
#: equalizer are off in it.
CHAIN = tomllib.loads(
    (Path(podio.__file__).parent / "data" / "rigs" / "default.toml").read_text()
)["stage"]
MEASURED = Measured(floor_db=-64.0)
#: A take that measures as the reference voices do.
PROFILE = Profile(
    floor_db=-64.0, speech_db=-21.0, room_db=-64.0, soft_db=-49.0,
    true_peak_db=-3.0, tone=dict(REFERENCE_TONE), ess_db=REFERENCE_ESS_DB,
    spread_db=6.4, excerpts=dict.fromkeys(PURPOSES, (0.0, 8.0)),
)


def stage(chain: list[dict], name: str) -> dict:
    return next(spec for spec in chain if spec["name"] == name)


def test_a_stage_that_is_off_reads_as_the_rest_of_its_lever():
    """The gate of the rig has a depth of -40 dB, and is off: it does nothing."""
    assert stage(CHAIN, "gate")["range_db"] == -40
    assert LEVERS["gate_depth"].read(CHAIN, MEASURED) == 0.0
    assert LEVERS["denoise"].read(CHAIN, MEASURED) == 0.0


def test_a_band_at_no_gain_is_not_there_and_the_last_one_takes_the_equalizer_off():
    both = LEVERS["box"].write(LEVERS["mud"].write(CHAIN, -3.0), -2.0)
    assert stage(both, "eq")["bands"] == [
        {"f": 280.0, "width": 1.0, "gain_db": -3.0},
        {"f": 560.0, "width": 1.0, "gain_db": -2.0},
    ]

    one = LEVERS["mud"].write(both, 0.0)
    none = LEVERS["box"].write(one, 0.0)

    assert stage(one, "eq")["bands"] == [{"f": 560.0, "width": 1.0, "gain_db": -2.0}]
    assert stage(one, "eq")["enabled"] is True
    assert (stage(none, "eq")["bands"], stage(none, "eq")["enabled"]) == ([], False)


def test_a_band_keeps_the_width_a_person_gave_it_and_the_other_bands_stay():
    own = [
        {"f": 280.0, "width": 2.5, "gain_db": -1.0},
        {"f": 500.0, "width": 0.7, "gain_db": 2.0},
    ]
    chain = [
        {**spec, "enabled": True, "bands": own} if spec["name"] == "eq" else spec
        for spec in CHAIN
    ]

    written = LEVERS["mud"].write(chain, -4.0)

    assert stage(written, "eq")["bands"] == [
        {"f": 500.0, "width": 0.7, "gain_db": 2.0},
        {"f": 280.0, "width": 2.5, "gain_db": -4.0},
    ]


def test_a_denoiser_the_lever_switches_on_does_not_track_the_noise():
    """As the proposal switches it on: the stage by itself takes little off."""
    afftdn = stage(LEVERS["denoise"].write(CHAIN, 12.0), "afftdn")

    assert (afftdn["enabled"], afftdn["reduction_db"]) == (True, 12.0)
    assert (afftdn["track_noise"], afftdn["noise_floor_db"]) == (False, "floor+10")


def test_a_denoiser_a_person_switched_on_keeps_how_they_set_it():
    own = [
        {**spec, "enabled": True, "noise_floor_db": -55, "track_noise": True}
        if spec["name"] == "afftdn" else spec
        for spec in CHAIN
    ]

    afftdn = stage(LEVERS["denoise"].write(own, 18.0), "afftdn")

    assert (afftdn["reduction_db"], afftdn["noise_floor_db"]) == (18.0, -55)
    assert afftdn["track_noise"] is True


def test_the_threshold_of_the_gate_is_read_and_written_over_the_noise_floor():
    lever = LEVERS["gate_threshold"]
    absolute = [
        {**spec, "threshold_db": -50.0} if spec["name"] == "gate" else spec
        for spec in CHAIN
    ]

    assert lever.read(CHAIN, MEASURED) == 12.0
    assert lever.read(absolute, MEASURED) == 14.0
    assert stage(lever.write(CHAIN, 16.5), "gate")["threshold_db"] == "floor+16.5"


def test_of_two_values_the_gentler_is_the_one_nearer_the_rest():
    assert LEVERS["mud"].gentler(-2.0, -6.0) == -2.0
    assert LEVERS["gate_threshold"].gentler(24.0, 12.0) == 12.0
    # The one lever that goes both ways from its rest.
    assert LEVERS["air"].gentler(-5.0, 1.0) == 1.0
    assert LEVERS["air"].gentler(-1.0, 3.0) == -1.0


def test_a_lever_of_a_stage_the_chain_does_not_have_is_of_no_use():
    short = [spec for spec in CHAIN if spec["name"] != "deesser"]

    assert unusable(LEVERS["deess"], short) == "the chain has no deesser stage"


def test_several_words_give_each_lever_once_in_the_order_of_the_words():
    assert suggest(("muddy", "boxy", "dull"), PROFILE, CHAIN)[0] == [
        "mud", "box", "presence", "air",
    ]


def test_a_lever_that_is_of_no_use_is_left_out_and_why_is_said():
    levers, notes = suggest(("choppy",), PROFILE, CHAIN)

    assert levers == ["gate_depth"]
    (note,) = notes
    assert note == (
        "gate_threshold: the gate is off, and gate_threshold does not switch it "
        "on: set gate_depth first"
    )


def test_with_nothing_heard_the_levers_are_those_whose_measure_is_furthest_off():
    """The "s" 6 dB sharp, 5 dB too little presence, the phrases 3 dB more
    apart than those of the reference voices, and mud 2 dB over."""
    off = replace(
        PROFILE,
        ess_db=REFERENCE_ESS_DB + 6.0,
        spread_db=9.4,
        tone={
            **REFERENCE_TONE,
            "presence": REFERENCE_TONE["presence"] - 5.0,
            "mud": REFERENCE_TONE["mud"] + 2.0,
        },
    )

    assert suggest(("nothing",), off, CHAIN)[0] == ["deess", "presence", "compression"]


def test_with_nothing_heard_and_nothing_off_there_is_no_lever_and_that_is_said():
    levers, notes = suggest(("nothing",), PROFILE, CHAIN)

    assert levers == []
    (note,) = notes
    assert note == (
        "nothing: no measure of the take is off the reference voices in a way a "
        "lever mends"
    )


def test_a_measure_that_is_off_the_way_a_lever_does_not_mend_is_not_one_for_it():
    """Too little mud is not mended by a lever that takes mud off."""
    thin = replace(PROFILE, tone={**REFERENCE_TONE, "mud": REFERENCE_TONE["mud"] - 6.0})

    assert suggest(("nothing",), thin, CHAIN)[0] == []
