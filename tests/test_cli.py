"""The parser's own behaviour, apart from any work it kicks off."""

import pytest

from podio import __version__, adjust, bleep, detect, transcribe
from podio.cli import build_parser, main


def test_version_prints_and_exits(capsys):
    with pytest.raises(SystemExit) as exit:
        build_parser().parse_args(["--version"])

    assert exit.value.code == 0
    assert capsys.readouterr().out.strip() == f"podio {__version__}"


@pytest.fixture
def help_text(capsys):
    def read(*argv: str) -> str:
        with pytest.raises(SystemExit):
            build_parser().parse_args([*argv, "--help"])
        return capsys.readouterr().out
    return read


def test_the_overview_lists_the_primary_commands_and_points_at_debug(help_text):
    overview = help_text()
    for command in ("prep", "master", "censor", "tune", "devices", "bumper",
                    "speech", "debug"):
        assert f"podio {command}" in overview
    for step in ("clean", "detect", "bleep", "mux", "normalize"):
        assert f"podio {step}" not in overview


@pytest.mark.parametrize("step", ["clean", "detect", "bleep", "mux", "normalize"])
def test_the_overview_names_every_debug_step(help_text, step):
    assert f"podio debug {step}" in help_text()


def test_censor_takes_one_file_and_the_detection_options():
    args = build_parser().parse_args(["censor", "intro.m4a"])
    assert str(args.file) == "intro.m4a"
    assert args.out is None
    assert args.model == transcribe.MODEL
    assert args.inset == adjust.INSET_SECONDS


def test_speech_takes_one_file_and_no_options():
    args = build_parser().parse_args(["speech", "intro.wav"])
    assert str(args.file) == "intro.wav"
    with pytest.raises(SystemExit):
        build_parser().parse_args(["speech", "intro.wav", "outro.wav"])


@pytest.mark.parametrize("old", ["run", "finish", "clean", "detect",
                                 "bleep", "mux", "normalize"])
def test_the_old_top_level_commands_are_gone(old):
    with pytest.raises(SystemExit):
        build_parser().parse_args([old, "x"])


@pytest.mark.parametrize("step", ["clean", "detect", "bleep", "mux", "normalize"])
def test_every_step_lives_under_debug(help_text, step):
    assert help_text("debug", step).split("\n\n")[1].startswith("debug:")


def test_prep_takes_many_files_and_bleeps_by_default():
    args = build_parser().parse_args(["prep", "ian.mp4", "josh.mp4"])
    assert [str(f) for f in args.files] == ["ian.mp4", "josh.mp4"]
    assert args.no_bleep is False
    assert args.jobs is None
    assert args.keep_temp is None


def test_prep_can_skip_the_bleep():
    assert build_parser().parse_args(["prep", "--no-bleep", "ian.mp4"]).no_bleep


@pytest.mark.parametrize("command", [["debug", "detect", "ian.wav"]])
def test_where_whisperx_runs_is_asr_device_not_device(command):
    assert build_parser().parse_args([*command, "--asr-device", "cuda"]).asr_device == "cuda"
    with pytest.raises(SystemExit):
        build_parser().parse_args([*command, "--device", "cuda"])


def test_bumper_keeps_device_for_the_microphone():
    assert build_parser().parse_args(["bumper", "--device", "2"]).device == "2"


@pytest.mark.parametrize("command", [["prep"], ["debug", "clean"]])
def test_the_rig_is_the_file_s_own_unless_given(command):
    assert build_parser().parse_args([*command, "intro.wav"]).rig is None
    args = build_parser().parse_args([*command, "--rig", "josh", "intro.wav"])
    assert args.rig == "josh"


def test_master_takes_one_file_and_compresses_by_default():
    args = build_parser().parse_args(["master", "episode.mov"])
    assert str(args.file) == "episode.mov"
    assert args.out is None
    assert args.no_compress is False
    assert build_parser().parse_args(["master", "--no-compress", "e.mov"]).no_compress


def test_each_default_is_the_one_constant_that_prep_uses_too():
    args = build_parser().parse_args(["debug", "detect", "ian.wav"])
    assert args.inset == adjust.INSET_SECONDS
    assert args.min_confidence == detect.MIN_CONFIDENCE
    assert args.model == transcribe.MODEL
    assert args.asr_device == transcribe.ASR_DEVICE
    assert args.language == transcribe.LANGUAGE
    assert build_parser().parse_args(["prep", "ian.wav"]).model == transcribe.MODEL
    bleep_args = build_parser().parse_args(["debug", "bleep", "a.wav", "m.json"])
    assert bleep_args.freq == bleep.TONE_HZ


# What a person can put right is one line that starts "error:", never a
# traceback. A fault in podio itself still raises.


def one_error_line(capsys) -> str:
    err = capsys.readouterr().err
    assert "Traceback" not in err
    (line,) = [line for line in err.splitlines() if line.startswith("error: ")]
    return line


def test_no_ffmpeg_to_run_is_an_error_that_says_how_to_get_one(
    tmp_path, monkeypatch, capsys
):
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
def test_a_manifest_that_is_not_one_is_an_error_before_anything_is_decoded(
    tmp_path, capsys, manifest, complaint
):
    path = tmp_path / "m.json"
    if manifest is not None:
        path.write_text(manifest)

    # The audio does not exist either: the manifest is what is read first.
    assert main(["debug", "bleep", str(tmp_path / "a.wav"), str(path),
                 "--out", str(tmp_path / "out.wav")]) == 1
    assert complaint in one_error_line(capsys)
    assert not (tmp_path / "out.wav").exists()


@pytest.mark.parametrize("jobs", ["0", "-1", "two"])
def test_prep_jobs_is_a_positive_number(jobs):
    with pytest.raises(SystemExit):
        build_parser().parse_args(["prep", "-j", jobs, "ian.wav"])


def test_prep_takes_every_detection_option():
    args = build_parser().parse_args([
        "prep", "ian.wav", "--asr-device", "cuda", "--language", "nl",
        "--min-confidence", "0.5", "--inset", "0.01",
    ])
    assert (args.asr_device, args.language) == ("cuda", "nl")
    assert (args.min_confidence, args.inset) == (0.5, 0.01)
    assert args.wordlist is None


def test_a_wordlist_that_is_not_there_is_an_error(tmp_path, capsys):
    assert main(["debug", "detect", str(tmp_path / "a.wav"),
                 "--wordlist", str(tmp_path / "words.toml")]) == 1
    assert "no wordlist at" in one_error_line(capsys)


def test_a_fault_in_podio_keeps_its_traceback(monkeypatch):
    from podio import cli

    def broken(args):
        raise AssertionError("an invariant podio itself broke")

    monkeypatch.setattr(cli, "_cmd_devices", broken)
    with pytest.raises(AssertionError):
        cli.main(["devices"])
