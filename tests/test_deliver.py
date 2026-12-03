"""The leveling loop: gain, limit, meter, and again until it settles."""

from pathlib import Path

import pytest

from podio import deliver, ffmpeg
from podio.deliver import MAX_PASSES, Loudness, level, unsettled


def summary(integrated: float, peak: float = -1.5) -> str:
    return f"  Integrated loudness:\n    I:  {integrated} LUFS\n  True peak:\n    Peak:  {peak} dBFS\n"


@pytest.fixture
def renders(monkeypatch):
    """Stand in for ffmpeg: record each gain asked for, answer from a script."""
    asked: list[float] = []
    script: list[float] = []

    def level_command(source, gain_db, destination):
        asked.append(gain_db)
        return ["ffmpeg"]

    monkeypatch.setattr(ffmpeg, "level_command", level_command)
    monkeypatch.setattr(ffmpeg, "run", lambda command: summary(script[len(asked) - 1]))
    return asked, script


def test_a_render_that_lands_on_the_target_is_kept_after_one_pass(renders):
    asked, script = renders
    script[:] = [-16.1]

    leveled = level(Path("in.wav"), Loudness(-30.0, -10.0), Path("out.wav"))

    assert asked == [14.0]
    assert leveled.gain_db == 14.0
    assert leveled.settled


def test_the_shortfall_of_each_render_is_added_to_the_gain_of_the_next(renders):
    asked, script = renders
    script[:] = [-18.0, -16.5, -16.0]

    leveled = level(Path("in.wav"), Loudness(-30.0, -10.0), Path("out.wav"))

    assert asked == [14.0, 16.0, 16.5]
    assert leveled.gain_db == 16.5
    assert leveled.rendered.integrated_lufs == -16.0
    assert leveled.settled


def test_the_gain_reported_is_the_gain_of_the_render_that_was_kept(renders):
    """When the passes ran out, the gain used to be corrected once more after
    the last render: a gain that no render had been made at."""
    asked, script = renders
    script[:] = [-18.0] * MAX_PASSES

    leveled = level(Path("in.wav"), Loudness(-30.0, -10.0), Path("out.wav"))

    assert len(asked) == MAX_PASSES
    assert leveled.gain_db == asked[-1]
    assert leveled.rendered.integrated_lufs == -18.0
    assert not leveled.settled
    assert f"{MAX_PASSES} passes" in unsettled(leveled)
    assert "-18.0 LUFS" in unsettled(leveled)


def test_a_take_that_does_not_settle_is_reported_and_still_written(
    tmp_path, monkeypatch, capsys
):
    import dataclasses
    import shutil
    import subprocess

    from podio import clean
    from podio.cli import main

    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not on PATH")
    (tmp_path / "rigs").mkdir()
    (tmp_path / "rigs" / "alex.toml").write_text('[[stage]]\nname = "highpass"\n')
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=300:d=3",
         "-f", "lavfi", "-i", "anoisesrc=d=3:c=pink:a=0.001",
         "-filter_complex", "amix=inputs=2:normalize=0", str(tmp_path / "alex.wav")],
        check=True,
    )
    real = deliver.level
    monkeypatch.setattr(
        clean, "level",
        lambda *args: dataclasses.replace(real(*args), settled=False),
    )

    assert main(["debug", "clean", str(tmp_path / "alex.wav"),
                 "--rigs", str(tmp_path / "rigs")]) == 0

    assert "WARN  leveling did not settle" in capsys.readouterr().err
    assert (tmp_path / "alex_cleaned.wav").exists()
