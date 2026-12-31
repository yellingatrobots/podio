"""Probe decoder selection and playback with executables in private directories."""

import os
import re

from blood.judge.probes import probe


def stand_in(directory, name, script=""):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(f"#!/bin/sh\n{script}\n")
    path.chmod(0o755)
    return path


def test_commands_run_the_resolved_executable_and_a_missing_path_warns_once(tmp_path, capfd):
    env = dict(os.environ, PATH=str(tmp_path), PODIO_FFMPEG="")
    assert probe("decoder", None, env=env) == ["ffmpeg"] * 3
    baked = stand_in(tmp_path / "baked", "ffmpeg")
    env["PODIO_FFMPEG"] = str(baked)
    assert probe("decoder", None, env=env) == [str(baked)] * 3
    gone = str(tmp_path / "gone/ffmpeg")
    env["PODIO_FFMPEG"] = gone
    assert probe("decoder", None, env=env) == ["ffmpeg"] * 3
    err = capfd.readouterr().err
    assert err.count(gone) == 1 and "PODIO_FFMPEG" in err


def test_no_player_names_the_files_and_failed_playback_reports_what_it_said(tmp_path):
    env = dict(os.environ, PATH=str(tmp_path), PODIO_FFMPEG="")
    error = probe("play", ["a.wav", "b.wav"], env=env)
    assert re.fullmatch(r"no ffplay to play with.*: a\.wav, b\.wav", error)
    stand_in(tmp_path, "ffplay", "echo no audio device >&2; exit 1")
    assert probe("play", ["a.wav"], env=env) == "ffplay could not play a.wav: no audio device"


def test_fallback_player_runs_each_file_to_its_end_with_no_window(tmp_path):
    baked = stand_in(tmp_path / "baked", "ffmpeg")
    played = tmp_path / "played"
    player = stand_in(tmp_path / "path", "ffplay", f'echo "$0 $@" >> "{played}"')
    env = dict(os.environ, PATH=str(player.parent), PODIO_FFMPEG=str(baked))
    paths = [str(tmp_path / name) for name in ("first.wav", "second.wav")]
    assert probe("play", paths, env=env) is None
    assert played.read_text().splitlines() == [f"{player} -nodisp -autoexit -loglevel error {path}" for path in paths]
