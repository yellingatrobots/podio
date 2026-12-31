"""What every test gets: a user configuration that is not the real one, and
a player that plays nothing."""

import os
import shutil

import pytest

from blood.judge import blackbox


def pytest_terminal_summary(terminalreporter):
    calls = blackbox.CALLS
    terminalreporter.write_line(f"binary: {len(calls)} invocations across {len(set(calls))} test cases")


@pytest.fixture(autouse=True)
def isolate_doubles(monkeypatch):
    for key in list(os.environ):
        if key.startswith("PODIO_TEST_"):
            monkeypatch.delenv(key)


@pytest.fixture(autouse=True)
def no_user_config(tmp_path_factory, monkeypatch):
    """Point podio at an empty configuration directory.

    A command with no --rigs reads $XDG_CONFIG_HOME/podio/config.toml. Left
    alone, a test would read the file of whoever runs it, and pass or fail
    by what that person keeps there.
    """
    home = tmp_path_factory.mktemp("xdg_config_home")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home))
    return home


@pytest.fixture(autouse=True)
def played(tmp_path_factory, monkeypatch):
    """Put a stand-in for ffplay before every other, and give the file it
    lists what it was asked to play in, one line for each time.

    podio plays a pair with the ffplay beside its ffmpeg, else the one on
    PATH. Left alone, a test would play its pairs to whoever sits at the
    machine. So the first ffmpeg on PATH is a link to the real one, with the
    stand-in beside it.
    """
    directory = tmp_path_factory.mktemp("bin")
    real = shutil.which("ffmpeg")
    if real:
        (directory / "ffmpeg").symlink_to(real)
    log = directory / "played.txt"
    stand_in = directory / "ffplay"
    stand_in.write_text(f'#!/bin/sh\necho "$@" >> "{log}"\n')
    stand_in.chmod(0o755)
    monkeypatch.setenv("PATH", f"{directory}{os.pathsep}{os.environ['PATH']}")
    return log
