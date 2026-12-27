import array
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from podio import ffmpeg
from podio.levels import Measured
from podio.stages import build_chain, build_stage

MODELS = Path("/models")
IAN = Measured(floor_db=-51.5)
JOSH = Measured(floor_db=-77.7)


def filter_for(spec, measured=IAN):
    return build_stage(spec).filter(measured, MODELS)


def on_time(fragment, late):
    """A filter that gives its audio out late, as its stage sets it right."""
    return (
        f"apad=pad_len={late},{fragment}"
        f",atrim=start_sample={late},asetpts=PTS-STARTPTS"
    )


def test_highpass():
    assert filter_for({"name": "highpass", "f": 80}) == "highpass=f=80"


def test_gate_converts_a_resolved_db_threshold_to_linear():
    got = filter_for({"name": "gate", "threshold_db": "floor+12"})
    assert got.startswith("agate=threshold=0.01059:")


def test_gate_threshold_tracks_the_take_it_is_measuring():
    quiet = filter_for({"name": "gate", "threshold_db": "floor+12"}, JOSH)
    assert quiet.startswith("agate=threshold=0.00052:")


def test_afftdn_defaults_its_noise_floor_to_the_measurement():
    assert filter_for({"name": "afftdn"}) == on_time("afftdn=nf=-51.5:nr=12:tn=1", 1200)


def test_afftdn_clamps_to_the_range_ffmpeg_accepts():
    silent_booth = Measured(floor_db=-85.0)
    got = filter_for({"name": "afftdn"}, silent_booth)
    assert got == on_time("afftdn=nf=-80:nr=12:tn=1", 1200)


def test_rnnoise_resolves_the_model_against_the_models_directory(tmp_path):
    (tmp_path / "lq.rnnn").write_bytes(b"")
    got = build_stage({"name": "rnnoise", "model": "lq"}).filter(IAN, tmp_path)
    assert got == on_time(f"arnndn=m={tmp_path / 'lq.rnnn'}", 480)


def test_rnnoise_says_which_model_file_is_missing(tmp_path):
    stage = build_stage({"name": "rnnoise", "model": "lq"})
    with pytest.raises(ValueError, match="RNNOISE_MODELS"):
        stage.filter(IAN, tmp_path)


def test_rnnoise_names_the_option_that_the_command_line_has(tmp_path):
    from podio.cli import build_parser

    stage = build_stage({"name": "rnnoise", "model": "lq"})
    with pytest.raises(ValueError) as failure:
        stage.filter(IAN, tmp_path)
    (option,) = [word for word in str(failure.value).split() if word.startswith("--")]
    args = build_parser().parse_args(["prep", "x.wav", option, str(tmp_path)])
    assert args.models == tmp_path


def test_eq_emits_one_equalizer_per_band():
    got = filter_for(
        {"name": "eq", "bands": [{"f": 250, "width": 1.0, "gain_db": -2.5}]}
    )
    assert got == "equalizer=f=250:t=q:w=1:g=-2.5"


def test_compressor():
    got = filter_for({"name": "compressor", "threshold_db": -18, "ratio": 3})
    assert got == "acompressor=threshold=-18dB:ratio=3:attack=5:release=60"


def test_deesser():
    assert filter_for({"name": "deesser"}) == "deesser=i=0.4:f=0.5:m=0.5"


def test_unknown_stage_is_rejected_by_name():
    with pytest.raises(ValueError, match="denoiser"):
        build_stage({"name": "denoiser"})


def test_unknown_parameter_is_rejected():
    with pytest.raises(ValueError, match="thresold"):
        build_stage({"name": "gate", "thresold_db": -40})


def chain_of(specs):
    return build_chain(specs, IAN, MODELS)


def test_a_chain_is_its_stages_in_order():
    chain = chain_of([{"name": "highpass", "f": 80}, {"name": "deesser"}])
    assert chain == "highpass=f=80,deesser=i=0.4:f=0.5:m=0.5"


