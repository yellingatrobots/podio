"""Where a rig is found: the search path, and the user's config.toml."""

from pathlib import Path

import pytest

from podio.cli import RIGS, main
from podio.config import (
    EPISODE_CONFIG,
    USER_CONFIG,
    find_rigs,
    rigs_to_write,
    user_config_dir,
    user_rigs,
)
from podio.rigs import Rigs

RIG = '[[stage]]\nname = "highpass"\nf = {f}\n'


def rigs_in(directory: Path, **rigs: int) -> Path:
    """A directory of rigs, each one a highpass at its own frequency."""
    directory.mkdir(parents=True)
    for name, f in rigs.items():
        (directory / f"{name}.toml").write_text(RIG.format(f=f))
    return directory


# The search path.


def test_a_rig_the_first_directory_does_not_have_is_found_in_the_next(tmp_path):
    own = rigs_in(tmp_path / "own", josh=120)
    shipped = rigs_in(tmp_path / "shipped", josh=80, foz=80)
    assert Rigs((own, shipped)).find("foz") == shipped / "foz.toml"


# Where the user's config.toml is.


def test_with_no_xdg_config_home_it_is_in_dot_config(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME")
    assert user_config_dir() == tmp_path / ".config" / "podio"


# The user's directory of rigs.


def config(directory: Path, text: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / USER_CONFIG
    path.write_text(text)
    return path


def test_the_named_directory_wins_over_the_one_beside_the_config(tmp_path):
    rigs_in(tmp_path / "podio" / "rigs", alex=120)
    named = rigs_in(tmp_path / "show", alex=90)
    config(tmp_path / "podio", f'rigs = "{named}"\n')
    assert user_rigs(tmp_path / "podio") == named


def test_a_relative_directory_starts_at_the_config_file(tmp_path, monkeypatch):
    """Not at the directory podio runs in: that is a different episode each time."""
    rigs = rigs_in(tmp_path / "podio" / "show" / "rigs", alex=120)
    config(tmp_path / "podio", 'rigs = "show/rigs"\n')
    monkeypatch.chdir(tmp_path)
    assert user_rigs(tmp_path / "podio") == rigs


def test_a_tilde_is_the_home_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    rigs = rigs_in(tmp_path / "home" / "show" / "rigs", alex=120)
    config(tmp_path / "podio", 'rigs = "~/show/rigs"\n')
    assert user_rigs(tmp_path / "podio") == rigs


@pytest.mark.parametrize("text, problem", [
    ('rig = "rigs"\n', r"unknown setting rig; expected rigs"),
    ("rigs = 3\n", r"rigs must be the name of a directory, not 3"),
    ('rigs = "gone"\n', r"rigs names .*podio/gone, which is not a directory"),
    ("rigs = \n", r"Invalid value"),
])
def test_a_fault_in_the_config_is_one_line_that_names_the_file(
    tmp_path, text, problem
):
    path = config(tmp_path / "podio", text)
    # A rigs directory beside it is no way out of a fault in the file.
    rigs_in(tmp_path / "podio" / "rigs", alex=120)
    with pytest.raises(ValueError) as error:
        user_rigs(tmp_path / "podio")
    message = str(error.value)
    assert message.startswith(f"{path}: ")
    assert "\n" not in message
    assert error.match(problem)


# What a command reads.


def test_a_new_rig_is_written_to_the_directory_of_the_user_there_or_not(tmp_path):
    assert rigs_to_write(None, tmp_path / "podio") == tmp_path / "podio" / "rigs"

    named = rigs_in(tmp_path / "show", alex=90)
    config(tmp_path / "podio", f'rigs = "{named}"\n')
    assert rigs_to_write(None, tmp_path / "podio") == named


def test_a_new_rig_is_written_to_the_directory_given_by_hand(tmp_path):
    """It is the one directory the run reads its rigs from."""
    config(tmp_path / "podio", 'rigs = "nowhere"\n')

    assert rigs_to_write(tmp_path / "given", tmp_path / "podio") == tmp_path / "given"


def test_rigs_given_by_hand_leave_the_config_unread(tmp_path):
    """So a fault in it cannot stop a run that names all it needs."""
    config(tmp_path / "podio", "rigs = 3\n")
    given = tmp_path / "given"
    assert find_rigs(given, RIGS, tmp_path / "podio") == Rigs((given,))


# Through the command line: podio init shows the rig a take gets.


@pytest.fixture
def take(tmp_path, monkeypatch):
    """An episode with one take, josh, whose shipped rig has a highpass at 80."""
    episode = tmp_path / "episode"
    episode.mkdir()
    (episode / "josh.wav").write_bytes(b"")
    monkeypatch.chdir(episode)
    return episode / EPISODE_CONFIG


def highpass_of(template: str) -> str:
    """The highpass setting of the one take in an audio.toml of podio init."""
    after = template.split("# [takes.josh.highpass]")[1]
    return next(line for line in after.splitlines() if line.startswith("# f = "))


def test_a_directory_the_config_names_is_read_by_a_command(
    take, tmp_path, no_user_config
):
    show = rigs_in(tmp_path / "show", josh=95)
    config(no_user_config / "podio", f'rigs = "{show}"\n')
    assert main(["init"]) == 0
    assert highpass_of(take.read_text()) == "# f = 95"
