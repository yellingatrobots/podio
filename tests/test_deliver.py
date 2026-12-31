"""Exercise the pass limit by feeding a persistently out-of-range meter."""

import subprocess

from blood.judge.blackbox import main


def test_a_take_that_does_not_settle_is_reported_and_still_written(tmp_path, monkeypatch, capsys):
    (tmp_path / "rigs").mkdir()
    (tmp_path / "rigs" / "alex.toml").write_text('[[stage]]\nname = "highpass"\n')
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=300:d=3",
         "-f", "lavfi", "-i", "anoisesrc=d=3:c=pink:a=0.001",
         "-filter_complex", "amix=inputs=2:normalize=0", str(tmp_path / "alex.wav")],
        check=True,
    )
    monkeypatch.setenv("PODIO_TEST_METER", "  Integrated loudness:\n    I:  -18.0 LUFS\n  True peak:\n    Peak:  -1.5 dBFS\n")
    assert main(["debug", "clean", str(tmp_path / "alex.wav"), "--rigs", str(tmp_path / "rigs")]) == 0
    assert "WARN  leveling did not settle" in capsys.readouterr().err
    assert (tmp_path / "alex_cleaned.wav").exists()
