"""A block denoiser must not put a voice behind its picture or other takes."""

import array
import os
import subprocess
from pathlib import Path

import pytest

from blood.judge.probes import probe


@pytest.mark.parametrize("stage", ["afftdn", "rnnoise"])
def test_a_click_leaves_a_denoiser_at_the_sample_it_went_in(stage, tmp_path):
    models = Path(os.environ.get("RNNOISE_MODELS", "")).resolve()
    if stage == "rnnoise" and not (models / "lq.rnnn").is_file():
        pytest.skip("no RNNoise model in $RNNOISE_MODELS")
    take, rendered = tmp_path / "click.wav", tmp_path / "rendered.wav"
    quiet = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    subprocess.run([*quiet, "-f", "lavfi", "-i", "aevalsrc='0.9*eq(n,30000)':s=48000:d=1",
                    "-c:a", "pcm_s24le", take], check=True)
    filters = probe("stages", dict(source=f"[[stage]]\nname='{stage}'\nenabled=true",
                                   floor=-60.0, models=str(models)))["filters"]
    command = probe("render_command", dict(source=str(take), filters=filters, dest=str(rendered)))
    subprocess.run(command, check=True)
    samples = array.array("f", subprocess.check_output([*quiet, "-i", rendered, "-f", "f32le", "-"]))
    assert len(samples) == 48000
    assert max(range(len(samples)), key=lambda at: abs(samples[at])) == 30000
