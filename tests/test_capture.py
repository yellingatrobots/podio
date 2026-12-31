"""The only capture backend available in these tests is fixture_client.py."""

import json

import pytest

from blood.judge.blackbox import main


@pytest.fixture
def microphone(tmp_path, monkeypatch):
    requests = tmp_path / "requests"
    monkeypatch.setenv("PODIO_TEST_CALLS", str(requests))
    monkeypatch.setenv("PODIO_TEST_CAPTURE", "0")
    return requests


def test_bumper_reports_a_recording_that_ffmpeg_made(tmp_path, microphone, capsys):
    out = tmp_path / "intro.wav"
    assert main(["bumper", str(out)]) == 0
    command, = json.loads(microphone.read_text())
    assert "-y" not in command
    assert out.read_bytes() == b"RIFF"
    assert f"wrote {out}" in capsys.readouterr().out


def test_bumper_keeps_an_existing_file_unless_forced(tmp_path, microphone):
    out = tmp_path / "intro.wav"
    out.write_bytes(b"the first take")
    assert main(["bumper", str(out)]) == 1
    assert not microphone.exists()
    assert out.read_bytes() == b"the first take"


def test_bumper_does_not_call_a_failed_recording_written(tmp_path, microphone, capsys, monkeypatch):
    out = tmp_path / "intro.wav"
    out.write_bytes(b"the first take")
    monkeypatch.setenv("PODIO_TEST_CAPTURE", "1")
    assert main(["bumper", "--force", str(out)]) == 1
    command, = json.loads(microphone.read_text())
    assert "-y" in command
    captured = capsys.readouterr()
    assert "wrote" not in captured.out
    assert "not a finished recording" in captured.err
