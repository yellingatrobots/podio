"""The user config selects a rig directory; explicit --rigs bypasses it."""

import pytest

from blood.judge.blackbox import main


def test_a_directory_the_config_names_is_read_by_a_command(tmp_path, no_user_config, monkeypatch):
    show = tmp_path / "show"
    show.mkdir()
    (show / "josh.toml").write_text('[[stage]]\nname="highpass"\nf=95\n')
    config = no_user_config / "podio"
    config.mkdir()
    (config / "config.toml").write_text(f'rigs = "{show}"\n')
    (tmp_path / "josh.wav").touch()
    monkeypatch.chdir(tmp_path)
    assert main(["init"]) == 0
    after = (tmp_path / "audio.toml").read_text().split("# [takes.josh.highpass]")[1]
    assert next(line for line in after.splitlines() if line.startswith("# f = ")) == "# f = 95"


@pytest.mark.parametrize(("source", "problem"), [
    ('rig = "rigs"\n', "unknown setting rig; expected rigs"),
    ("rigs = 3\n", "rigs must be the name of a directory, not 3"),
    ('rigs = "gone"\n', "podio/gone, which is not a directory"),
    ("rigs = \n", "Invalid value"),
])
def test_a_fault_in_the_config_is_one_line_that_names_the_file(tmp_path, no_user_config, capsys, source, problem):
    path = no_user_config / "podio/config.toml"
    path.parent.mkdir()
    path.write_text(source)
    take = tmp_path / "josh.wav"
    take.touch()
    assert main(["init", str(take)]) == 1
    message, = capsys.readouterr().err.splitlines()
    assert message.startswith(f"error: {path}: ") and problem in message
    assert main(["init", str(take), "--rigs", str(tmp_path)]) == 0
