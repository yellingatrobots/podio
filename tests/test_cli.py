"""Public help, exit status, usage and diagnostics of the installed command."""

import os
import subprocess
import sys
import wave

import pytest

from blood.judge.blackbox import BINARY, main


def test_version_prints_and_exits(capsys):
    assert main(["--version"]) == 0
    assert capsys.readouterr().out == "podio 0.9.0\n"


def test_the_overview_lists_primary_commands_and_every_debug_step(capsys):
    assert main(["--help"]) == 0
    overview = capsys.readouterr().out
    for command in ("prep", "master", "censor", "tune", "devices", "bumper", "speech", "debug"):
        assert f"podio {command}" in overview
    for step in ("clean", "detect", "bleep", "mux", "normalize"):
        assert f"podio {step}" not in overview
        assert f"podio debug {step}" in overview
        assert main(["debug", step, "--help"]) == 0
        assert capsys.readouterr().out.split("\n\n")[1].startswith("debug:")


def one_error_line(capsys) -> str:
    err = capsys.readouterr().err
    assert "Traceback" not in err
    (line,) = [line for line in err.splitlines() if line.startswith("error: ")]
    return line


def test_no_ffmpeg_to_run_is_an_error_that_says_how_to_get_one(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("PODIO_FFMPEG", raising=False)
    (tmp_path / "episode.mov").write_bytes(b"")
    assert main(["master", str(tmp_path / "episode.mov")]) == 1
    assert "PODIO_FFMPEG" in one_error_line(capsys)
    assert main(["devices"]) == 1
    assert "cannot run ffmpeg" in one_error_line(capsys)


@pytest.mark.parametrize("manifest, complaint", [
    (None, "No such file"),
    ("not json", "not JSON"),
    ("[]", "list of spans"),
    ("{}", "list of spans"),
    ('{"spans": [{"start": 1.0}]}', "span 1 needs a start and an end"),
    ('{"spans": [{"start": 1, "end": 2}, {"start": "x", "end": 2}]}', "span 2 needs"),
    ('{"spans": [3]}', "span 1 needs"),
    ('{"spans": [{"start": 1, "end": NaN}]}', "span 1 needs"),
    ('{"spans": [{"start": 2, "end": 1}]}', "span 1 ends at or before its start"),
    ('{"spans": [{"start": 1, "end": 2}, {"start": 3, "end": 3}]}',
     "span 2 ends at or before its start"),
])
def test_a_manifest_that_is_not_one_is_an_error_before_anything_is_decoded(tmp_path, capsys, manifest, complaint):
    path = tmp_path / "m.json"
    if manifest is not None:
        path.write_text(manifest)
    assert main(["debug", "bleep", str(tmp_path / "a.wav"), str(path),
                 "--out", str(tmp_path / "out.wav")]) == 1
    assert complaint in one_error_line(capsys)
    assert not (tmp_path / "out.wav").exists()


def test_a_wordlist_that_is_not_there_is_an_error(tmp_path, capsys):
    assert main(["debug", "detect", str(tmp_path / "a.wav"),
                 "--wordlist", str(tmp_path / "words.toml")]) == 1
    assert "no wordlist at" in one_error_line(capsys)


def test_an_invariant_failure_in_the_python_helper_keeps_its_traceback(tmp_path):
    broken = tmp_path / "broken.py"
    broken.write_text('raise AssertionError("an invariant podio itself broke")\n')
    take = tmp_path / "guest.wav"
    with wave.open(str(take), "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        out.writeframes(bytes(32000))
    env = dict(os.environ, PODIO_HEAR=str(broken), PODIO_PYTHON=sys.executable)
    result = subprocess.run([BINARY, "debug", "detect", take], env=env, capture_output=True, text=True, timeout=15, check=False)
    assert result.returncode == 1
    assert "Traceback" in result.stderr and "AssertionError: an invariant podio itself broke" in result.stderr