def test_the_chain_carries_no_rate_of_its_own():
    assert "aresample" not in chain_of([{"name": "highpass", "f": 80}])


def test_disabled_stages_are_absent_from_the_chain():
    chain = chain_of(
        [
            {"name": "highpass", "f": 90},
            {"name": "rnnoise", "enabled": False},
            {"name": "deesser"},
        ]
    )
    assert chain == "highpass=f=90,deesser=i=0.4:f=0.5:m=0.5"


def test_a_chain_with_nothing_enabled_is_empty():
    assert chain_of([{"name": "highpass", "enabled": False}]) == ""


def test_a_chain_is_checked_without_a_measurement(tmp_path):
    """What can stop a chain being built is known before the take is read."""
    from podio.stages import check_chain

    check_chain([{"name": "gate"}, {"name": "rnnoise", "enabled": False}], tmp_path)
    with pytest.raises(ValueError, match="no RNNoise model"):
        check_chain([{"name": "rnnoise", "enabled": True}], tmp_path)


@pytest.mark.parametrize("spec, complaint", [
    ({"name": "gate", "threshold_db": "flor+12"}, "threshold_db: unknown reference 'flor'"),
    ({"name": "gate", "ratio": 0.5}, "ratio"),
    ({"name": "gate", "range_db": 6}, "range_db"),
    ({"name": "compressor", "threshold_db": 3}, "threshold_db"),
    ({"name": "compressor", "attack_ms": 0}, "attack_ms"),
    ({"name": "eq", "bands": [{"f": -5, "gain_db": 1}]}, r"bands\.0\.f"),
    ({"name": "deesser", "frequency": 1.5}, "frequency"),
])
def test_a_value_ffmpeg_would_refuse_is_refused_when_the_stage_is_built(
    spec, complaint
):
    with pytest.raises(ValueError, match=f"stage {spec['name']}: .*{complaint}"):
        build_stage(spec)


def test_a_stage_error_is_one_line_and_carries_no_link():
    with pytest.raises(ValueError) as failure:
        build_stage({"name": "gate", "thresold_db": -40, "ratio": 0})
    message = str(failure.value)
    assert "\n" not in message
    assert "pydantic" not in message
    assert "unknown setting thresold_db" in message and "ratio" in message


#: The two stages that work on blocks of samples, and so can give their
#: audio out late: afftdn, and RNNoise when its model is at hand.
LATE = {
    "afftdn": [{"name": "afftdn"}],
    "rnnoise": [{"name": "rnnoise", "enabled": True}],
}
CLICK_AT = 30_000
CLICK_TAKE_SAMPLES = 48_000


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH")
@pytest.mark.parametrize("stages", LATE)
def test_a_click_leaves_a_denoiser_at_the_sample_it_went_in(stages, tmp_path):
    """A denoiser that gives its audio out late puts the voice behind the
    picture, and behind the other take of the episode."""
    models = Path(os.environ.get("RNNOISE_MODELS", ""))
    needs_model = any(stage["name"] == "rnnoise" for stage in LATE[stages])
    if needs_model and not (models / "lq.rnnn").is_file():
        pytest.skip("no RNNoise model in $RNNOISE_MODELS")
    take, rendered = tmp_path / "click.wav", tmp_path / "rendered.wav"
    quiet = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    subprocess.run(
        [*quiet, "-f", "lavfi", "-i",
         f"aevalsrc='0.9*eq(n,{CLICK_AT})':s=48000:d=1", "-c:a", "pcm_s24le",
         str(take)],
        check=True,
    )

    chain = build_chain(LATE[stages], Measured(floor_db=-60.0), models)
    ffmpeg.run(ffmpeg.render_command(take, chain, rendered))

    samples = array.array("f", subprocess.run(
        [*quiet, "-i", str(rendered), "-f", "f32le", "-"],
        check=True, capture_output=True,
    ).stdout)
    assert len(samples) == CLICK_TAKE_SAMPLES
    loudest = max(range(len(samples)), key=lambda at: abs(samples[at]))
    assert loudest == CLICK_AT
